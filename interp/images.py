"""Image interpreter: pictures received by volunteer stations -> something placed on the globe.

Two independent parts:

1. Meteor-M LRPT pass images (``fetch``, ``build``). SatNOGS stations upload decoded PNGs without any
   georeference. Input is SatNOGS observation records (JSON, already saved; this module never calls the
   SatNOGS API) with the TLE, the pass window and links to the PNGs. The scan geometry of the MSU-MR
   instrument plus SGP4 gives the ground position of every pixel once the time of the first image line
   is known. That time is NOT in the PNG and the pass window is much longer than the picture, so it is
   recovered, best method first:

     land     slide a land/sea mask along the orbit until it matches the land and sea in the picture
     coast    the station also uploaded the same picture with coastlines drawn in by its decoder: fit
              those lines to Natural Earth. Second choice, because the decoder can be wrong itself: on
              observation 15711519 its lines are 345 km away from the coasts visible in the picture
     window   none of the above: centre the picture in the pass window (error of hundreds of km)

   Pictures are then resampled to a latitude/longitude grid and written as data URIs into one JSON file.
   Blocks that were not received, or that the decoder filled by smearing neighbours, become transparent.

2. SSTV (``sstv``): audio of an FM recording -> picture. Robot 36, Martin M1, PD 90/120/160/180/240.

CLI (venv: see docs/images.md):

    python -m interp.images fetch [RECORDS.json ...] [--max-files N]
    python -m interp.images build [RECORDS.json ...] [--out PATH] [--sample PATH]
    python -m interp.images sstv RECORDING [--out PREFIX]
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import functools
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "images"  # git-ignored cache
RAW, REF = DATA / "raw", DATA / "ref"
EVIDENCE = [ROOT / "research" / "evidence" / f"03-weather-imagery-obs-{n}.json" for n in (57166, 59051)]
UA = {"User-Agent": "aoslos/0.1 (open-source globe)"}
STORAGE = {"s3.eu-central-1.wasabisys.com", "network-satnogs.freetls.fastly.net"}
NATURAL_EARTH = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
REF_FILES = ("ne_50m_coastline", "ne_50m_admin_0_boundary_lines_land", "ne_50m_land")

# MSU-MR as sent over LRPT. Scan angle: SatDump 1.2.2 projection settings. Line rate: 6.5 lines/s,
# confirmed by free fits (153.4 to 155.3 ms per line on the pictures with burnt-in coastlines).
WIDTH, SCAN_DEG, LINE_S, ROLL_DEG = 1568, 110.1, 1 / 6.5, 0.4
METEOR = {57166, 59051}
A, B = 6378.137, 6356.7523142  # WGS84, km
GROUND_KM_S = 6.6  # speed of the sub-satellite point


def unix(iso: str) -> float:
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- geometry

def orbit(tle, t):
    """Position and inertial velocity in Earth-fixed axes, km and km/s, at unix times t."""
    from sgp4.api import Satrec
    jd = np.asarray(t, float) / 86400 + 2440587.5
    day = np.floor(jd)
    err, r, v = Satrec.twoline2rv(*tle).sgp4_array(day, jd - day)
    if err.any():
        raise ValueError(f"SGP4 error {err[err > 0][0]}")
    g = np.radians((280.46061837 + 360.98564736629 * (jd - 2451545.0)) % 360)
    c, s = np.cos(g), np.sin(g)
    rot = lambda a: np.stack([c * a[:, 0] + s * a[:, 1], -s * a[:, 0] + c * a[:, 1], a[:, 2]], 1)
    return rot(r), rot(v)


def ground(tle, t, x, roll=ROLL_DEG, yaw=0.0):
    """Ground point (Earth-fixed, km) seen by pixel column x (0..1567) scanned at time t.

    Column 0 looks to the right of the flight direction: west on a southbound pass, east on a
    northbound one (such pictures therefore have south at the top).
    """
    r, v = orbit(tle, t)
    down = -r / np.array([A * A, A * A, B * B])
    down /= np.linalg.norm(down, axis=1)[:, None]
    right = np.cross(down, v)
    right /= np.linalg.norm(right, axis=1)[:, None]
    fwd = np.cross(right, down)
    th = np.radians((0.5 - np.asarray(x, float) / (WIDTH - 1)) * SCAN_DEG + roll)
    w = np.radians(yaw)
    d = (right * np.cos(w) - fwd * np.sin(w)) * np.sin(th)[:, None] + down * np.cos(th)[:, None]
    k = 1 / np.array([A, A, B])
    a, b, c = ((d * k) ** 2).sum(1), ((r * k) * (d * k)).sum(1), ((r * k) ** 2).sum(1) - 1
    disc = b * b - a * c
    dist = np.where(disc >= 0, (-b - np.sqrt(np.maximum(disc, 0))) / a, np.nan)
    return r + d * dist[:, None]


def to_ll(p):
    return (np.degrees(np.arctan2(p[:, 2] * (A / B) ** 2, np.hypot(p[:, 0], p[:, 1]))),
            np.degrees(np.arctan2(p[:, 1], p[:, 0])))


def to_ecef(lat, lon):
    la, lo, e2 = np.radians(lat), np.radians(lon), 1 - (B / A) ** 2
    n = A / np.sqrt(1 - e2 * np.sin(la) ** 2)
    return np.stack([n * np.cos(la) * np.cos(lo), n * np.cos(la) * np.sin(lo), n * (1 - e2) * np.sin(la)], -1)


# ---------------------------------------------------------------- reference map (Natural Earth, public domain)

def _features(name):
    return [f["geometry"] for f in json.loads((REF / f"{name}.geojson").read_text())["features"]]


@functools.cache
def line_tree():
    """Coastlines and land borders as a KD-tree of points at most 4 km apart."""
    from scipy.spatial import cKDTree
    pts = []
    for name in REF_FILES[:2]:
        for g in _features(name):
            for c in [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]:
                lon, lat = np.array(c)[:, :2].T
                p = to_ecef(lat, lon)
                for a, b in zip(p[:-1], p[1:]):
                    n = int(np.linalg.norm(b - a) // 4) + 1
                    pts.append(a + (b - a) * np.linspace(0, 1, n, endpoint=False)[:, None])
    return cKDTree(np.concatenate(pts))


@functools.cache
def land_mask():
    """Land (1) / sea (0) on a 0.05 degree grid, row 0 at 90 N, column 0 at 180 W."""
    im = Image.new("L", (7200, 3600))
    d = ImageDraw.Draw(im)
    for g in _features(REF_FILES[2]):
        for poly in [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]:
            for i, ring in enumerate(poly):
                d.polygon([((x + 180) * 20, (90 - y) * 20) for x, y, *_ in ring], fill=0 if i else 1)
    return np.asarray(im)


def on_map(grid, lat, lon):
    return grid[np.clip(((90 - lat) * 20).astype(int), 0, 3599), ((lon + 180) * 20).astype(int) % 7200]


# ---------------------------------------------------------------- picture quality

BH, BW = 8, 112  # LRPT sends 8 lines x 112 pixels at a time; losses come in these blocks


def valid_mask(a):
    """True where pixels were received: a uint8 image (H, W) or (H, W, 3)."""
    c = (a[..., None] if a.ndim == 2 else a).astype(np.int16)
    h, w = c.shape[0] // BH * BH, c.shape[1] // BW * BW
    ok = np.zeros(a.shape[:2], bool)
    blocks = lambda q: q.reshape(h // BH, BH, w // BW, BW).mean((1, 3))
    lost = np.zeros((h // BH, w // BW), bool)
    for i in range(c.shape[2]):
        ch = c[:h, :w, i]
        lost |= blocks(ch == 0) > 0.6  # one missing channel already gives false yellow or blue
        # A block smeared from its neighbours varies along the lines but hardly from line to line.
        # In received blocks the ratio is 0.35 or more, in smeared ones about 0.05 to 0.2.
        down = blocks(np.abs(np.diff(ch, axis=0, append=ch[-1:])))
        along = blocks(np.abs(np.diff(ch, axis=1, append=ch[:, -1:])))
        lost |= (along > 1.5) & (down < 0.25 * along)
    ok[:h, :w] = ~np.repeat(np.repeat(lost, BH, 0), BW, 1)
    return ok


def quality(a):
    """Measures plus the reason to reject, or None."""
    ok = valid_mask(a)
    g = a if a.ndim == 2 else a.max(2)
    p5, p95 = np.percentile(g[ok], [5, 95]) if ok.any() else (0, 0)
    q = {"received": round(float(ok.mean()), 3), "contrast": int(p95 - p5), "lines": int(a.shape[0])}
    why = None
    if ok.mean() < 0.35:
        why = f"only {100 * ok.mean():.0f}% of the picture was received"
    elif p95 < 32 or p95 - p5 < 12:
        why = "black or without contrast"
    elif a.shape[0] < 400:
        why = f"only {a.shape[0]} lines"
    return q, why


# ---------------------------------------------------------------- when was the first line taken?

def burnt_lines(plain, mapped):
    """Rows and columns of the yellow map lines the station's decoder drew into ``mapped``."""
    a, b = mapped.astype(int), plain.astype(int)
    hit = (np.abs(a - b).sum(2) > 30) & (a[..., 0] > 120) & (a[..., 1] > 120) & (a[..., 2] < 90)
    return np.nonzero(hit)


def fit_coast(tle, window, rows, cols):
    from scipy.optimize import minimize
    if len(rows) < 200:
        return None
    if len(rows) > 1500:
        i = np.random.default_rng(0).choice(len(rows), 1500, False)
        rows, cols = rows[i], cols[i]
    dist = lambda t0, roll=ROLL_DEG, yaw=0.0: line_tree().query(ground(tle, t0 + rows * LINE_S, cols, roll, yaw))[0]
    cost = lambda *p: np.minimum(dist(*p), 60).mean()  # capped: lakes and rivers are not in our reference
    t0 = min(np.arange(window[0] - 60, window[1] + 60, 2.0), key=cost)
    fit = minimize(lambda p: cost(t0 + p[0], p[1], p[2]), [0, ROLL_DEG, 0], method="Nelder-Mead",
                   options={"initial_simplex": [[0, ROLL_DEG, 0], [3, ROLL_DEG, 0], [0, ROLL_DEG + .5, 0], [0, ROLL_DEG, .7]], "maxiter": 300})
    s, roll, yaw = fit.x
    d = dist(t0 + s, roll, yaw)
    if np.median(d) > 15 or abs(roll) > 3 or abs(yaw) > 4:
        return None
    return {"method": "coast", "t0": float(t0 + s), "roll": float(roll), "yaw": float(yaw),
            "residual_km": round(float(np.median(d)), 1), "p90_km": round(float(np.percentile(d, 90)), 1)}


def accept(m):
    """The overall score alone is not enough: "land on one side" fits any straight coast. Close to the
    coast only the right place matches. Measured by tests/images/false_matches.py, see docs/images.md."""
    return m["score"] >= 0.35 and m["coast"] >= (0.33 if m["infrared"] else 0.5)


@functools.cache
def near_coast():
    """True within roughly 50 km of a coast, same grid as land_mask."""
    from scipy.ndimage import uniform_filter
    f = uniform_filter(land_mask().astype(np.float32), (17, 17), mode=("nearest", "wrap"))
    return (f > 0.05) & (f < 0.95)


def fit_land(tle, window, a, ok, accept=accept):
    """Match land and sea in the picture with the map, trying every possible time.

    Daylight false colour has near infrared in red and green, visible in blue: plants are yellow, sea
    blue. In infrared, land and sea differ in temperature, either way round, so the sign is left open.
    """
    n = 8
    h, w = a.shape[0] // n * n, a.shape[1] // n * n
    mean = lambda q: q[:h, :w].reshape(h // n, n, w // n, n).mean((1, 3))
    good = mean(ok.astype(float)) > 0.99
    grey = a.ndim == 2
    if grey:
        val = mean(a.astype(float))[good]
    else:
        r, b = a[..., 0].astype(float), a[..., 2].astype(float)
        if np.abs(r - b)[ok].mean() < 3:
            return None
        val = np.clip(mean(r - b) / (mean(r + b) + 20), -0.3, 0.3)[good]
    yy, xx = [q[good] for q in np.mgrid[0:h:n, 0:w:n]]
    if len(yy) < 500:
        return None
    val = (val - val.mean()) / max(val.std(), 1e-6)

    place = lambda t0: to_ll(ground(tle, t0 + yy * LINE_S, xx + n / 2))

    def corr(t0):
        land = on_map(land_mask(), *place(t0)).astype(float)
        if not 0.02 < land.mean() < 0.98:
            return -1.0
        c = float(np.mean(val * (land - land.mean())) / land.std())
        return abs(c) if grey else c

    ts = np.arange(window[0] - 60, window[1] + 60, 2.0)
    cs = np.array([corr(t) for t in ts])
    t0 = ts[cs.argmax()]
    fine = np.arange(t0 - 3, t0 + 3, 0.25)
    t0 = fine[int(np.argmax([corr(t) for t in fine]))]
    rival = cs[np.abs(ts - t0) > 40]  # best score more than ~260 km away
    margin = float(cs.max() - rival.max()) if len(rival) else 0.0
    m = {"method": "land", "t0": float(t0), "roll": ROLL_DEG, "yaw": 0.0,
         "score": round(float(cs.max()), 2), "margin": round(margin, 2),
         "coast": 0.0, "infrared": grey}
    at = place(t0)
    band, land = on_map(near_coast(), *at), on_map(land_mask(), *at)
    if band.sum() > 200 and 0.02 < land[band].mean() < 0.98:
        c = float(np.corrcoef(val[band], land[band])[0, 1])
        c *= np.sign(np.corrcoef(val, land)[0, 1])  # infrared: same way round as in the whole picture
        m["coast"] = round(float(c), 2)
    return m if not accept or accept(m) else None


def place_window(window, lines):
    """Only the pass window is known: put the picture in its middle."""
    slack = max(window[1] - window[0] - lines * LINE_S, 0) / 2
    return {"method": "window", "t0": window[0] + slack, "roll": ROLL_DEG, "yaw": 0.0,
            "error_km": int(round(max(slack, 30) * GROUND_KM_S, -1))}


# ---------------------------------------------------------------- resample to a latitude/longitude grid

def warp(a, ok, tle, pl, step):
    """RGBA picture on a regular lat/lon grid, its rectangle [W, S, E, N] and its outline [[lat, lng], ...]."""
    from scipy.interpolate import LinearNDInterpolator
    from scipy.ndimage import uniform_filter
    h = a.shape[0]
    ys = np.unique(np.r_[np.arange(0, h - 1, 24), h - 1]).astype(float)
    xs = np.unique(np.r_[np.arange(0, WIDTH - 1, 24), WIDTH - 1]).astype(float)
    yy, xx = np.meshgrid(ys, xs, indexing="ij")
    lat, lon = to_ll(ground(tle, pl["t0"] + yy.ravel() * LINE_S, xx.ravel(), pl["roll"], pl["yaw"]))
    if np.isnan(lat).any() or np.abs(lat).max() > 80:
        raise ValueError("reaches too close to a pole for a latitude/longitude picture")
    mid = lon.reshape(yy.shape)[len(ys) // 2, len(xs) // 2]
    lon = (lon - mid + 180) % 360 - 180 + mid  # continuous across the date line
    w, e, s, n = lon.min(), lon.max(), lat.min(), lat.max()
    nx, ny = int(np.ceil((e - w) / step)), int(np.ceil((n - s) / step))
    e, s = w + nx * step, n - ny * step
    glat, glon = np.meshgrid(n - (np.arange(ny) + .5) * step, w + (np.arange(nx) + .5) * step, indexing="ij")
    pix = LinearNDInterpolator(np.c_[lat, lon], np.c_[yy.ravel(), xx.ravel()])(glat, glon)
    # The convex hull of a curved strip is larger than the strip; cut by the outline instead.
    g = lambda q: q.reshape(yy.shape)
    edge = np.concatenate([np.c_[g(lat)[0], g(lon)[0]], np.c_[g(lat)[1:, -1], g(lon)[1:, -1]],
                           np.c_[g(lat)[-1, -2::-1], g(lon)[-1, -2::-1]], np.c_[g(lat)[-2:0:-1, 0], g(lon)[-2:0:-1, 0]]])
    cut = Image.new("L", (nx, ny))
    ImageDraw.Draw(cut).polygon([((o - w) / step, (n - l) / step) for l, o in edge], fill=1)
    inside = (np.asarray(cut) > 0) & ~np.isnan(pix[..., 0])
    y = np.clip(np.rint(np.nan_to_num(pix[..., 0])), 0, h - 1).astype(int)
    x = np.clip(np.rint(np.nan_to_num(pix[..., 1])), 0, WIDTH - 1).astype(int)
    k = max(int(step * 111 / 1.6), 1)  # average over about one output cell
    rgb = (np.repeat(a[..., None], 3, 2) if a.ndim == 2 else a).astype(np.float32)
    weight = uniform_filter(ok.astype(np.float32), k)
    out = np.zeros((ny, nx, 4), np.uint8)
    for i in range(3):
        avg = uniform_filter(rgb[..., i] * ok, k) / np.maximum(weight, 1e-3)
        out[..., i] = np.clip(avg[y, x], 0, 255)
    out[..., 3] = np.where(inside & ok[y, x], 255, 0)
    out[out[..., 3] == 0] = 0
    wrap = lambda v: round(float((v + 180) % 360 - 180), 4)
    outline = [[round(float(l), 3), wrap(o)] for l, o in edge[::3]]
    c = g(lat), g(lon)
    corners = [[round(float(c[0][i]), 3), wrap(c[1][i])] for i in ((0, 0), (0, -1), (-1, -1), (-1, 0))]
    return out, [wrap(w), round(float(s), 4), wrap(e), round(float(n), 4)], outline, corners


def stretch(a, ok):
    """Fixed-rule brightening so dim infrared and dawn pictures are readable. Not a measurement any more."""
    lo, hi = np.percentile(a[ok], [1, 99])
    return np.clip((a.astype(np.float32) - lo) * 255 / max(hi - lo, 1), 0, 255).astype(np.uint8)


def data_uri(rgba, quality_=72):
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "WEBP", quality=quality_, method=6)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- observations

# (file name pattern, what it shows). Composites named MSA, MCIR and *_map are not on the list: SatDump
# paints a stored map of the Earth under the clouds, so gaps look like received ground.
PRODUCTS = [
    (re.compile(r"lrpt-rgb\.png$"), "visible and near infrared, false colour"),
    (re.compile(r"221_False_Color(_uncalibrated)?\.png$"), "visible and near infrared, false colour"),
    (re.compile(r"MSU-MR-4\.png$"), "infrared, greyscale"),
]


def names(obs):
    return {d["payload_demod"].rsplit("/", 1)[-1]: d["payload_demod"] for d in obs.get("demoddata") or []}


def sun_elevation(lat, lng, t):
    """Degrees, good to about one degree."""
    n = t / 86400 + 2440587.5 - 2451545.0
    m = np.radians(357.528 + 0.9856003 * n)
    lam = np.radians(280.460 + 0.9856474 * n + 1.915 * np.sin(m) + 0.020 * np.sin(2 * m))
    dec, ra = np.arcsin(0.3978 * np.sin(lam)), np.arctan2(0.9175 * np.sin(lam), np.cos(lam))
    ha = np.radians(280.46061837 + 360.98564736629 * n + lng) - ra
    la = np.radians(lat)
    return float(np.degrees(np.arcsin(np.sin(la) * np.sin(dec) + np.cos(la) * np.cos(dec) * np.cos(ha))))


def choose(obs):
    """The one sensor picture to use, and the plain/with-map pair for placing it (or None)."""
    have = names(obs)
    pure = [n for n in have if "Filled" not in n]  # "Filled" invents the missing lines
    day = sun_elevation(obs["station_lat"], obs["station_lng"], unix(obs["start"])) > 5
    order = PRODUCTS if day else PRODUCTS[::-1]
    pic = next(((n, what) for rx, what in order for n in pure if rx.search(n)), None)
    for tag in (pure, list(have)):
        plain = next((n for n in tag if n.endswith("rgb_MSA.png")), None)
        mapped = next((n for n in tag if n.endswith("rgb_MSA_map.png")), None)
        if plain and mapped:
            return pic, (plain, mapped)
    return pic, None


def load_records(files):
    out = {}
    for f in files:
        d = json.loads(Path(f).read_text())
        for o in d if isinstance(d, list) else d.get("results", [d]):
            if not isinstance(o, dict) or any(o.get(k) is None for k in ("id", "start", "end", "station_lat", "station_lng", "tle1", "tle2")):
                continue                      # an incomplete record must not stop the others
            if o.get("norad_cat_id") in METEOR and choose(o)[0]:
                out[o["id"]] = o
    return sorted(out.values(), key=lambda o: o["start"], reverse=True)


def cached(obs, name):
    p = RAW / str(obs["id"]) / Path(name).name
    return p if p.exists() else None


def fetch(records, max_files):
    """Download what ``build`` needs, once, never more than max_files in total over all runs."""
    REF.mkdir(parents=True, exist_ok=True)
    for n in REF_FILES:
        if not (REF / f"{n}.geojson").exists():
            (REF / f"{n}.geojson").write_bytes(_get(NATURAL_EARTH + n + ".geojson"))
    log = DATA / "downloads.json"
    done = json.loads(log.read_text()) if log.exists() else []
    for o in records:
        pic, pair = choose(o)
        for name in [pic[0], *(pair or ())]:
            if cached(o, name):
                continue
            if len(done) >= max_files:
                print(f"limit of {max_files} files reached", file=sys.stderr)
                return len(done)
            url = names(o)[name]
            if urllib.parse.urlsplit(url).hostname not in STORAGE:
                print("not a SatNOGS storage address, skipped:", url, file=sys.stderr)
                continue
            p = RAW / str(o["id"]) / Path(name).name
            p.parent.mkdir(parents=True, exist_ok=True)
            done.append(url)
            log.write_text(json.dumps(done, indent=0))
            try:
                p.write_bytes(_get(url))
            except OSError as e:
                print("failed:", name, e, file=sys.stderr)
            time.sleep(1)
    return len(done)


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
        return r.read()


def read_png(path):
    im = Image.open(path)
    if im.width != WIDTH:
        raise ValueError(f"{im.width} pixels wide, expected {WIDTH} (not an unprojected MSU-MR picture)")
    if im.mode.startswith("I"):
        return (np.asarray(im).astype(np.uint32) >> 8).astype(np.uint8)
    return np.asarray(im if im.mode == "L" else im.convert("RGB"))


def locate(obs, a, ok, pair):
    """Best available placement for picture a."""
    tle, window = (obs["tle1"], obs["tle2"]), (unix(obs["start"]), unix(obs["end"]))
    coast = None
    if pair and all(cached(obs, n) for n in pair):
        plain, mapped = (np.asarray(Image.open(cached(obs, n)).convert("RGB")) for n in pair)
        if plain.shape[0] == a.shape[0]:  # "Filled" pairs can have extra lines
            coast = fit_coast(tle, window, *burnt_lines(plain, mapped))
    land = fit_land(tle, window, a, ok)
    if land and coast:
        t = a.shape[0] / 2 * LINE_S
        p = [ground(tle, [q["t0"] + t], [WIDTH / 2], q["roll"], q["yaw"]) for q in (land, coast)]
        land["decoder_map_off_km"] = int(round(float(np.linalg.norm(p[0] - p[1]))))
    return land or coast or place_window(window, a.shape[0])


def error_text(pl):
    if pl["method"] == "land":
        return "matched to the map by the land and sea visible in it, good to about 10 km in the middle, less at the left and right edges"
    if pl["method"] == "coast":
        return "placed by the map lines of the station's decoder, not checked against the picture; these can be wrong by hundreds of km"
    return f"rough: only the pass time is known, may be off by up to {pl['error_km']} km along the track"


def build(records, step=0.03):
    images, rejected, missing = [], [], 0
    for o in records:
        base = {"id": str(o["id"]), "norad": o["norad_cat_id"], "sat": o.get("sat_id"),
                "sat_name": re.sub(r"^0 ", "", o.get("tle0") or "") or str(o["norad_cat_id"]),
                "station": o["ground_station"], "station_name": o.get("station_name") or "",
                "source": f"https://network.satnogs.org/observations/{o['id']}/"}
        pic, pair = choose(o)
        path = cached(o, pic[0])
        if not path:
            missing += 1
            continue
        why = None
        try:
            a = read_png(path)
            q, why = quality(a)
            if not why:
                ok = valid_mask(a)
                pl = locate(o, a, ok, pair)
                rgba, rect, outline, corners = warp(stretch(a, ok), ok, (o["tle1"], o["tle2"]), pl, step)
        except (OSError, ValueError) as e:
            why = str(e)
        if why:
            rejected.append({**base, "time": o["start"], "reason": why})
            continue
        lines = a.shape[0]
        images.append({**base, "time": iso(pl["t0"] + lines * LINE_S / 2), "duration_s": round(lines * LINE_S),
                       "product": pic[1], "file": pic[0], "quality": q,
                       "placement": {k: v for k, v in pl.items() if k != "t0"} | {"first_line": iso(pl["t0"]), "text": error_text(pl)},
                       "rect": rect, "corners": corners, "outline": outline,
                       "size": [rgba.shape[1], rgba.shape[0]], "image": data_uri(rgba)})
        print(f"{o['id']} {base['sat_name']} {base['station_name']}: {error_text(pl)}; {len(images[-1]['image']) // 1024} KB", file=sys.stderr)
    images.sort(key=lambda i: i["time"], reverse=True)
    return {"generated": iso(time.time()), "licence": "CC BY-SA 4.0, SatNOGS Network and the station owners; resampled and brightened by Aoslos",
            "images": images, "rejected": rejected, "not_downloaded": missing}


# ---------------------------------------------------------------- SSTV

# Line layout in milliseconds: (channel, start, length). One "line" is one sync period.
# Timings as in pySSTV (MIT), which the tests use as an independent encoder.
def _pd(w, h, px):
    s = 22.08
    return {"size": (w, h), "sync": 20.0, "line": s + 4 * w * px, "rows": 2, "kind": "pd",
            "scan": [(c, s + i * w * px, w * px) for i, c in enumerate(("Y0", "Cr", "Cb", "Y1"))]}


SSTV = {
    0x08: {"name": "Robot 36", "size": (320, 240), "sync": 9.0, "line": 150.0, "rows": 1, "kind": "robot",
           "scan": [("Y", 12.0, 88.0), ("C", 106.0, 44.0)]},
    0x2C: {"name": "Martin M1", "size": (320, 256), "sync": 4.862, "line": 4.862 + 0.572 + 3 * (146.432 + 0.572), "rows": 1,
           "kind": "rgb", "scan": [(c, 5.434 + i * 147.004, 146.432) for i, c in enumerate("GBR")]},
    0x63: {"name": "PD 90", **_pd(320, 256, 0.532)}, 0x5F: {"name": "PD 120", **_pd(640, 496, 0.19)},
    0x62: {"name": "PD 160", **_pd(512, 400, 0.382)}, 0x60: {"name": "PD 180", **_pd(640, 496, 0.286)},
    0x61: {"name": "PD 240", **_pd(640, 496, 0.382)},
}


def tone(audio, rate):
    """Instantaneous audio frequency, Hz, and the sample rate it is given at."""
    from scipy.signal import resample_poly
    if rate > 24000:
        f = rate // 22050
        audio, rate = resample_poly(audio, 1, f) if f > 1 else audio, rate / f
    n = len(audio)
    spec = np.fft.fft(audio)
    f = np.fft.fftfreq(n, 1 / rate)
    spec[(f < 900) | (f > 2600)] = 0  # analytic signal of the picture band
    z = np.fft.ifft(spec)
    return np.clip(np.angle(z[1:] * np.conj(z[:-1])) * rate / (2 * np.pi), 900, 2600), rate


def sstv_decode(audio, rate):
    if len(audio) < rate:                     # shorter than any picture header
        return []
    return _sstv_decode(audio, rate)


def _sstv_decode(audio, rate):
    """All pictures in a mono recording: [{mode, start, sync, image}]."""
    f, rate = tone(np.asarray(audio, float), rate)
    cum = np.r_[0, np.cumsum(f)]
    at = lambda ms: ms * rate / 1000

    def mean(start, length):  # mean frequency from sample position start over length samples
        i = np.clip(np.rint(start).astype(int), 0, len(f) - 1)
        j = np.clip(np.maximum(np.rint(start + length).astype(int), i + 1), 1, len(f))
        return (cum[j] - cum[i]) / (j - i)

    # Header: 300 ms at 1900 Hz, 10 ms gap, 300 ms at 1900 Hz, start bit 1200, 8 bits, stop bit 1200.
    t = np.arange(0, max(len(f) - at(920), 0), at(2))
    if not len(t):
        return []
    parts = [(20, 260, 1900), (330, 260, 1900), (615, 20, 1200), (885, 20, 1200)]
    err = np.max([np.abs(mean(t + at(a), at(b)) - hz) for a, b, hz in parts], axis=0)
    out, free = [], -1.0
    for i in np.nonzero(err < 130)[0]:
        if t[i] < free:
            continue
        near = slice(i, i + 25)  # the header matches for a few tens of ms: take the best point
        s = t[near][int(np.argmin(err[near]))]
        bits = [bool(mean(np.array([s + at(640 + 30 * b + 5)]), at(20))[0] < 1200) for b in range(8)]
        code = sum(b << k for k, b in enumerate(bits[:7]))
        if sum(bits) % 2 or code not in SSTV:
            continue
        m = SSTV[code]
        lines = m["size"][1] // m["rows"]
        pos, seen = _syncs(mean, s + at(910), lines, at(m["line"]), at(m["sync"]), at)
        if seen < 0.2:
            continue
        out.append({"mode": m["name"], "start": round(s / rate, 2), "sync": round(seen, 2),
                    "image": _paint(mean, m, pos, at, len(f))})
        free = pos[-1] + at(m["line"])
    return out


def _syncs(mean, first, lines, period, length, at):
    """Straight-line fit through the 1200 Hz line pulses: corrects the sound card clock (slant)."""
    k = np.arange(lines)
    off = np.arange(-at(12), at(12), 1.0)
    pos, seen = first + k * period, 0.0
    drift = 0.0
    found = np.full(lines, np.nan)
    for i in k:  # follow the drift line by line, then fit all at once
        fr = mean(first + i * period + drift + off, length)
        j = int(np.argmin(fr))
        if fr[j] < 1330:
            found[i] = off[j] + drift
            drift += 0.2 * off[j]
    good = ~np.isnan(found)
    seen = float(good.mean())
    if good.sum() >= 10:
        for _ in range(4):
            p = np.polyfit(k[good], found[good], 1)
            good = ~np.isnan(found) & (np.abs(np.nan_to_num(found) - np.polyval(p, k)) < at(1.5))
            if good.sum() < 10:
                break
        pos = pos + np.polyval(p, k)
    return pos, seen


def _paint(mean, m, pos, at, n):
    w, h = m["size"]
    ch = {}
    for name, start, length in m["scan"]:
        px = at(length) / w
        v = mean(pos[:, None] + at(start) + np.arange(w) * px, px)
        ch[name] = np.clip((v - 1500) * 255 / 800, 0, 255)
        ch[name][pos + at(start + length) > n] = 0  # recording ended
    if m["kind"] == "rgb":
        return Image.fromarray(np.stack([ch[c] for c in "RGB"], 2).astype(np.uint8), "RGB")
    if m["kind"] == "robot":  # colour alternates: Cr on even lines, Cb on odd lines
        y, cr, cb = ch["Y"], np.repeat(ch["C"][0::2], 2, 0), np.repeat(ch["C"][1::2], 2, 0)
    else:
        y = np.empty((h, w))
        y[0::2], y[1::2] = ch["Y0"], ch["Y1"]
        cr, cb = np.repeat(ch["Cr"], 2, 0), np.repeat(ch["Cb"], 2, 0)
    return Image.fromarray(np.stack([y, cb, cr], 2).astype(np.uint8), "YCbCr").convert("RGB")


# ---------------------------------------------------------------- command line

def main(argv=None):
    p = argparse.ArgumentParser(prog="interp.images")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("records", nargs="*", default=EVIDENCE)
    f.add_argument("--max-files", type=int, default=40)
    b = sub.add_parser("build")
    b.add_argument("records", nargs="*", default=EVIDENCE)
    b.add_argument("--out", type=Path, default=ROOT / "web" / "data" / "images.json")
    b.add_argument("--sample", type=Path, help="also write a small version for the repository")
    s = sub.add_parser("sstv")
    s.add_argument("file")
    s.add_argument("--out", default=None, help="prefix for PNG files")
    a = p.parse_args(argv)
    if a.cmd == "fetch":
        print(fetch(load_records(a.records), a.max_files), "files downloaded so far")
    elif a.cmd == "build":
        recs = load_records(a.records)
        d = build(recs)
        a.out.write_text(json.dumps(d, ensure_ascii=False))
        print(f"{a.out}: {len(d['images'])} images, {len(d['rejected'])} rejected, {d['not_downloaded']} not downloaded, {a.out.stat().st_size // 1024} KB")
        if a.sample:
            d = build([r for r in recs if str(r["id"]) in {i["id"] for i in d["images"][:4]}], step=0.12) | {"sample": True, "rejected": d["rejected"], "not_downloaded": d["not_downloaded"]}
            a.sample.write_text(json.dumps(d, ensure_ascii=False))
            print(f"{a.sample}: {len(d['images'])} images, {a.sample.stat().st_size // 1024} KB")
    else:
        import soundfile
        audio, rate = soundfile.read(a.file, always_2d=True)
        found = sstv_decode(audio.mean(1), rate)
        for i, r in enumerate(found):
            r["file"] = f"{a.out or Path(a.file).stem}-{i}.png"
            r.pop("image").save(r["file"])
        print(json.dumps({"pictures": found}))


if __name__ == "__main__":
    main()
