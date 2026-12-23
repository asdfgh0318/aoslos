#!/usr/bin/env python3
"""Navigation and tracking layers from open community feeds -> web/data/nav.json.

Layers
  sondes    radiosondes, SondeHub          (CC BY-SA 2.0)
  aircraft  ADS-B around a point, adsb.lol (ODbL 1.0)
  ships     AIS, Fintraffic Digitraffic    (CC BY 4.0; Finnish AIS network, Baltic Sea)

No accounts, no keys. One run makes at most one request per source (two for ships).
SondeHub asks not to poll its API, so its snapshot is refetched at most once an hour;
live radiosonde positions and tracks come from its MQTT-over-websocket feed (--listen).

    python ingest/nav.py                  # one snapshot
    python ingest/nav.py --listen 90      # plus 90 s of live radiosonde data (needs `websockets`)
"""
import argparse
import asyncio
import gzip
import json
import math
import re
import secrets
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web/data/nav.json"
SAMPLE = ROOT / "web/data/nav.sample.json"
UA = "aoslos/0.1 (open-source globe)"

LAYERS = {
    "sondes": {
        "source": "SondeHub", "url": "https://sondehub.org/",
        "license": "CC BY-SA 2.0", "license_url": "https://creativecommons.org/licenses/by-sa/2.0/",
        "attribution": "Radiosonde data: SondeHub and its volunteer receiver stations",
        "max_age": 3600, "min_fetch": 3600, "trail_age": 6 * 3600,
    },
    "aircraft": {
        "source": "adsb.lol", "url": "https://www.adsb.lol/",
        "license": "ODbL 1.0", "license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "attribution": "Aircraft data: adsb.lol and its feeders",
        "max_age": 120, "min_fetch": 30, "trail_age": 30 * 60,
    },
    "ships": {
        "source": "Fintraffic Digitraffic", "url": "https://www.digitraffic.fi/en/marine-traffic/",
        "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution": "Source: Fintraffic / digitraffic.fi, license CC 4.0 BY. Modified: filtered and reduced",
        "max_age": 900, "min_fetch": 60, "trail_age": 6 * 3600,
    },
}
TRAIL_MAX = 120   # points kept per object
TRAIL_STEP = 10   # seconds between kept points


def num(v):
    """A finite float, or None. Booleans and strings are not numbers here."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def rnd(v, n=1):
    v = num(v)
    return None if v is None else round(v, n)


def position(lat, lng):
    lat, lng = num(lat), num(lng)
    if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        return None
    return round(lat, 5), round(lng, 5)


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def item(**kw):
    return {k: v for k, v in kw.items() if v is not None and v != ""}


def each(parse_one, records):
    """parse_one over the records; a malformed one is skipped, not the whole fetch."""
    out = []
    for r in records if isinstance(records, list) else []:
        try:
            i = parse_one(r)
        except (AttributeError, TypeError, ValueError, KeyError, IndexError):
            continue
        if i:
            out.append(i)
    return out


NOT_AIRCRAFT = {"TWR", "GND", "SERV"}   # ground transmitters and airport vehicles


def parse_sondes(records, now, max_age=3600):
    """SondeHub telemetry dicts -> items. Uploader callsign and position are not kept."""
    out = {}
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("serial"), str):
            continue
        pos, serial = position(r.get("lat"), r.get("lon")), r.get("serial")
        t = epoch(r.get("time_received") or r.get("datetime"))
        if not pos or not serial or t is None or not (-60 <= now - t <= max_age):
            continue
        if serial in out and out[serial]["t"] >= int(t):
            continue
        f, alt = num(r.get("frequency")), num(r.get("alt"))
        out[str(serial)] = item(
            id=str(serial), lat=pos[0], lng=pos[1], alt=round(alt) if alt is not None else 0, t=int(t),
            type=str(r.get("subtype") or r.get("type") or ""), maker=str(r.get("manufacturer") or ""),
            freq_mhz=round(f, 3) if f else None,
            speed=rnd(r.get("vel_h")), climb=rnd(r.get("vel_v")), heading=rnd(r.get("heading")))
    return list(out.values())


AIRLINE_CALL = re.compile(r"^[A-Z]{3}\d[0-9A-Z]{0,3}$")


def parse_aircraft(doc, now, max_age=120):
    """adsb.lol v2 response -> items.

    Not kept: registration, squawk and emergency fields (the app is not an emergency service),
    callsigns that are not of the airline form (those are often the registration), and aircraft
    flagged PIA or LADD (owners who asked not to be tracked).
    """
    t0 = (num(doc.get("now")) or now * 1000) / 1000

    def one(a):
        pos, hexid = position(a.get("lat"), a.get("lon")), str(a.get("hex") or "")
        seen = num(a.get("seen_pos")) or 0
        flags = a.get("dbFlags") if isinstance(a.get("dbFlags"), int) else 0
        if not pos or not re.fullmatch(r"[0-9a-f]{6}", hexid) or flags & 12 or seen > 60 \
                or str(a.get("t") or "").upper() in NOT_AIRCRAFT or str(a.get("category") or "").startswith("C"):
            return None                       # category C: surface vehicles and obstacles
        t = t0 - seen
        if not (-60 <= now - t <= max_age):
            return None
        ground = a.get("alt_baro") == "ground"
        ft = num(a.get("alt_geom")) if num(a.get("alt_geom")) is not None else num(a.get("alt_baro"))
        gs, call = num(a.get("gs")), str(a.get("flight") or "").strip()
        return item(
            id=hexid, lat=pos[0], lng=pos[1], alt=0 if ground or ft is None else round(ft * 0.3048), t=int(t),
            type=str(a.get("t") or ""), call=call if AIRLINE_CALL.match(call) else None,
            speed=round(gs * 0.514444, 1) if gs is not None else None, heading=num(a.get("track")),
            via="MLAT" if a.get("type") == "mlat" else None)
    return each(one, doc.get("ac"))


SHIP_KINDS = {2: "wing-in-ground", 3: "special craft", 4: "high-speed craft", 5: "service vessel",
              6: "passenger", 7: "cargo", 8: "tanker", 9: "other"}
SPECIAL = {30: "fishing", 31: "towing", 32: "towing", 33: "dredger", 34: "diving", 35: "military",
           50: "pilot", 51: "search and rescue", 52: "tug", 53: "port tender", 54: "anti-pollution", 55: "law enforcement"}


def parse_ships(locations, vessels, now, max_age=900):
    """Digitraffic AIS -> items.

    Kept: ship-station MMSIs only (first digit 2-7), so distress transmitters (970/972/974) never
    appear; navigational status 14 (AIS-SART) is dropped; sailing and pleasure craft (36, 37) and
    ships that do not say what they are are dropped, because a private boat points at a person.
    """
    meta = {v.get("mmsi"): v for v in vessels or [] if isinstance(v, dict)}

    def one(f):
        p, mmsi = f.get("properties") or {}, f.get("mmsi")
        xy = (f.get("geometry") or {}).get("coordinates") or [None, None]
        pos, t = position(xy[1], xy[0]), num(p.get("timestampExternal"))
        m = meta.get(mmsi) or {}
        stype = m.get("shipType") if isinstance(m.get("shipType"), int) else 0
        if (not pos or t is None or not isinstance(mmsi, int) or not 200_000_000 <= mmsi < 800_000_000
                or p.get("navStat") == 14 or stype in (0, 36, 37) or not -60 <= now - t / 1000 <= max_age):
            return None
        sog, cog = num(p.get("sog")), num(p.get("cog"))
        return item(
            id=str(mmsi), lat=pos[0], lng=pos[1], alt=0, t=int(t / 1000),
            name=str(m.get("name") or "").strip(), type=SPECIAL.get(stype) or SHIP_KINDS.get(stype // 10),
            dest=str(m.get("destination") or "").strip(),
            speed=round(sog * 0.514444, 1) if sog is not None and sog < 102.3 else None,
            heading=cog if cog is not None and cog < 360 else None)
    return each(one, (locations or {}).get("features"))


def merge_trails(old, new, now, trail_age):
    """Give each new item a trail [[lng, lat, alt, t], ...] continuing the previous one."""
    prev = {i["id"]: i for i in old or []}
    for it in new:
        o = prev.get(it["id"])
        trail = [p for p in (o or {}).get("trail", []) if now - p[3] <= trail_age]
        here = [it["lng"], it["lat"], it["alt"], it["t"]]
        if not trail or (here[3] - trail[-1][3] >= TRAIL_STEP and here[:3] != trail[-1][:3]):
            trail.append(here)
        it["trail"] = trail[-TRAIL_MAX:]
    return new


def get_text(url, headers=None, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return body.decode()


def get(url, headers=None):
    return json.loads(get_text(url, headers))


def fetch_sondes(args, now):
    d = get("https://api.v2.sondehub.org/sondes?last=3600")
    return parse_sondes(d.values(), now), {}


def fetch_aircraft(args, now):
    d = get(f"https://api.adsb.lol/v2/point/{args.lat}/{args.lon}/{args.radius}")
    return parse_aircraft(d, now), {"area": {"lat": args.lat, "lng": args.lon, "radius_km": round(args.radius * 1.852)}}


def fetch_ships(args, now):
    h = {"Digitraffic-User": "aoslos/0.1"}
    loc = get(f"https://meri.digitraffic.fi/api/ais/v1/locations?from={int((now - 900) * 1000)}", h)
    ves = get("https://meri.digitraffic.fi/api/ais/v1/vessels", h)
    return parse_ships(loc, ves, now), {}


FETCH = {"sondes": fetch_sondes, "aircraft": fetch_aircraft, "ships": fetch_ships}


def update_layer(name, old, args, now):
    """New layer dict; on error or inside the minimum fetch interval the old data stays."""
    cfg = LAYERS[name]
    base = {k: cfg[k] for k in ("source", "url", "license", "license_url", "attribution")}
    old = old or {}
    # aircraft for another area is a different request, so the interval guard does not apply
    moved = name == "aircraft" and old.get("area") and (old["area"]["lat"], old["area"]["lng"]) != (args.lat, args.lon)
    if old.get("fetched") and now - old["fetched"] < cfg["min_fetch"] and not moved:
        print(f"{name}: fetched {int(now - old['fetched'])} s ago, keeping (minimum {cfg['min_fetch']} s)")
        return {**old, **base}
    try:
        items, extra = FETCH[name](args, now)
    except Exception as e:  # one dead source must not take the others with it
        print(f"{name}: FAILED {type(e).__name__}: {e}", file=sys.stderr)
        return {**base, "items": [], **old, "error": f"{type(e).__name__} at {iso(now)}"}
    print(f"{name}: {len(items)} objects")
    return {**base, **extra, "fetched": int(now), "items": merge_trails(old.get("items"), items, now, cfg["trail_age"])}


# --- SondeHub live feed: MQTT 3.1.1 over websocket, QoS 0 subscribe only ---------------------
# Written by hand (not paho) so the websocket can offer per-message compression, which SondeHub
# asks clients to use.

def mqtt_packet(first, body):
    n, length = len(body), bytearray()
    while True:
        n, b = divmod(n, 128)
        length.append(b | (128 if n else 0))
        if not n:
            return bytes([first]) + bytes(length) + body


def mqtt_str(s):
    b = s.encode()
    return len(b).to_bytes(2, "big") + b


def mqtt_split(buf):
    """Take complete packets off the front of buf -> ([(first_byte, body)], rest)."""
    out = []
    while len(buf) >= 2:
        n, shift, i = 0, 0, 1
        while i < len(buf) and i <= 4:
            n |= (buf[i] & 127) << shift
            shift += 7
            i += 1
            if not buf[i - 1] & 128:
                break
        else:
            break
        if len(buf) < i + n:
            break
        out.append((buf[0], buf[i:i + n]))
        buf = buf[i + n:]
    return out, buf


def mqtt_publish_payload(first, body):
    n = int.from_bytes(body[:2], "big")
    return body[2 + n + (2 if first & 6 else 0):]


def fold_sondes(state, payload):
    """Add one `batch` payload to {serial: item}; returns the number of records in it."""
    try:
        recs = json.loads(payload)
    except ValueError:
        return 0
    recs = recs if isinstance(recs, list) else [recs]
    fresh = [i for i in parse_sondes(recs, time.time()) if i["t"] > state.get(i["id"], {}).get("t", 0)]
    old = [state[i["id"]] for i in fresh if i["id"] in state]
    for it in merge_trails(old, fresh, time.time(), LAYERS["sondes"]["trail_age"]):
        state[it["id"]] = it
    return len(recs)


async def listen_sondes(seconds, layer):
    """Subscribe to the `batch` topic and fold positions into the sonde layer."""
    import websockets

    url = (await asyncio.to_thread(get_text, "https://api.v2.sondehub.org/sondes/websocket")).strip().strip('"')
    if not url.startswith("wss://"):
        raise ValueError("unexpected websocket URL reply")
    state = {i["id"]: i for i in layer["items"]}
    count, size, drops, end = 0, 0, 0, time.time() + seconds
    while time.time() < end and drops < 3:
        buf, pinged = b"", time.time()
        try:
            async with websockets.connect(url, subprotocols=["mqtt"], user_agent_header=UA, max_size=2 ** 24) as ws:
                client = "aoslos-" + secrets.token_hex(6)
                await ws.send(mqtt_packet(0x10, mqtt_str("MQTT") + bytes([4, 2, 0, 60]) + mqtt_str(client)))
                await ws.send(mqtt_packet(0x82, b"\x00\x01" + mqtt_str("batch") + b"\x00"))
                while (left := end - time.time()) > 0:
                    if time.time() - pinged > 30:  # MQTT keepalive is 60 s
                        await ws.send(b"\xc0\x00")
                        pinged = time.time()
                    try:
                        chunk = await asyncio.wait_for(ws.recv(), min(left, 5))
                    except asyncio.TimeoutError:
                        continue
                    size += len(chunk)
                    packets, buf = mqtt_split(buf + chunk)
                    for first, body in packets:
                        if first >> 4 == 3:
                            count += fold_sondes(state, mqtt_publish_payload(first, body))
        except (websockets.ConnectionClosed, OSError) as e:
            drops += 1
            print(f"sondes live: connection dropped at {int(seconds - (end - time.time()))} s ({e}), "
                  f"keeping {count} messages", file=sys.stderr)
            await asyncio.sleep(2)
    now = time.time()
    layer["items"] = [i for i in state.values() if now - i["t"] <= LAYERS["sondes"]["max_age"]]
    layer["live_until"] = int(now)
    print(f"sondes: {count} live messages ({size / 1e6:.0f} MB) in {seconds} s, {len(layer['items'])} objects")


AIRLINES = {"LOT", "RYR", "WZZ", "WMT", "DLH", "KLM", "AFR", "BAW", "EZY", "SAS", "FIN", "AUA", "SWR", "THY", "UAE", "QTR", "ENT", "BTI", "CSA", "NOZ"}


def make_sample(doc, n=8):
    """A few objects per layer, small enough to publish, for running the page without fetching."""
    layers = {}
    for name, layer in doc["layers"].items():
        items = layer.get("items", [])
        if name == "ships":  # commercial traffic only in the file that goes into git
            items = [i for i in items if i.get("type") in ("cargo", "tanker", "passenger")]
        if name == "aircraft":  # airlines picked by hand: the callsign form alone also fits military flights
            items = [i for i in items if i.get("call", "")[:3] in AIRLINES]
        best = sorted(items, key=lambda i: (-len(i.get("trail", [])), i["id"]))[:n]
        layers[name] = {**{k: v for k, v in layer.items() if k != "error"},
                        "items": [{**i, "trail": i.get("trail", [])[-20:]} for i in best]}
    return {"generated": doc["generated"], "sample": True, "layers": layers}


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    tmp.replace(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layers", default="sondes,aircraft,ships")
    ap.add_argument("--lat", type=float, default=52.0, help="centre of the aircraft query")
    ap.add_argument("--lon", type=float, default=19.0)
    ap.add_argument("--radius", type=int, default=250, help="nautical miles, 1-250")
    ap.add_argument("--listen", type=int, default=0, help="seconds of live radiosonde feed (max 600)")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--sample", action="store_true", help="also rewrite web/data/nav.sample.json")
    args = ap.parse_args(argv)
    names = [n for n in args.layers.split(",") if n]
    if set(names) - set(LAYERS):
        ap.error(f"unknown layer; choose from {', '.join(LAYERS)}")
    if not (1 <= args.radius <= 250 and -90 <= args.lat <= 90 and -180 <= args.lon <= 180):
        ap.error("bad area")
    try:
        doc = json.loads(args.out.read_text())
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict) or not isinstance(doc.get("layers"), dict):
        doc = {"layers": {}}
    now = time.time()
    for name in names:
        doc["layers"][name] = update_layer(name, doc["layers"].get(name), args, now)
    if args.listen > 0 and "sondes" in names:
        try:
            asyncio.run(listen_sondes(min(args.listen, 600), doc["layers"]["sondes"]))
        except Exception as e:
            print(f"sondes live: FAILED {type(e).__name__}: {e}", file=sys.stderr)
    if not any(l.get("fetched") for l in doc["layers"].values()):
        print("nothing was ever fetched: no file written", file=sys.stderr)
        return 1
    doc["generated"] = iso(time.time())
    write(args.out, doc)
    if args.sample:
        write(SAMPLE, make_sample(doc))
    return 0 if any(doc["layers"][n].get("items") for n in names) else 1


if __name__ == "__main__":
    sys.exit(main())
