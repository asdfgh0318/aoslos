#!/usr/bin/env python3
"""Build web/data/snapshot.json from the public SatNOGS APIs.

Four requests (satellites, transmitters, TLE, stations) plus two pages of recent observations. The web page
reads only the snapshot, so visitors never query SatNOGS. Do not run this more
than once an hour: the stations endpoint is cached upstream for an hour anyway.

Data: SatNOGS DB and SatNOGS Network, CC BY-SA 4.0, Libre Space Foundation.
"""
import json
import pathlib
import sys
import time
import urllib.request

UA = "aoslos-ingest/0.1 (open-source globe; https://github.com/asdfgh0318/aoslos)"
SOURCES = {
    "satellites": "https://db.satnogs.org/api/satellites/?format=json",
    "transmitters": "https://db.satnogs.org/api/transmitters/?format=json",
    "tle": "https://db.satnogs.org/api/tle/?format=json",
    "stations": "https://network.satnogs.org/api/stations/?format=json",
}
OBSERVATIONS = "https://network.satnogs.org/api/observations/?format=json&status=good"
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "data" / "snapshot.json"
CACHE = ROOT / "ingest" / "cache"


def fetch(name, url, max_age_s=3600):
    """Return parsed JSON, reusing a local copy younger than max_age_s."""
    CACHE.mkdir(exist_ok=True)
    path = CACHE / f"{name}.json"
    if path.exists() and time.time() - path.stat().st_mtime < max_age_s:
        return json.loads(path.read_text())
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        raw = r.read()
    data = json.loads(raw)
    path.write_bytes(raw)
    time.sleep(2)
    return data


def recent_observations(pages=2):
    """Latest observations rated good. Anonymous use is limited to 60 requests an hour and the
    limit is often hit sooner, so on any error the previous copy (possibly empty) is kept."""
    path = CACHE / "observations.json"
    try:
        obs, url = [], OBSERVATIONS
        for _ in range(pages):
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                obs += json.loads(r.read())
                link = r.headers.get("Link", "")
            nxt = [part.split(";")[0].strip(" <>") for part in link.split(",") if 'rel="next"' in part]
            if not nxt:
                break
            url = nxt[0]
            time.sleep(3)
        path.write_text(json.dumps(obs))
    except Exception as err:  # throttled (HTTP 429) or offline
        print(f"observations not refreshed: {err}", file=sys.stderr)
        obs = json.loads(path.read_text()) if path.exists() else []
    return [{
        "id": o["id"], "end": o["end"], "station": o["ground_station"], "sat": o["sat_id"],
        "norad": o["norad_cat_id"], "mode": o["transmitter_mode"], "freq": o["observation_frequency"],
        "frames": len(o["demoddata"] or []),
    } for o in obs]


def main():
    raw = {name: fetch(name, url) for name, url in SOURCES.items()}
    recent = recent_observations()

    tle = {t["sat_id"]: [t["tle1"], t["tle2"]] for t in raw["tle"]}
    tx_by_sat = {}
    for t in raw["transmitters"]:
        tx_by_sat.setdefault(t["sat_id"], []).append({
            "d": t["description"],
            "type": t["type"],
            "mode": t["mode"],
            "dl": t["downlink_low"],
            "ul": t["uplink_low"],
            "baud": t["baud"],
            "svc": t["service"],
            "active": t["status"] == "active",
        })

    sats = []
    for s in raw["satellites"]:
        if s["status"] != "in orbit":
            continue
        sats.append({
            "id": s["sat_id"],
            "norad": s["norad_cat_id"],
            "name": s["name"],
            "aka": s["names"],
            "op": s["operator"] if s["operator"] != "None" else "",
            "cc": s["countries"],
            "launched": (s["launched"] or "")[:10],
            "web": s["website"],
            "decoder": bool(s["telemetries"]),
            "tle": tle.get(s["sat_id"]),
            "tx": sorted(tx_by_sat.get(s["sat_id"], []), key=lambda t: not t["active"]),
        })

    # the owners' free-text descriptions are left out: some hold phone numbers and addresses
    stations = []
    for g in raw["stations"]:
        if g["lat"] is None or g["lng"] is None:
            continue
        stations.append({
            "id": g["id"],
            "name": f"station {g['id']}" if "@" in g["name"] else g["name"],     # one is named after an e-mail address
            "lat": round(g["lat"], 2),            # often somebody's home: about 1 km is enough here
            "lng": round(g["lng"], 2),
            "alt": g["altitude"] or 0,
            "status": g["status"],
            "horizon": g["min_horizon"] or 0,
            "qth": g["qthlocator"],
            "ant": [{"f0": a["frequency"], "f1": a["frequency_max"], "band": a["band"],
                     "type": a["antenna_type_name"]} for a in g["antenna"]],
            "obs": g["observations"],
            "seen": (g["last_seen"] or "")[:10],
        })

    snap = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "attribution": "SatNOGS DB and SatNOGS Network, CC BY-SA 4.0, Libre Space Foundation",
        "satellites": sats,
        "stations": stations,
        "recent": recent,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(snap, separators=(",", ":"), ensure_ascii=False))
    drawn = sum(1 for s in sats if s["tle"])
    online = sum(1 for g in stations if g["status"] == "Online")
    print(f"{OUT}: {OUT.stat().st_size/1e6:.1f} MB, {len(sats)} satellites in orbit "
          f"({drawn} with orbit data), {len(stations)} stations ({online} online), "
          f"{len(recent)} recent observations")


if __name__ == "__main__":
    sys.exit(main())
