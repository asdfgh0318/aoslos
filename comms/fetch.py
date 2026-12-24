"""New SatNOGS recordings -> data/recordings/, ready for comms.pipeline.

    python3 -m comms.fetch                 # one round: ask for new observations, download, clean up
    python3 -m comms.pipeline --index data/recordings/index.json --fetch-frames 40

Meant to run once an hour. Needs only the standard library. Uses the API token in ~/.config/aoslos/satnogs_token
(240 requests an hour); works without one, but SatNOGS then cuts off after 60 or fewer.

What is asked for: the newest good observations of Morse (CW), packet (AFSK) and FM transmitters, and of every satellite with an
active amateur voice repeater. What is downloaded: each recording once, at most --max per round, voice first and at most two
recordings of the same pass. Recordings older than --keep-days, and the oldest above --max-gb, are deleted, and with them their events: people's
conversations are not archived.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from comms.pipeline import AMATEUR, FRAME_HOSTS, KEEP_DAYS, ROOT, SNAPSHOT, USER_AGENT, VOICE_MODES, VOICE_TX, is_voice_channel, iso, parse_time, removed

DIR = ROOT / "data" / "recordings"
TOKEN = Path.home() / ".config" / "aoslos" / "satnogs_token"
API = "https://network.satnogs.org/api/observations/"
MODES = ("CW", "AFSK", "FM")
MAX_BYTES = 40_000_000
MAX_VOICE_SATS = 12


class Throttled(Exception):
    pass


def token() -> str:
    return TOKEN.read_text().strip() if TOKEN.exists() else ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The token goes to network.satnogs.org and nowhere else, so a redirect is an error."""
    def redirect_request(self, *a):
        return None


def ask(params: dict) -> list[dict]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **({"Authorization": f"Token {token()}"} if token() else {})}
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode({"format": "json", "status": "good", **params}), headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise Throttled(e.headers.get("Retry-After") or "?") from None
        raise
    return d if isinstance(d, list) else d.get("results", [])


def voice_satellites(snapshot: dict) -> list[int]:
    """NORAD numbers of satellites with an active voice downlink in an amateur band."""
    return [s["norad"] for s in snapshot["satellites"] if s.get("norad") and s.get("tle") and any(
        t["active"] and (t["mode"] or "").upper() in VOICE_MODES and VOICE_TX.search(t["d"] or "")
        and any(lo <= (t["dl"] or 0) <= hi for lo, hi in AMATEUR) for t in s["tx"])]


def record(o: dict) -> dict:
    return {"file": f"data/recordings/audio/{o['transmitter_mode']}_{o['id']}.ogg", "mode": o["transmitter_mode"], "id": o["id"],
            "sat": re.sub(r"^0 ", "", o.get("tle0") or "") or f"NORAD {o['norad_cat_id']}", "norad": o["norad_cat_id"], "tx": o.get("transmitter_description") or "",
            "freq": o.get("observation_frequency") or o.get("transmitter_downlink_low"), "station": o.get("station_name") or "",
            "start": o["start"], "end": o["end"]}


def choose(observations: list[dict], have: set[int], now: datetime, keep_days: float, limit: int) -> list[dict]:
    """Which observations to download: new, with audio, recent; voice first, at most two stations per pass."""
    fresh = {}
    for o in observations:
        if (o.get("id") in have or not re.fullmatch(r"[A-Za-z0-9 .+-]{1,20}", o.get("transmitter_mode") or "") or not o.get("norad_cat_id")
                or not str(o.get("payload") or "").startswith(FRAME_HOSTS) or now - parse_time(o["end"]) > timedelta(days=keep_days)):
            continue
        fresh[o["id"]] = o
    rank = lambda o: (not is_voice_channel(record(o)), o["transmitter_mode"].upper() not in ("CW", "AFSK"), -parse_time(o["end"]).timestamp())
    out, passes = [], []
    for o in sorted(fresh.values(), key=rank):
        a, b = parse_time(o["start"]), parse_time(o["end"])
        if sum(n == o["norad_cat_id"] and a < d and c < b for n, c, d in passes) >= 2:
            continue
        passes.append((o["norad_cat_id"], a, b))
        out.append(o)
        if len(out) == limit:
            break
    return out


def download(url: str, path: Path) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES or not body.startswith(b"OggS"):
        raise ValueError("not an ogg file of a sensible size")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(body)
    tmp.replace(path)
    return len(body)


def load(name: str) -> list[dict]:
    p = DIR / name
    return json.loads(p.read_text()) if p.exists() else []


def save(name: str, data) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = DIR / (name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(DIR / name)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m comms.fetch", description=__doc__.split("\n")[0])
    ap.add_argument("--max", type=int, default=8, help="recordings per round")
    ap.add_argument("--max-gb", type=float, default=3, help="delete the oldest recordings above this size")
    ap.add_argument("--keep-days", type=float, default=KEEP_DAYS)
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    queries = [{"transmitter_mode": m} for m in MODES]
    voice = voice_satellites(json.loads(SNAPSHOT.read_text())) if SNAPSHOT.exists() else []
    # a different part of the voice satellites each hour, so every one gets its turn
    k = int(now.timestamp() // 3600) * MAX_VOICE_SATS % max(len(voice), 1)
    queries += [{"satellite__norad_cat_id": n, "start": iso(now - timedelta(days=a.keep_days))} for n in (voice[k:] + voice[:k])[:MAX_VOICE_SATS]]
    found, asked = [], 0
    for q in queries:
        try:
            found += ask(q)
            asked += 1
        except Throttled as e:
            print(f"SatNOGS asks us to wait {e} s: using what we have", file=sys.stderr)
            break
        except (OSError, ValueError) as e:
            print(f"query {q}: {e}", file=sys.stderr)
        time.sleep(1)
    index, obs, got = load("index.json"), {o["id"]: o for o in load("observations_all.json")}, 0
    gone = removed()["observations"]
    for r in [r for r in index if r["id"] in gone]:
        index.remove(r)
        (ROOT / r["file"]).unlink(missing_ok=True)
    for o in choose(found, {r["id"] for r in index} | gone, now, a.keep_days, a.max):
        r = record(o)
        try:
            got += download(o["payload"], ROOT / r["file"])
        except (OSError, ValueError) as e:
            print(f"{o['id']}: {e}", file=sys.stderr)
            continue
        index.append(r)
        obs[o["id"]] = o
        save("observations_all.json", list(obs.values()))
        save("index.json", index)
    keep = [r for r in index if now - parse_time(r["end"]) <= timedelta(days=a.keep_days)]
    size = lambda r: (ROOT / r["file"]).stat().st_size if (ROOT / r["file"]).exists() else 0
    room, kept = a.max_gb * 1e9, []
    for r in sorted(keep, key=lambda r: r["end"], reverse=True):
        room -= size(r)
        if room < 0:
            break
        kept.append(r)
    keep = kept
    for r in index:
        if r not in keep:
            (ROOT / r["file"]).unlink(missing_ok=True)
            for f in (ROOT / "data" / "pipeline" / "cache").glob(f"{Path(r['file']).stem}.*"):
                f.unlink()
    ids = {r["id"] for r in keep}
    save("observations_all.json", [o for i, o in obs.items() if i in ids])
    save("index.json", keep)
    old = time.time() - a.keep_days * 86400
    for folder in ("frames", "cache"):                     # packet texts and interpreter output have the same limit
        for f in (ROOT / "data" / "pipeline" / folder).glob("*"):
            if f.is_file() and f.stat().st_mtime < old:
                f.unlink()
    print(json.dumps({"asked": asked, "seen": len({o['id'] for o in found}), "downloaded_mb": round(got / 1e6, 1), "recordings": len(keep), "deleted": len(index) - len(keep)}))
    return 0 if asked else 1


if __name__ == "__main__":
    sys.exit(main())
