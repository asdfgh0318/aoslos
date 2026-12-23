"""Run: .venvs/images/bin/python -m pytest tests/images -q   (from the repository root)

Tests marked "real" need data/images (python -m interp.images fetch) and are skipped without it."""
import base64
import io
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from interp import images as im  # noqa: E402

# Meteor-M N2-4 as given in SatNOGS observation 15707786.
TLE = ("1 59051U 24039A   26355.92503456 -.00000023  00000-0  93615-5 0  9998",
       "2 59051  98.7299 313.1114 0007006 355.9474   4.1646 14.22446722145959")
T0 = im.unix("2026-12-21T20:19:50Z")
real = pytest.mark.skipif(not (im.RAW / "15707785").exists() or not (im.REF / "ne_50m_land.geojson").exists(),
                          reason="no downloaded pictures")


def record(i):
    return next(o for o in im.load_records(im.EVIDENCE) if o["id"] == i)


# ---- geometry

def test_swath_width_and_symmetry():
    p = im.ground(TLE, [T0] * 3, np.array([0, 783.5, 1567]), roll=0)
    left, right = (np.linalg.norm(p[1] - p[i]) for i in (0, 2))
    assert 2600 < left + right < 3000  # published swath: 2800 km
    assert abs(left - right) < 30


def test_ground_points_lie_on_the_ellipsoid_and_convert_back():
    p = im.ground(TLE, T0 + np.arange(5) * 60.0, np.linspace(0, 1567, 5))
    assert np.allclose(((p / [im.A, im.A, im.B]) ** 2).sum(1), 1, atol=1e-6)
    assert np.allclose(im.to_ecef(*im.to_ll(p)), p, atol=0.01)


def test_column_zero_is_west_when_flying_south():
    t = T0 + np.arange(0, 6100, 20.0)
    lat, lon = im.to_ll(im.ground(TLE, t, np.full(len(t), 783.5)))
    south = [i for i in range(len(t) - 1) if lat[i + 1] < lat[i] and abs(lat[i]) < 50]
    north = [i for i in range(len(t) - 1) if lat[i + 1] > lat[i] and abs(lat[i]) < 50]
    west0 = im.to_ll(im.ground(TLE, t, np.zeros(len(t))))[1]
    d = (west0 - lon + 180) % 360 - 180
    assert all(d[i] < 0 for i in south) and all(d[i] > 0 for i in north) and south and north


def test_warp_across_the_date_line():
    t = T0 + np.arange(0, 80000, 30.0)
    lat, lon = im.to_ll(im.ground(TLE, t, np.full(len(t), 783.5)))
    i = next(i for i in range(len(t)) if abs(lat[i]) < 20 and abs(lon[i]) > 178)
    a = np.full((800, im.WIDTH), 100, np.uint8)
    rgba, (w, s, e, n), outline, corners = im.warp(a, np.ones(a.shape, bool), TLE, {"t0": t[i] - 60, "roll": 0, "yaw": 0}, 0.1)
    assert w > 0 > e and n > s and len(corners) == 4
    assert rgba.shape[1] * 0.1 == pytest.approx((e - w) % 360, abs=0.01) and rgba.shape[1] * 0.1 < 60
    assert 0.4 < (rgba[..., 3] > 0).mean() < 0.95 and all(-180 <= o <= 180 for _, o in outline)


def test_polar_picture_is_refused():
    t = T0 + np.arange(0, 6100, 10.0)
    lat, _ = im.to_ll(im.ground(TLE, t, np.full(len(t), 783.5)))
    with pytest.raises(ValueError):
        a = np.full((800, im.WIDTH), 100, np.uint8)
        im.warp(a, a > 0, TLE, {"t0": t[lat.argmax()] - 60, "roll": 0, "yaw": 0}, 0.1)


# ---- quality

def noise(h=800, lo=20, hi=200):
    return np.random.default_rng(1).integers(lo, hi, (h, im.WIDTH), np.uint8)


def test_quality_rejects_black_flat_and_short():
    assert im.quality(np.zeros((800, im.WIDTH), np.uint8))[1]
    assert "contrast" in im.quality(np.random.default_rng(1).integers(8, 13, (800, im.WIDTH), np.uint8))[1]
    assert "lines" in im.quality(noise(200))[1]
    assert im.quality(noise())[1] is None


def test_lost_and_smeared_blocks_are_masked():
    a = noise()
    a[80:160] = 0
    a[240:320] = a[239]
    ok = im.valid_mask(a)
    assert not ok[80:160].any() and not ok[240:320].any() and ok[:80].all() and ok[400:].all()


# ---- records

def test_choice_avoids_composites_with_a_painted_map():
    o = record(15711519)
    pic, pair = im.choose(o)
    assert pic[0].endswith("221_False_Color.png") and pair
    assert im.choose(record(15709205))[0][0].endswith("MSU-MR-4.png")  # night: infrared
    o = {**o, "demoddata": [d for d in o["demoddata"] if "MSA" in d["payload_demod"] or "MCIR" in d["payload_demod"]]}
    assert im.choose(o)[0] is None


def test_fetch_ignores_foreign_hosts_and_respects_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(im, "DATA", tmp_path), monkeypatch.setattr(im, "RAW", tmp_path / "raw"), monkeypatch.setattr(im, "REF", tmp_path / "ref")
    monkeypatch.setattr(im.time, "sleep", lambda s: None)
    got = []
    monkeypatch.setattr(im, "_get", lambda u: got.append(u) or b"x")
    o = record(15711519)
    assert im.fetch([o], 2) == 2 and im.fetch([o], 2) == 2
    assert sum("satnogs" in u for u in got) == 2
    bad = {**o, "id": 1, "demoddata": [{"payload_demod": "https://example.org/x/a_221_False_Color.png"}]}
    im.fetch([bad], 40)
    assert not any("example.org" in u for u in got)


# ---- placement on real pictures

@real
@pytest.mark.parametrize("i,first,tol", [(15707785, "2026-12-21T20:19:50Z", 2), (15711519, "2026-12-22T08:32:52Z", 2)])
def test_real_picture_is_placed_by_its_own_coast(i, first, tol):
    o = record(i)
    a = im.read_png(im.cached(o, im.choose(o)[0][0]))
    pl = im.fit_land((o["tle1"], o["tle2"]), (im.unix(o["start"]), im.unix(o["end"])), a, im.valid_mask(a))
    assert pl and abs(pl["t0"] - im.unix(first)) <= tol


@real
def test_land_match_agrees_with_decoder_map_where_that_is_right():
    o = record(15707785)
    pic, pair = im.choose(o)
    a = im.read_png(im.cached(o, pic[0]))
    pl = im.locate(o, a, im.valid_mask(a), pair)
    assert pl["method"] == "land" and pl["decoder_map_off_km"] < 10


@real
def test_a_wrong_orbit_is_not_matched_to_land():
    """Same picture, time window of another part of the orbit: must fall back, not invent a place."""
    o = record(15707785)
    a = im.read_png(im.cached(o, im.choose(o)[0][0]))
    s = im.unix(o["start"])
    for shift in (1500, 3000, 4500):
        o2 = {**o, "start": im.iso(s + shift), "end": im.iso(s + shift + 540)}
        assert im.locate(o2, a, im.valid_mask(a), None)["method"] == "window", shift


# ---- output

@pytest.mark.parametrize("name", ["images.sample.json", "images.json"])
def test_output_files(name):
    f = ROOT / "web" / "data" / name
    if not f.exists():
        pytest.skip("not built")
    d = json.loads(f.read_text())
    assert d["images"] and "CC BY-SA" in d["licence"]
    for i in d["images"]:
        assert re.fullmatch(r"data:image/webp;base64,[A-Za-z0-9+/=]+", i["image"])
        pic = Image.open(io.BytesIO(base64.b64decode(i["image"].split(",")[1])))
        assert list(pic.size) == i["size"] and pic.mode == "RGBA"
        w, s, e, n = i["rect"]
        assert -90 <= s < n <= 90 and -180 <= w <= 180 and -180 <= e <= 180 and (e - w) % 360 < 90
        assert "roll" in i["placement"] and len(i["corners"]) == 4 and i["placement"]["method"] in ("land", "coast", "window")
    if name.endswith("sample.json"):
        assert f.stat().st_size < 100_000


# ---- SSTV: encoded by pySSTV (independent implementation), decoded by us

def card(w, h):
    p = Image.new("RGB", (w, h), (30, 60, 160))
    d = ImageDraw.Draw(p)
    d.rectangle([w * .1, h * .1, w * .45, h * .45], fill=(230, 40, 30))
    d.rectangle([w * .55, h * .1, w * .9, h * .45], fill=(30, 200, 60))
    d.ellipse([w * .3, h * .5, w * .7, h * .95], fill=(240, 240, 240))
    return p


def sent(cls, rate=22050, noise_rms=0.0, slant=1.0, lead=2.0):
    pic = card(cls.WIDTH, cls.HEIGHT)
    x = np.fromiter(cls(pic, rate, 16).gen_values(), float)
    x = np.r_[np.zeros(int(lead * rate)), x, np.zeros(rate)]
    if slant != 1.0:
        x = np.interp(np.arange(int(len(x) * slant)) / slant, np.arange(len(x)), x)
    return pic, x + np.random.default_rng(0).normal(0, noise_rms or 1e-3, len(x))


def err(a, b):
    return float(np.abs(np.asarray(a.convert("RGB"), int) - np.asarray(b, int)).mean())


@pytest.mark.parametrize("cls,name", [("Robot36", "Robot 36"), ("MartinM1", "Martin M1"), ("PD90", "PD 90"), ("PD120", "PD 120"), ("PD180", "PD 180")])
def test_sstv_modes(cls, name):
    color = pytest.importorskip("pysstv.color")
    pic, x = sent(getattr(color, cls))
    out = im.sstv_decode(x, 22050)
    assert [r["mode"] for r in out] == [name] and abs(out[0]["start"] - 2) < 0.1
    print(name, "mean error", round(err(out[0]["image"], pic), 1))
    assert err(out[0]["image"], pic) < 12


@pytest.mark.parametrize("noise_rms,slant,limit", [(0.0, 1.0005, 12), (0.25, 1.0, 25), (0.5, 0.9997, 45)])
def test_sstv_noise_and_clock_error(noise_rms, slant, limit):
    color = pytest.importorskip("pysstv.color")
    pic, x = sent(color.Robot36, noise_rms=noise_rms, slant=slant)
    out = im.sstv_decode(x, 22050)
    assert len(out) == 1
    print("noise", noise_rms, "slant", slant, "mean error", round(err(out[0]["image"], pic), 1), "sync", out[0]["sync"])
    assert err(out[0]["image"], pic) < limit


def test_sstv_finds_nothing_in_noise_or_silence():
    assert im.sstv_decode(np.random.default_rng(3).normal(0, .3, 22050 * 60), 22050) == []
    assert im.sstv_decode(np.zeros(22050 * 5), 22050) == [] and im.sstv_decode(np.zeros(100), 22050) == []
