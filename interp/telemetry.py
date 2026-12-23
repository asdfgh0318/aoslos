"""Telemetry interpreter: raw SatNOGS demoddata frames -> named values, per satellite.

Uses the open-source satnogs-decoders package (Kaitai Struct decoders, AGPL-3.0) as a library.
Which decoder belongs to which satellite comes from the SatNOGS DB satellite records that
``ingest/snapshot.py`` already cached (``ingest/cache/satellites.json``, field ``telemetries``);
this module never calls the SatNOGS APIs.

Input frames are the per-frame ``demoddata`` files of SatNOGS observations. They are taken from
``data/frames/`` when another builder already cached them, else downloaded once from the SatNOGS
storage URL into ``data/telemetry/frames/<observation>/`` (at most ``MAX_DOWNLOADS`` files in total,
counted in ``data/telemetry/downloads.json``).

A frame is tried as stored; if it is hex written as text, as the bytes that hex stands for; if it is
text (CW decoder output), stripped and lower-cased, because the CW decoders in satnogs-decoders match
lower-case beacon text. The Morse beacons of XI-IV and SEEDS II are first brought into the layout their
decoders expect (``beacon_variants``). The first input the decoder accepts and that yields at least one
field wins. Temperatures and voltages far outside anything plausible are listed in ``suspect``; nothing
else is range-checked.

Frames that a satellite digipeated for someone on the ground (an AX.25 repeater entry with the
has-been-repeated bit set) are user traffic, not telemetry: they are counted, not reproduced
(``comms.packets`` is the interpreter for those).

CLI (run with the venv that has satnogs-decoders, see docs/telemetry.md):

    python -m interp.telemetry map                      # which fixture satellites have a decoder
    python -m interp.telemetry decode DECODER FILE...   # fields of single frames, JSON
    python -m interp.telemetry build [--download] [--max-downloads N] [--out PATH] [--sample PATH]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "data" / "fixtures"
SAT_CACHE = ROOT / "ingest" / "cache" / "satellites.json"
SNAPSHOT = ROOT / "web" / "data" / "snapshot.json"
SHARED_FRAMES = ROOT / "data" / "frames"          # cached by the packets builder; read only
OWN_DIR = ROOT / "data" / "telemetry"
OWN_FRAMES = OWN_DIR / "frames"
LEDGER = OWN_DIR / "downloads.json"
OUT = ROOT / "web" / "data" / "telemetry.json"
SAMPLE = ROOT / "web" / "data" / "telemetry.sample.json"

MAX_DOWNLOADS = 40
PER_SAT_DOWNLOADS = 8
USER_AGENT = "aoslos/0.1 (open-source globe)"
ALLOWED_HOSTS = ("https://s3.eu-central-1.wasabisys.com/satnogs-network/",
                 "https://network-satnogs.freetls.fastly.net/media/")
HISTORY_MAX = 30
HEADER_RE = re.compile(r"^(dest_callsign|dest_ssid|src_callsign|src_ssid|ctl|pid|rpt_instance_\d+_(callsign|ssid|hbit)|rpt_callsign|rpt_ssid)$")
FRAME_TIME_RE = re.compile(r"data_(\d+)_(\d{4}-\d\d-\d\d)T(\d\d)-(\d\d)-(\d\d)")
HEX_TEXT_RE = re.compile(rb"^[0-9A-Fa-f\s]+$")

LICENCE_NOTE = ("Decoded with satnogs-decoders (Libre Space Foundation, AGPL-3.0). Frames from SatNOGS "
                "Network observations, data under CC BY-SA 4.0. Machine decoding: a value is only what the "
                "decoder read from one received frame.")


# ---------------------------------------------------------------- decoders

def _lib():
    """Import satnogs-decoders lazily, so `map` and the tests of pure helpers run without it."""
    from satnogsdecoders import decoder as lib  # noqa: PLC0415
    return lib


def decoder_version() -> str:
    try:
        from importlib.metadata import version  # noqa: PLC0415
        return version("satnogs-decoders")
    except Exception:  # noqa: BLE001
        return "unknown"


def available(name: str) -> bool:
    """True if satnogs-decoders has a decoder of this name."""
    return hasattr(_lib(), name.capitalize())


def load_decoder_map(path: Path = SAT_CACHE) -> dict[int, dict]:
    """NORAD id -> {"name", "decoders": [...]} for every satellite whose DB record names a decoder."""
    out: dict[int, dict] = {}
    for s in json.loads(path.read_text()):
        names = [t.get("decoder") for t in (s.get("telemetries") or []) if t.get("decoder")]
        n = s.get("norad_cat_id")
        if names and n:
            entry = out.setdefault(n, {"name": s.get("name") or "", "decoders": []})
            for d in names:
                if d not in entry["decoders"]:
                    entry["decoders"].append(d)
    return out


def _clean(v):
    """JSON-safe, display-safe value."""
    if isinstance(v, bytes):
        return v.hex()
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return None
        return round(v, 4)
    if isinstance(v, str):
        return "".join(c if c.isprintable() else "·" for c in v).strip()
    if isinstance(v, (int, bool)) or v is None:
        return v
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return str(v)


HEX_PAIR_RE = re.compile(r"^[0-9A-Fa-f]{2}$")


def hexpack(text: str) -> bytes | None:
    """CW beacons send bytes as two-letter hex groups after a text prefix ("CUTE 88 CB AA ...").
    Decoders such as co65, kosen1 and stars read those bytes raw, right after the prefix:
    b"CUTE" + bytes.fromhex("88CBAA..."). Strict: one or more prefix words, then only hex groups to
    the end, at least two of them. Anything else (a garbled group, trailing noise) gives None."""
    toks = text.split()
    k = 0
    while k < len(toks) and not HEX_PAIR_RE.match(toks[k]):
        k += 1
    groups = toks[k:]
    if k == 0 or len(groups) < 2 or not all(HEX_PAIR_RE.match(t) for t in groups):
        return None
    return " ".join(toks[:k]).encode("ascii", "replace") + bytes.fromhex("".join(groups))


# Decoders whose Kaitai struct reads raw bytes or bits after an ASCII prefix. Fed CW text as it is,
# they turn letters and spaces into numbers and "succeed" with garbage (seen: co65 read "CUTE 88 C E"
# as v_batt 1.35 V). For text input these only get the hex-packed candidate.
BINARY_AFTER_PREFIX = {"co57", "co58", "co65", "kosen1", "stars", "aisat"}


# XI-IV: number of hex digits per beacon type (UT2 AA BB CC, UT3 DD EE FF GG, UT4 HH II JJ, UT5 KL MN OP,
# UT6 QR ST UV WX GG), from the format page the co57 decoder cites (University of Tokyo, archived 2004).
UT_DIGITS = {"2": 6, "3": 8, "4": 6, "5": 6, "6": 10}
UT_RE = re.compile(r"UT ?([2-6])((?: ?[0-9A-F])+)")
# SEEDS: hex digits after the mode, spaces not counted (G4 long housekeeping, G3, G1 short); G4 checked
# against the format PDF the co66 decoder cites (Nihon University, rev. 6), the others are the lengths
# the decoder reads. '*' is a character comms.morse could not read.
SEEDS_DIGITS = {"4": 72, "3": 48, "1": 45}
SEEDS_RE = re.compile(r"(?:JQ1YGU )?SEEDS G ?([134])((?: ?[0-9A-F*])+)")
MAX_LOST = 2


def beacon_variants(decoder_name: str, text: str) -> list[bytes]:
    """A Morse beacon in the layout its decoder reads, or [] if the text is not a complete beacon.
    The digit count must be exact, so a beacon with a missing or an extra character is refused.
    With unreadable characters ('*', SEEDS only) two variants come back, all of them 0 and all F: a
    field that differs between the two depends on a lost character and must be dropped."""
    t = " ".join(text.upper().split())
    if decoder_name == "co57":
        m = UT_RE.fullmatch(t)
        h = m.group(2).replace(" ", "") if m else ""
        if m and len(h) == UT_DIGITS[m.group(1)]:
            return [b"ut" + m.group(1).encode() + b" " + bytes.fromhex(h)]
    if decoder_name == "co66":
        m = SEEDS_RE.fullmatch(t)
        h = m.group(2).replace(" ", "") if m else ""
        if m and len(h) == SEEDS_DIGITS[m.group(1)] and h.count("*") <= MAX_LOST:
            fills = "0F" if "*" in h else "0"
            return [f"seeds{m.group(1)}{h.replace('*', f)}".lower().encode() for f in fills]
    return []


# Fields left out: internal markers of the decoders, and values the decoder computes wrongly.
INTERNAL_FIELDS = {"necessary_for_lengthcheck", "discard", "undefined", "ut",
                   "beacon", "beacon_type", "whole_beacon_ascii"}  # the last three repeat the beacon text
# co57 in satnogs-decoders 1.136.0 computes the +Y, -Y and +Z panel temperatures of UT6 from the -X
# reading (minus_x_t_upper_four_bits); the format page gives each panel its own digit.
WRONG_FIELDS = {"co57": {"plus_y_t", "minus_y_t", "plus_z_t"}}

# Units, only where the decoder's formula or the cited format document settles them.
_C, _V, _MA = "\u00b0C", "V", "mA"
UNITS = {
    "co65": {"v3_3": _V, "v5": _V, "v_batt": _V, "v_batt_main_bus": _V, "temp_com_board": _C, "temp_batt": _C},
    "co57": {"batt_v": _V, "sol_v": _V, "batt_t_ut4": _C, "battery_t_ut6": _C, "fm_transmitter_t": _C,
             "plus_x_t": _C, "minus_x_t": _C, "minus_z_t": _C, "time_counter": "s",
             **{f"{a}_{b}_i": _MA for a in ("plus", "minus") for b in "xyz"}},
    "co66": {"satellite_time": "s", "batteries_voltage": _V, "bus_voltage": _V, "cw_transmission_interval": "s",
             "battery_1_temperature": _C, "battery_2_temperature": _C, "transmitter_temperature": _C,
             "receiver_temperature": _C, **{f"solar_cell_{i}_current": _MA for i in range(1, 7)}},
    "kosen1": {"battery_temperature": _C, "battery_voltage": _V},
}
SUFFIX_UNITS = (("_temp_c", _C), ("_voltage_v", _V), ("_current_ma", _MA))
PLAUSIBLE = {_C: (-60, 100), _V: (-1, 100)}


def unit_of(decoder_name: str, field: str) -> str | None:
    u = UNITS.get(decoder_name, {}).get(field)
    return u or next((v for suf, v in SUFFIX_UNITS if field.endswith(suf)), None)


def tidy(decoder_name: str, vals: dict) -> dict:
    """Values worth showing: no empty ones, no decoder internals, none the decoder gets wrong."""
    drop = INTERNAL_FIELDS | WRONG_FIELDS.get(decoder_name, set())
    return {k: v for k, v in vals.items() if v is not None and v != "" and k not in drop}


def suspects(decoder_name: str, vals: dict) -> list[str]:
    out = []
    for k, v in vals.items():
        lim = PLAUSIBLE.get(unit_of(decoder_name, k))
        if lim and isinstance(v, (int, float)) and not lim[0] <= v <= lim[1]:
            out.append(k)
    return out


def _is_text(data: bytes) -> str | None:
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        return None
    if text.strip() and all(c.isprintable() or c in "\r\n\t" for c in text):
        return text
    return None


def candidates(data: bytes, decoder_name: str = "") -> list[tuple[str, bytes]]:
    """Inputs to try, in order. Binary frames: as stored. Text frames (CW decoder output): hex groups
    packed into bytes (lower-case prefix, then as sent), then stripped, lower-cased, as stored.
    Hex written as text: also the bytes it stands for."""
    text = _is_text(data)
    if text is None:
        return [("raw", data)]
    out: list[tuple[str, bytes]] = []
    t = text.strip()
    hp = hexpack(t)
    if hp is not None:
        hl = hexpack(t.lower())
        out.append(("text-hexpack-lowercase", hl))
        if hl != hp:
            out.append(("text-hexpack", hp))
    if decoder_name in BINARY_AFTER_PREFIX:
        return out
    s = t.encode()
    if len(s) >= 8 and HEX_TEXT_RE.match(s) and re.search(rb"\d", s):
        try:
            out.append(("hex-text", bytes.fromhex(t)))
        except ValueError:
            pass
    out.append(("text-stripped", s))
    if t.lower() != t:
        out.append(("text-lowercase", t.lower().encode()))
    if s != data:
        out.append(("raw", data))
    return out


def decode_bytes(decoder_name: str, data: bytes) -> dict:
    """Decode one frame. Returns {"ok", "input", "fields"} or {"ok": False, "error"}."""
    lib = _lib()
    cls = getattr(lib, decoder_name.capitalize(), None)
    if cls is None:
        return {"ok": False, "error": f"no decoder named {decoder_name!r} in satnogs-decoders"}
    cands = candidates(data, decoder_name)
    if not data:
        return {"ok": False, "error": "empty frame"}
    last = "no input accepted"
    variants = beacon_variants(decoder_name, _is_text(data) or "")
    if variants:
        try:
            got = [{k: _clean(v) for k, v in lib.get_fields(cls.from_bytes(b), empty=False).items()}
                   for b in variants]
            fields = {k: v for k, v in got[0].items() if all(g.get(k) == v for g in got)}
            if fields:
                return {"ok": True, "input": "beacon", "fields": fields,
                        "lost": sorted(set(got[0]) - set(fields))}
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {str(e)[:160]}"
    if not cands and not variants:
        return {"ok": False, "error": f"text frame without a complete beacon; {decoder_name} reads raw bytes"}
    for how, b in cands:
        if not b:
            continue
        try:
            frame = cls.from_bytes(b)
            fields = lib.get_fields(frame, empty=False)
        except Exception as e:  # noqa: BLE001  (Kaitai raises many kinds; any means "not this input")
            last = f"{type(e).__name__}: {str(e)[:160]}"
            continue
        if fields:
            return {"ok": True, "input": how, "fields": {k: _clean(v) for k, v in fields.items()}}
        last = "decoder returned no fields"
    return {"ok": False, "error": last}


def split_fields(fields: dict) -> tuple[dict, dict]:
    """AX.25 header fields apart from the telemetry values."""
    head = {k: v for k, v in fields.items() if HEADER_RE.match(k)}
    vals = {k: v for k, v in fields.items() if not HEADER_RE.match(k)}
    return head, vals


def is_relayed(fields: dict) -> bool:
    """True if an AX.25 repeater entry has the has-been-repeated bit: a ground user's packet."""
    return any(re.match(r"rpt_instance_\d+_hbit$", k) and v == 1 for k, v in fields.items())


def frame_time(name: str, fallback: str | None = None) -> str | None:
    """UTC time from a SatNOGS demoddata file name (data_<obs>_<YYYY-MM-DDTHH-MM-SS>[...])."""
    m = FRAME_TIME_RE.search(name)
    if not m:
        return fallback
    return f"{m.group(2)}T{m.group(3)}:{m.group(4)}:{m.group(5)}Z"


# ---------------------------------------------------------------- frames

def load_observations() -> list[dict]:
    obs = []
    for mode in ("CW", "FM", "AFSK"):
        p = FIXTURES / f"observations_{mode}.json"
        if p.exists():
            for o in json.loads(p.read_text()):
                o["_mode"] = mode
                obs.append(o)
    return obs


def _ledger() -> list[str]:
    return json.loads(LEDGER.read_text()) if LEDGER.exists() else []


def local_frame(obs: dict, url: str) -> Path | None:
    name = url.rsplit("/", 1)[1]
    for p in (OWN_FRAMES / str(obs["id"]) / name,
              SHARED_FRAMES / f"{obs['_mode']}_{obs['norad_cat_id']}_{name}"):
        if p.exists():
            return p
    return None


def download(obs: dict, url: str, ledger: list[str]) -> Path | None:
    """Fetch one demoddata file once. Only SatNOGS storage URLs; never the APIs."""
    if not url.startswith(ALLOWED_HOSTS) or "/api/" in url:
        raise ValueError(f"refusing URL outside SatNOGS storage: {url}")
    name = url.rsplit("/", 1)[1]
    if not re.fullmatch(r"[\w.\-]+", name):
        raise ValueError(f"odd file name: {name!r}")
    dest = OWN_FRAMES / str(obs["id"]) / name
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read(1 << 20)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    ledger.append(url)
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(ledger, indent=0))
    return dest


def fetch_missing(obs_list: list[dict], dmap: dict, max_downloads: int, log=print) -> int:
    """Download not-yet-cached frames of observations of decodable satellites, newest first."""
    ledger = _ledger()
    budget = max_downloads - len(ledger)
    per_sat: dict[int, int] = {}
    got = 0
    for o in sorted(obs_list, key=lambda o: o["start"], reverse=True):
        n = o["norad_cat_id"]
        if n not in dmap:
            continue
        for d in o.get("demoddata") or []:
            url = d.get("payload_demod") or ""
            if not url or local_frame(o, url) or url in ledger:
                continue
            if budget <= 0:
                log(f"download budget of {max_downloads} files used up")
                return got
            if per_sat.get(n, 0) >= PER_SAT_DOWNLOADS:
                break
            try:
                download(o, url, ledger)
                got += 1
                budget -= 1
                per_sat[n] = per_sat.get(n, 0) + 1
                log(f"downloaded {url.rsplit('/', 1)[1]} ({n})")
            except Exception as e:  # noqa: BLE001
                log(f"download failed {url}: {e}")
            time.sleep(1.0)
    return got


# ---------------------------------------------------------------- Morse text from the audio

MORSE_PY = ROOT / ".venvs" / "morse" / "bin" / "python"
MORSE_CACHE = OWN_DIR / "morse"
MORSE_PAIR_GAP_S = 25.0
MORSE_MAX_TRIM = 3


def morse_segments(obs_id: int, audio: Path, log=print) -> list[dict] | None:
    """Segments from our own Morse decoder (comms.morse, another builder's module, run in its venv),
    cached per observation. None when the decoder or the audio is not available."""
    cache = MORSE_CACHE / f"{obs_id}.json"
    src = ROOT / "comms" / "morse.py"
    if cache.exists() and not (src.exists() and src.stat().st_mtime > cache.stat().st_mtime):
        return json.loads(cache.read_text()).get("segments", [])
    if not (MORSE_PY.exists() and audio.exists() and (ROOT / "comms" / "morse.py").exists()):
        return None
    import subprocess  # noqa: PLC0415
    r = subprocess.run([str(MORSE_PY), "-m", "comms.morse", str(audio)], cwd=ROOT,
                       capture_output=True, text=True, timeout=900)
    try:
        out = json.loads(r.stdout)
    except json.JSONDecodeError:
        log(f"comms.morse gave no JSON for {audio.name}: {r.stderr[-200:]}")
        return None
    MORSE_CACHE.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out.get("segments", [])


def morse_texts(segments: list[dict]):
    """Yield (label, start_s, [segment indexes], text) to try: one segment, then two neighbouring
    segments joined (a beacon is often split at a pause), each also with up to MORSE_MAX_TRIM
    leading words dropped (noise or the callsign before the part the decoder expects)."""
    for i, s in enumerate(segments):
        groups = [("seg", [i], s.get("text", ""))]
        if i + 1 < len(segments) and segments[i + 1]["start"] - s["end"] <= MORSE_PAIR_GAP_S:
            groups.append(("pair", [i, i + 1], s.get("text", "") + " " + segments[i + 1].get("text", "")))
        for label, idx, text in groups:
            toks = text.split()
            for k in range(0, min(MORSE_MAX_TRIM, max(len(toks) - 1, 0)) + 1):
                yield (f"{label}{'+trim' + str(k) if k else ''}", s["start"], idx, " ".join(toks[k:]))


def decode_morse(decoders: list[str], segments: list[dict]) -> list[dict]:
    """Decode Morse segments; each segment is used at most once."""
    used: set[int] = set()
    found = []
    for label, start, idx, text in morse_texts(segments):
        if used & set(idx) or len(text) < 4:
            continue
        for dec in decoders:
            res = decode_bytes(dec, text.encode("ascii", "replace"))
            if res["ok"]:
                used |= set(idx)
                found.append({"start": start, "segments": idx, "text": text, "how": label,
                              "decoder": dec, "input": res["input"], "fields": res["fields"],
                              "lost": res.get("lost", []),
                              "conf": min(segments[j].get("conf", 0) for j in idx)})
                break
    return found


def fixture_audio() -> dict[int, Path]:
    p = FIXTURES / "index.json"
    if not p.exists():
        return {}
    return {e["id"]: ROOT / e["file"] for e in json.loads(p.read_text()) if e.get("mode") == "CW"}


def _plus_seconds(iso: str, s: float) -> str:
    t = dt.datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ") + dt.timedelta(seconds=float(s))
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- build

def _numeric(vals: dict) -> dict:
    return {k: v for k, v in vals.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


def _record(entry: dict, o: dict, time_: str | None, decoder: str, how: str, fields: dict, source: str,
            text: str | None = None, conf: float | None = None, lost: list | None = None) -> None:
    head, vals = split_fields(fields)
    vals = tidy(decoder, vals)
    rec = {"time": time_, "obs": o["id"], "station": o.get("ground_station"),
           "station_name": o.get("station_name", ""), "decoder": decoder, "input": how, "source": source,
           "values": vals, "header": head, "suspect": suspects(decoder, vals),
           "units": {k: u for k in vals if (u := unit_of(decoder, k))}}
    if text is not None:
        rec["text"] = text
        rec["conf"] = conf
    if lost:
        rec["lost"] = tidy(decoder, dict.fromkeys(lost, 1))
        rec["lost"] = sorted(rec["lost"])
    entry["_recs"].append(rec)
    entry["history"].append({"time": time_, "obs": o["id"], "station": rec["station"], "source": source,
                             "values": _numeric(vals)})
    if entry["latest"] is None or _rank(rec) > _rank(entry["latest"]):
        entry["latest"] = rec


def newest_values(recs: list[dict]) -> list[dict]:
    """Satellites split their telemetry over several packet or beacon types. Newest value of every
    field, grouped by the frame it came from, newest frame first."""
    seen: set[str] = set()
    out = []
    for r in sorted(recs, key=lambda r: (r["time"] or "", len(r["values"])), reverse=True):
        vals = {k: v for k, v in r["values"].items() if k not in seen}
        seen |= set(vals)
        if vals:
            out.append({k: v for k, v in r.items() if k != "header"} | {
                "values": vals, "suspect": [k for k in r["suspect"] if k in vals],
                "units": {k: u for k, u in r["units"].items() if k in vals}})
    return out


def _rank(rec: dict) -> tuple:
    """Order for "latest": a record with numeric values beats a text-only one (a status line such
    as LAPAN-A2's ">  6C Bravo ..."), then the newer time, then more values."""
    n = len(_numeric(rec["values"]))
    return (n > 0, rec["time"] or "", n)


def build(download_first: bool = False, max_downloads: int = MAX_DOWNLOADS, log=print,
          use_morse: bool = False) -> dict:
    dmap_all = load_decoder_map()
    obs_list = load_observations()
    if download_first:
        fetch_missing(obs_list, dmap_all, max_downloads, log)
    audio = fixture_audio() if use_morse else {}

    snap_sats = {}
    if SNAPSHOT.exists():
        for s in json.loads(SNAPSHOT.read_text()).get("satellites", []):
            snap_sats[s["norad"]] = s
    names = {}
    for o in obs_list:
        n = o["norad_cat_id"]
        names[n] = (dmap_all.get(n) or {}).get("name") or (snap_sats.get(n) or {}).get("name") or str(n)

    sats: dict[int, dict] = {}
    for o in obs_list:
        n = o["norad_cat_id"]
        entry = sats.setdefault(n, {
            "norad": n, "name": names[n], "decoders": list((dmap_all.get(n) or {}).get("decoders", [])),
            "observations": 0, "frames_listed": 0, "frames": 0, "decoded": 0, "relayed": 0, "failed": 0,
            "morse_segments": 0, "morse_decoded": 0,
            "latest": None, "groups": [], "history": [], "failures": [], "_recs": [],
        })
        entry["observations"] += 1
        entry["frames_listed"] += len(o.get("demoddata") or [])
        if not entry["decoders"]:
            continue
        for d in o.get("demoddata") or []:
            url = d.get("payload_demod") or ""
            p = local_frame(o, url) if url else None
            if not p:
                continue
            entry["frames"] += 1
            data = p.read_bytes()
            res = None
            for dec in entry["decoders"]:
                if not available(dec):
                    res = {"ok": False, "error": f"decoder {dec!r} not in satnogs-decoders {decoder_version()}"}
                    continue
                res = decode_bytes(dec, data)
                if res["ok"]:
                    res["decoder"] = dec
                    break
            if not res or not res["ok"]:
                entry["failed"] += 1
                if len(entry["failures"]) < 5:
                    entry["failures"].append({"obs": o["id"], "file": p.name, "error": (res or {}).get("error", ""),
                                              "frame_text": data.decode("ascii", "replace")[:60] if data.isascii() else ""})
                continue
            if is_relayed(res["fields"]):
                entry["relayed"] += 1
                continue
            entry["decoded"] += 1
            _record(entry, o, frame_time(p.name, o.get("start")), res["decoder"], res["input"],
                    res["fields"], "satnogs-frame")

        if use_morse and o["id"] in audio:
            segs = morse_segments(o["id"], audio[o["id"]], log)
            if segs is None:
                continue
            entry["morse_segments"] += len(segs)
            found = decode_morse([d for d in entry["decoders"] if available(d)], segs)
            entry["morse_decoded"] += len(found)
            for f in found:
                _record(entry, o, _plus_seconds(o["start"], f["start"]), f["decoder"],
                        f"morse-{f['how']}/{f['input']}", f["fields"], "morse-audio",
                        text=f["text"], conf=f["conf"], lost=f["lost"])

    for e in sats.values():
        e["groups"] = newest_values(e.pop("_recs"))
        e["numeric"] = any(_numeric(g["values"]) for g in e["groups"])
        e["history"].sort(key=lambda h: h["time"] or "")
        e["history"] = e["history"][-HISTORY_MAX:]
        if not e["decoders"]:
            e["status"] = "no_decoder"
        elif e["decoded"] or e["morse_decoded"]:
            e["status"] = "decoded"
        elif e["relayed"]:
            e["status"] = "only_relayed"
        elif e["frames"]:
            e["status"] = "undecodable"
        else:
            e["status"] = "no_frames"

    lst = sorted(sats.values(), key=lambda e: (e["status"] != "decoded", e["name"]))
    cov = {
        "satellites": len(lst),
        "with_decoder": sum(1 for e in lst if e["decoders"]),
        "decoded": sum(1 for e in lst if e["status"] == "decoded"),
        "decoded_with_numbers": sum(1 for e in lst if e["numeric"]),
        "decoded_text_only": [e["name"] for e in lst if e["status"] == "decoded" and not e["numeric"]],
        "observations": len(obs_list),
        "observations_with_frames": sum(1 for o in obs_list if o.get("demoddata")),
        "frames_listed": sum(e["frames_listed"] for e in lst),
        "frames_tried": sum(e["frames"] for e in lst),
        "frames_decoded": sum(e["decoded"] for e in lst),
        "frames_relayed": sum(e["relayed"] for e in lst),
        "frames_failed": sum(e["failed"] for e in lst),
        "decoded_from_satnogs_frames": sum(1 for e in lst if e["decoded"]),
        "morse_used": bool(use_morse),
        "morse_segments": sum(e["morse_segments"] for e in lst),
        "morse_decoded": sum(e["morse_decoded"] for e in lst),
        "decoded_only_via_morse": [e["name"] for e in lst if e["morse_decoded"] and not e["decoded"]],
        "by_status": {s: [e["name"] for e in lst if e["status"] == s]
                      for s in ("decoded", "only_relayed", "undecodable", "no_frames", "no_decoder")},
    }
    # Decoder names for every in-orbit satellite of the snapshot, so the page can say
    # "a decoder exists, no frames processed yet" for satellites outside the fixtures.
    known = {str(n): v["decoders"] for n, v in sorted(dmap_all.items()) if n in snap_sats}
    return {
        "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "decoder_package": f"satnogs-decoders {decoder_version()}",
        "note": LICENCE_NOTE,
        "input": "fixture observations (data/fixtures/observations_*.json)"
                 + (" and comms.morse text of the CW fixture audio" if use_morse else ""),
        "coverage": cov,
        "decoders": known,
        "satellites": lst,
    }


SUMMARY_KEYS = ("norad", "name", "decoders", "observations", "frames_listed", "frames", "decoded", "relayed",
                "failed", "morse_segments", "morse_decoded", "status", "numeric")


def make_sample(full: dict, max_sats: int = 7, max_history: int = 3) -> dict:
    """Small extract that is safe to publish: satellites' own beacons only (relayed user frames
    are never in the output anyway), no failure texts, no station names (the page looks the station up by id in the snapshot)."""
    keep = [e for e in full["satellites"] if e["status"] == "decoded"][:max_sats]
    sample_sats = []
    for e in keep:
        def anon(r):
            return {k: v for k, v in r.items() if k != "station_name"}
        sample_sats.append({k: e[k] for k in SUMMARY_KEYS}
                           | {"latest": anon(e["latest"]), "groups": [anon(g) for g in e["groups"]],
                              "history": e["history"][-max_history:], "failures": []})
    nodec = [e for e in full["satellites"] if e["status"] == "no_decoder"][:2]
    for e in nodec:
        sample_sats.append({k: e[k] for k in SUMMARY_KEYS}
                           | {"latest": None, "groups": [], "history": [], "failures": []})
    return {
        "generated": full["generated"], "decoder_package": full["decoder_package"],
        "note": full["note"] + " SAMPLE: a small extract of real decoded frames from 22 Dec 2026.",
        "input": full["input"], "sample": True,
        "coverage": {k: v for k, v in full["coverage"].items() if k != "by_status"},
        "decoders": {k: v for k, v in full["decoders"].items()
                     if int(k) in {e["norad"] for e in sample_sats}},
        "satellites": sample_sats,
    }


# ---------------------------------------------------------------- CLI

def _cmd_map() -> dict:
    dmap = load_decoder_map()
    seen: dict[int, dict] = {}
    for o in load_observations():
        n = o["norad_cat_id"]
        e = seen.setdefault(n, {"norad": n, "name": (dmap.get(n) or {}).get("name", ""),
                                "decoders": (dmap.get(n) or {}).get("decoders", []),
                                "modes": set(), "obs": 0, "frames_listed": 0})
        e["modes"].add(o["_mode"])
        e["obs"] += 1
        e["frames_listed"] += len(o.get("demoddata") or [])
    rows = sorted(seen.values(), key=lambda e: (not e["decoders"], e["norad"]))
    for r in rows:
        r["modes"] = sorted(r["modes"])
        try:
            r["in_package"] = [d for d in r["decoders"] if available(d)]
        except ImportError:
            r["in_package"] = None
    return {"satellites": len(rows), "with_decoder": sum(1 for r in rows if r["decoders"]), "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m interp.telemetry", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="decoder per fixture satellite")
    d = sub.add_parser("decode", help="decode frame files with one decoder")
    d.add_argument("decoder")
    d.add_argument("files", nargs="+")
    b = sub.add_parser("build", help="write web/data/telemetry.json and the sample")
    b.add_argument("--download", action="store_true", help="fetch missing demoddata files (capped)")
    b.add_argument("--max-downloads", type=int, default=MAX_DOWNLOADS)
    b.add_argument("--morse", action="store_true",
                   help="also run comms.morse on the CW fixture audio and decode its text")
    b.add_argument("--out", default=str(OUT))
    b.add_argument("--sample", default=str(SAMPLE))
    a = ap.parse_args(argv)

    if a.cmd == "map":
        print(json.dumps(_cmd_map(), indent=1))
    elif a.cmd == "decode":
        res = []
        for f in a.files:
            r = decode_bytes(a.decoder, Path(f).read_bytes())
            r["file"] = Path(f).name
            res.append(r)
        print(json.dumps({"decoder": a.decoder, "frames": res}, indent=1, ensure_ascii=False))
    else:
        full = build(a.download, min(a.max_downloads, MAX_DOWNLOADS), log=lambda m: print(m, file=sys.stderr),
                     use_morse=a.morse)
        Path(a.out).write_text(json.dumps(full, separators=(",", ":"), ensure_ascii=False))
        if a.sample:
            Path(a.sample).write_text(json.dumps(make_sample(full), indent=1, ensure_ascii=False))
        c = full["coverage"]
        print(json.dumps({k: v for k, v in c.items()}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
