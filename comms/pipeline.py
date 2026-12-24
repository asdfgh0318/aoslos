"""Recordings -> events: runs every interpreter over SatNOGS recordings and writes web/data/comms.json.

    python3 -m comms.pipeline                       # data/fixtures/index.json -> web/data/comms.json
    python3 -m comms.pipeline --only 15701964 --out /tmp/x.json --no-cache
    python3 -m comms.pipeline --fetch-frames 20     # also download missing decoded-frame files (at most 40)
    python3 -m comms.pipeline --list web/data/comms.json [--mask]     # events as a Markdown table
    python3 -m comms.pipeline --public web/data/comms.sample.json     # the copy that may be published

Needs only the standard library. The interpreters with dependencies (activity, morse, speech) run through
their CLIs, each with its own python: env AOSLOS_PY_<MODULE>, else .venvs/<module>/bin/python, else this one.
packets, callsigns and distress are standard library only and are imported.

Per recording:
  1. comms.activity finds segments (voice, morse, data, carrier); every segment becomes one event, unless 2-4
     put something better in its place.
  2. comms.morse reads the whole file when there is a morse segment; a reading counts only where it overlaps one.
  3. comms.speech likewise for voice. On voice repeaters it may also fill `carrier` and `data` segments with at
     least 2 dB of quieting (the activity builder's advice: that is where faint speech ends up).
     Both get the whole file, not a cut-out: they need the noise around a transmission as a reference.
  4. comms.packets parses the frames SatNOGS decoded. Readable frames become `packet` events; the others make a
     `data` event. SatNOGS's own reading of a CW recording is not used: it is Morse, which step 2 reads.
A missing or failing module is skipped and named in the report (data/pipeline/report.json, and on stderr).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "data" / "pipeline"                       # git-ignored: cache, frames, report
INDEX = ROOT / "data" / "fixtures" / "index.json"
SNAPSHOT = ROOT / "web" / "data" / "snapshot.json"
OUT = ROOT / "web" / "data" / "comms.json"
FRAME_DIRS = [WORK / "frames", ROOT / "data" / "frames", ROOT / "data" / "morse_ref"]
USER_AGENT = "aoslos/0.1 (open-source globe)"
FRAME_HOSTS = ("https://s3.eu-central-1.wasabisys.com/satnogs-network/", "https://network-satnogs.freetls.fastly.net/media/")
MAX_FETCH = 40
TIMEOUT = 1800

QUIETING_MIN_DB = 2.0          # carrier/data segments this strong on a voice repeater may hold speech
MORSE_SURE = 0.75              # the Morse builder's limit for text to be shown as plain text
FRAME_LAG_S = 8.0              # SatNOGS names a frame file up to some seconds after the signal
VOICE_TX = re.compile(r"voice|repeater|transceiver|transponder|crew", re.I)
VOICE_MODES = {"FM", "FMN", "NFM", "AM", "SSB", "USB", "LSB"}
AMATEUR = [(28e6, 29.7e6), (50e6, 54e6), (144e6, 148e6), (420e6, 450e6)]
POSITIONS = [
    re.compile(r"\d+\.\d{4}[NS] \d+\.\d{4}[EW]"),                                 # comms.packets' own format
    re.compile(r"\d{4}\.[\d ]{1,3}[NS].\d{5}\.[\d ]{1,3}[EW]"),                    # APRS, plain
    re.compile(r"(?:(?<=[*:>])|(?<=^))[!=/@](?:\d{6}[zh/])?[/\\A-Za-j][!-{]{8}.{3}"),  # APRS, compressed
    re.compile(r"(?<=:)[`'][ -~]{8}\S*"),                                             # Mic-E inside a relayed packet
    re.compile(r"\$G[A-Z]{4},[^ ]*"),                                                # NMEA sentence
    re.compile(r"\b\d{1,3}\s*(?:°|deg)\s*\d{1,2}(?:[.,]\d+)?\s*(?:'|min)?\s*(?:\d{1,2}(?:[.,]\d+)?\s*\"?)?\s*[NSEW]\b", re.I),  # degrees and minutes
    re.compile(r"\b\d{1,2}[.,]\d{2,}\s*°?\s*[NS]\b[\s,;/]*\d{1,3}[.,]\d{2,}\s*°?\s*[EW]\b", re.I),
    re.compile(r"(?<![\d.,])-?\d{1,2},\d{4,}\s+-?\d{1,3},\d{4,}(?![\d.,])"),                                    # decimal comma
    re.compile(r"-?\d{1,3}\.\d{3,}\s*°?\s*[NSns]?\s*[,; /]\s*-?\d{1,3}\.\d{3,}(?:\s*°?\s*[EWew]\b)?"),  # decimal degrees
]
FRAME_TIME = re.compile(r"_(\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d)")


# ------------------------------------------------------------------ running the interpreters

class Unavailable(Exception):
    pass


def python_for(module: str) -> str:
    env = os.environ.get(f"AOSLOS_PY_{module.upper()}")
    if env:
        return env
    v = ROOT / ".venvs" / module / "bin" / "python"
    return str(v) if v.exists() else sys.executable


def run_cli(module: str, audio: Path, *args: str, cache: bool = True) -> dict:
    """One interpreter over one file, through its CLI. The cache is keyed on the module, the file and the arguments."""
    src = ROOT / "comms" / f"{module}.py"
    if not src.exists():
        raise Unavailable(f"comms/{module}.py is missing")
    env = os.environ.get("AOSLOS_SPEECH_MODEL", "") if module == "speech" else ""
    st = audio.stat()
    key = hashlib.sha256(json.dumps([src.read_bytes().hex(), str(audio), st.st_size, st.st_mtime_ns, args, env]).encode()).hexdigest()[:16]
    hit = WORK / "cache" / f"{audio.stem}.{module}.{key}.json"
    if cache and hit.exists():
        return json.loads(hit.read_text())
    try:
        p = subprocess.run([python_for(module), "-m", f"comms.{module}", str(audio), *args],
                           cwd=ROOT, capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unavailable(f"comms.{module}: {type(e).__name__}") from e
    if p.returncode:
        raise Unavailable(f"comms.{module} exited {p.returncode}: {p.stderr.strip()[-300:]}")
    try:
        res = json.loads(p.stdout[p.stdout.index("{"):])
        if not isinstance(res["segments"], list):
            raise ValueError("segments is not a list")
    except (ValueError, KeyError) as e:
        raise Unavailable(f"comms.{module}: output is not the agreed JSON ({e})") from e
    hit.parent.mkdir(parents=True, exist_ok=True)
    hit.write_text(json.dumps(res, ensure_ascii=False))
    return res


def text_tools():
    """(extract, scan, scan_frame, parse_file); each None if its module cannot be imported."""
    out, problems = [], []
    for module, names in (("callsigns", ("extract",)), ("distress", ("scan", "scan_frame")), ("packets", ("parse_file",))):
        try:
            m = __import__(f"comms.{module}", fromlist=["x"])
            out += [getattr(m, n) for n in names]
        except Exception as e:                                   # another builder's file: report, do not crash
            out += [None] * len(names)
            problems.append(f"comms.{module}: {type(e).__name__}: {e}")
    return out, problems


# ------------------------------------------------------------------ small helpers

def parse_time(s: str) -> datetime:
    t = datetime.fromisoformat(s)
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def overlap(a: dict, b: dict) -> float:
    return min(a["end"], b["end"]) - max(a["start"], b["start"])


def is_voice_channel(rec: dict) -> bool:
    return (rec["mode"].upper() in VOICE_MODES and bool(VOICE_TX.search(rec.get("tx") or ""))
            and any(lo <= rec["freq"] <= hi for lo, hi in AMATEUR))


def fill(slots: list[dict], readings: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """Match readings (text with times) to activity segments.
    -> (readings with .snr_db and .slot_kind of the segment they overlap most, segments nobody read, stray readings)."""
    used, kept, stray = set(), [], []
    for r in readings:
        hits = [(overlap(r, s), i) for i, s in enumerate(slots) if overlap(r, s) > 0]
        if not hits:
            stray.append(r)
            continue
        used.update(i for _, i in hits)
        best = slots[max(hits)[1]]
        kept.append({**r, "snr_db": best.get("snr_db"), "slot_kind": best["kind"]})
    return kept, [s for i, s in enumerate(slots) if i not in used], stray


# ------------------------------------------------------------------ frames

def frame_files(obs: dict, budget: list[int]) -> tuple[list[tuple[Path, datetime]], int]:
    """Local files of the frames SatNOGS decoded, with their times; missing ones are fetched while budget[0] > 0."""
    found, missing = [], 0
    for d in obs.get("demoddata") or []:
        url = d.get("payload_demod") or ""
        name = url.rsplit("/", 1)[-1]
        m = FRAME_TIME.search(name)
        if not m or not re.fullmatch(r"[\w.\-]+", name):
            missing += 1
            continue
        path = next((p for dr in FRAME_DIRS if dr.is_dir() for p in dr.iterdir() if p.name == name or p.name.endswith("_" + name)), None)
        if path is None and budget[0] > 0 and url.startswith(FRAME_HOSTS):
            budget[0] -= 1
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=30) as r:
                    body = r.read(65536)
                path = FRAME_DIRS[0] / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
            except OSError as e:
                print(f"  frame {name}: {e}", file=sys.stderr)
        if path is None:
            missing += 1
        else:
            found.append((path, datetime.strptime(m[1], "%Y-%m-%dT%H-%M-%S").replace(tzinfo=timezone.utc)))
    return sorted(found, key=lambda x: (x[1], x[0].name)), missing


LOCATOR = re.compile(r"\b([A-R]{2}\d{2})[A-X]{2}(?:\d{2}(?:[A-X]{2})?)?\b", re.I)          # JO92KF12 -> JO92 (about 100 km)
CONTACT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\+\d[\d ()-]{7,}\d")


def withhold_positions(text: str) -> str:
    """A ground station's position can be someone's home. E-mail addresses and phone numbers go too."""
    for rx in POSITIONS:
        text = rx.sub("(coordinates withheld)", text)
    return CONTACT.sub("(contact withheld)", LOCATOR.sub(r"\1", text))


REMOVED = Path.home() / ".config" / "aoslos" / "removed.json"
KEEP_DAYS = 7


def removed() -> dict:
    """What people asked us to take down: {"observations": [id], "events": ["id"], "callsigns": ["SP5XYZ"]}. Never in the repo."""
    d = json.loads(REMOVED.read_text()) if REMOVED.exists() else {}       # a damaged file must stop everything, not be ignored
    return {"observations": {int(x) for x in d.get("observations", [])}, "events": set(d.get("events", [])),
            "callsigns": {re.sub(r"[^A-Z0-9]", "", x.upper()) for x in d.get("callsigns", [])}}


def without_removed(events: list[dict], gone: dict) -> list[dict]:
    """A callsign takes its whole recording with it: speech recognition rarely writes a callsign the same way twice."""
    obs = lambda e: str(e["id"]).split("-")[0]
    hit = {obs(e) for e in events if gone["callsigns"] and (gone["callsigns"] & set(e.get("callsigns") or [])
           or any(c in re.sub(r"[^A-Z0-9]", "", (e.get("text") or "").upper()) for c in gone["callsigns"]))}
    hit |= {str(x) for x in gone["observations"]}
    return [e for e in events if obs(e) not in hit and e["id"] not in gone["events"]]


def recent_only(events: list[dict], now: datetime, days: float = KEEP_DAYS) -> list[dict]:
    return [e for e in events if now - parse_time(e["time"]) <= timedelta(days=days)]


def packet_text(fr: dict) -> str:
    """'SRC via DIGI*: words', without coordinates."""
    text = withhold_positions(fr.get("text") or "").strip()
    head = fr.get("src") or ""
    if head and fr.get("via"):
        head += " via " + ", ".join(fr["via"])
    return f"{head}: {text}" if head and text else text


# ------------------------------------------------------------------ one recording

def interpret(rec: dict, obs: dict, tools, report: dict, budget: list[int], cache: bool = True) -> list[dict]:
    """-> bare events: start, end, kind, text, lang, conf, callsigns, help, help_terms, snr_db (+ note fields)."""
    extract, scan, scan_frame, parse_file = tools
    audio = ROOT / rec["file"]
    log = report["recordings"].setdefault(str(rec["id"]), {})

    def run(module, *args):
        try:
            return run_cli(module, audio, *args, cache=cache)["segments"]
        except Unavailable as e:
            report["problems"].append(f"{rec['id']}: {e}")
            report["incomplete"] = True
            return None

    def event(start, end, kind, text="", lang="", conf=0.0, snr=None, flag=None, calls_from=None, **extra):
        flag = flag or (scan(text, kind) if scan and text else {"flag": False, "terms": []})
        text = withhold_positions(text)
        src = text if calls_from is None else calls_from
        snr = snr if isinstance(snr, (int, float)) and math.isfinite(snr) else None
        # single letters are a spelled callsign in speech, but only broken characters in Morse
        return {"start": start, "end": end, "kind": kind, "text": text, "lang": lang, "conf": conf,
                # none from speech: no callsign in the test recordings came out right, and a wrong one points at a real person
                "callsigns": list(extract(src, spelled=False)) if extract and src and kind != "voice" else [],
                "help": bool(flag["flag"]), "help_terms": list(flag["terms"]) if flag["flag"] else [], "snr_db": snr, **extra}

    segs = run("activity", "--tx-mode", rec["mode"]) or []
    log["activity"] = {k: sum(s["kind"] == k for s in segs) for k in ("voice", "morse", "data", "carrier")}
    events, rest = [], [s for s in segs if s["kind"] in ("data", "carrier")]

    # Morse
    slots = [s for s in segs if s["kind"] == "morse"]
    if slots:
        got, unread, stray = fill(slots, run("morse") or [])
        for r in got:
            sure = r["conf"] >= MORSE_SURE
            # letters guessed from noise often look like a callsign, so none are taken from an unsure reading
            events.append(event(r["start"], r["end"], "morse", r["text"], "", r["conf"], r["snr_db"],
                                calls_from=r["text"] if sure else "", wpm=r.get("wpm"), **({} if sure else {"uncertain": True})))
        events += [event(s["start"], s["end"], "morse", snr=s.get("snr_db")) for s in unread]
        log["morse"] = {"read": len(got), "unread": len(unread), "stray": stray}

    # voice
    slots = [s for s in segs if s["kind"] == "voice"]
    faint = [s for s in rest if is_voice_channel(rec) and s.get("detector") == "quieting" and (s.get("snr_db") or 0) >= QUIETING_MIN_DB]
    if slots or faint:
        got, unread, stray = fill(slots + faint, run("speech") or [])
        for r in got:
            events.append(event(r["start"], r["end"], "voice", r["text"], r.get("lang") or "", r["conf"], r["snr_db"], uncertain=True))
        # packet bursts can sound like speech to the detector: without words, believe the catalogue
        events += [event(s["start"], s["end"], "voice" if is_voice_channel(rec) else "data", snr=s.get("snr_db")) for s in unread if s["kind"] == "voice"]
        read_faint = [s for s in faint if s not in unread]
        rest = [s for s in rest if s not in read_faint]
        log["speech"] = {"read": len(got), "unread": len(unread), "from_faint": len(read_faint), "stray": stray}

    # frames decoded by SatNOGS
    files, missing = frame_files(obs, budget)
    start = parse_time(rec["start"])
    if rec["mode"].upper() == "CW":
        log["satnogs_cw"] = [[round((t - start).total_seconds()), p.read_text("latin-1").strip()] for p, t in files]
    elif files and parse_file:
        bursts: dict[int, dict] = {}                      # index in rest -> unreadable frames that came from it
        for path, t in files:
            fr = parse_file(path)
            at = max(0.0, (t - start).total_seconds())
            near = [i for i, s in enumerate(rest) if s["start"] - 1 <= at <= s["end"] + FRAME_LAG_S]
            # the file is written after the signal, so a burst that had ended by then beats one still going on
            i = min(near, key=lambda i: (rest[i]["end"] > at, abs(rest[i]["end"] - at))) if near else None
            seg = rest[i] if i is not None else {"start": at, "end": at, "snr_db": None}
            text = packet_text(fr)
            b = bursts.setdefault(i if i is not None else -1 - int(at), {"seg": seg, "binary": 0, "calls": set()})
            if text:
                b["readable"] = True
                # conf is null: SatNOGS gives none, and neither the parser nor we measured any
                events.append(event(seg["start"], seg["end"], "packet", text, "", None, seg.get("snr_db"),
                                    flag=scan_frame(fr) if scan_frame else None,
                                    calls_from=" ".join([fr.get("src") or "", *(v.rstrip("*") for v in fr.get("via") or []), fr.get("text") or ""])))
            else:
                b["binary"] += 1
                b["calls"].add(fr.get("src") or "")
        for b in bursts.values():
            if b["binary"]:
                events.append(event(b["seg"]["start"], b["seg"]["end"], "data", snr=b["seg"].get("snr_db"),
                                    calls_from=" ".join(sorted(b["calls"])), frames=b["binary"]))
        rest = [s for i, s in enumerate(rest) if i not in bursts]
        log["frames"] = {"files": len(files), "outside_any_segment": sum(k < 0 for k in bursts)}
    if missing:
        log["frames_not_local"] = missing

    events += [event(s["start"], s["end"], s["kind"], snr=s.get("snr_db")) for s in rest]
    return sorted(events, key=lambda e: (e["start"], e["end"], e["kind"]))


# ------------------------------------------------------------------ all recordings

def load_observations(folder: Path) -> dict[int, dict]:
    """Full observation records, kept beside the index they belong to."""
    out = {}
    for p in sorted(folder.glob("observations_*.json")):
        for o in json.loads(p.read_text()):
            out[o["id"]] = o
    return out


def build(index: list[dict], observations: dict, snapshot: dict, budget: int = 0, cache: bool = True) -> tuple[dict, dict]:
    sats = {s["norad"]: s for s in snapshot["satellites"] if s.get("norad")}
    tools, problems = text_tools()
    report = {"problems": problems, "recordings": {}}
    left, events = [min(budget, MAX_FETCH)], []
    for rec in index:
        obs = observations.get(rec["id"])
        if obs is None or not (ROOT / rec["file"]).exists():
            report["problems"].append(f"{rec['id']}: no observation record or no audio, skipped")
            continue
        sat, t0 = sats.get(rec["norad"]), parse_time(rec["start"])
        if sat is None:
            report["problems"].append(f"{rec['id']}: NORAD {rec['norad']} is not in the snapshot")
        bare = interpret(rec, obs, tools, report, left, cache)
        used = {}
        for e in bare:
            start, end = e.pop("start"), e.pop("end")
            # from what and when, not from the position in the list: a rerun must not give an old id to another event
            eid = f"{rec['id']}-{e['kind'][0]}{round(start * 10)}"
            used[eid] = used.get(eid, 0) + 1
            events.append({
                "id": eid if used[eid] == 1 else f"{eid}-{used[eid]}", "time": iso(t0 + timedelta(seconds=start)), "duration_s": round(end - start, 1),
                "kind": e.pop("kind"), "sat": sat["id"] if sat else "", "norad": rec["norad"], "sat_name": sat["name"] if sat else rec["sat"],
                "station": obs["ground_station"], "station_name": CONTACT.sub("(contact withheld)", obs.get("station_name") or rec["station"]),
                "freq": rec["freq"], "mode": rec["mode"], **e, "live": False,
                "source": f"https://network.satnogs.org/observations/{rec['id']}/", "offset_s": round(start, 1)})
        print(f"{rec['id']} {rec['mode']:4} {rec['sat'][:18]:18} {len(bare)} events, {sum(bool(e['text']) for e in bare)} with text", file=sys.stderr)
    events = without_removed(events, removed())
    events.sort(key=lambda e: (e["time"], e["id"]), reverse=True)
    return {"generated": iso(datetime.now(timezone.utc)), "source": "Recordings: SatNOGS Network, Libre Space Foundation and the station owners",
            "licence": "CC BY-SA 4.0", "changes": "Transcribed and decoded by machine; coordinates and contact details taken out", "events": events}, report


def write_json(path: Path, data: dict):
    """Through a temporary file, because the page may poll at any moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False) + "\n")
    tmp.replace(path)


# ------------------------------------------------------------------ list for reading

OWN_BEACONS = {"RS43S", "YB0X"}    # packet callsigns that belong to a satellite (SATURN, LAPAN-A2), not to a person


def said_by_people(e: dict) -> bool:
    """Everything counts as said by people unless it is known to be a satellite's own beacon."""
    if e["kind"] == "packet":
        return not set(e["callsigns"]) <= OWN_BEACONS or bool(re.search(r": (message|ack|rej)\b|[}]", e["text"]))
    if e["kind"] == "morse":
        return e["mode"].upper() != "CW"          # Morse heard on a voice or packet repeater is somebody's
    return e["kind"] == "voice"


def mask(e: dict) -> str:
    """Text fit for the public repo: satellite beacons as they are, nothing that people said."""
    return "(sent by people, not printed here)" if e["text"] and said_by_people(e) else e["text"]


def public(data: dict) -> dict:
    """The feed for the repo and the public page: real events without what people said, and without bare carriers."""
    events = []
    for e in data["events"]:
        if e["kind"] == "carrier":
            continue
        if said_by_people(e):
            e = {**e, "text": "", "lang": "", "conf": None, "callsigns": [], "withheld": bool(e["text"])}
        events.append(e)
    return {"generated": data["generated"], "note": "Real recordings from SatNOGS Network, CC BY-SA 4.0. What people said is left out.", "events": events}


def markdown(events: list[dict], masked: bool) -> str:
    rows = ["| Event | Time UTC, length | Satellite, station | Kind | Conf | SNR | Text |", "|---|---|---|---|---|---|---|"]
    for e in events:
        text = (mask(e) if masked else e["text"]).replace("|", "\\|").replace("\n", " ")
        cell = f"`{text}`" if text else (f"({e['frames']} binary frames)" if e.get("frames") else "")
        rows.append(f"| {e['id']} | {e['time'][11:19]}, {e['duration_s']} s | {e['sat_name']}, {e['station_name']} | {e['kind']}"
                    f" | {'' if not e['text'] or e['conf'] is None else format(e['conf'], '.2f')} | {'' if e['snr_db'] is None else e['snr_db']} | {'**HELP** ' if e['help'] else ''}{cell} |")
    return "\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m comms.pipeline", description=__doc__.split("\n")[0])
    ap.add_argument("--index", type=Path, default=INDEX)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--report", type=Path, default=WORK / "report.json")
    ap.add_argument("--only", type=int, nargs="+", help="observation ids")
    ap.add_argument("--fetch-frames", type=int, default=0, metavar="N", help=f"download up to N missing frame files (max {MAX_FETCH})")
    ap.add_argument("--no-cache", action="store_true", help="run the interpreters even if their output is cached")
    ap.add_argument("--list", type=Path, metavar="JSON", help="print the events of a finished file and stop")
    ap.add_argument("--public", type=Path, metavar="FILE", help="write a copy of the finished feed without what people said, and stop")
    ap.add_argument("--mask", action="store_true", help="with --list: hide callsigns and messages of people")
    a = ap.parse_args(argv)
    if a.public:
        write_json(a.public, public(json.loads(OUT.read_text())))
        print(a.public)
        return 0
    if a.list:
        print(markdown(json.loads(a.list.read_text())["events"], a.mask))
        return 0
    if a.only and a.out == OUT:
        ap.error("--only gives a part of the feed: say where to write it with --out")
    for f in (a.index, SNAPSHOT):
        if not f.exists():
            ap.error(f"{f} is missing" + (" (run ingest/snapshot.py)" if f == SNAPSHOT else ""))
    index = [r for r in json.loads(a.index.read_text()) if not a.only or r["id"] in a.only]
    if not index:
        ap.error("no recording with that id in the index" if a.only else "the index is empty")
    data, report = build(index, load_observations(a.index.parent), json.loads(SNAPSHOT.read_text()), a.fetch_frames, not a.no_cache)
    if report.get("incomplete") and a.out.exists():
        # an interpreter failed: keep the good feed and put this one beside it
        a.out = a.out.with_name(a.out.stem + ".incomplete.json")
    write_json(a.out, data)
    write_json(a.report, report)
    for p in report["problems"]:
        print("PROBLEM", p, file=sys.stderr)
    kinds = [e["kind"] for e in data["events"]]
    print(json.dumps({"out": str(a.out), "events": len(kinds), **{k: kinds.count(k) for k in ("voice", "morse", "packet", "data", "carrier")},
                      "with_text": sum(bool(e["text"]) for e in data["events"]), "help": sum(e["help"] for e in data["events"]),
                      "problems": len(report["problems"])}))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
