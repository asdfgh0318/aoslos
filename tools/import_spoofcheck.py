#!/usr/bin/env python3
"""Turn a gnss-spoof-check export (GeoJSON per satellite scene) into web/data/shadow.json.

    python3 tools/import_spoofcheck.py EXPORT_DIR

The export is made by pipeline/export_spoofcheck.py in the owner's gnss-spoof-check project, which only lets through
scenes whose broadcast data may be republished. Ship and aircraft identities (MMSI, ICAO address, name) are dropped here:
the page shows where a broadcast and a satellite detection agree or not, never who it was.

Three corrections to the ship results. The source masks land with Natural Earth, which lacks whole islands (Fehmarn), so
echoes are checked here against the OpenStreetMap coastline: unmatched echoes on land or within SHORE_M of it, and matched
ones more than INLAND_M inland, are left out and counted. A big ship often gives several radar echoes: an echo within SPLIT_M of a matched
ship, or of another unmatched echo, is counted as the same object. And the length measurement works in a window of
61 pixels of 10 m, so a length of 600 m or more only means that the window was full: it is left out."""
import glob, json, math, os, statistics, sys, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEEP = {"offset_m": "offset_m", "caveat": "caveat", "sar_length_m": "seen_length_m", "ais_length_m": "sent_length_m"}


SPLIT_M, MAX_LENGTH_M = 250, 600
SHORE_M, INLAND_M = 200, 100


def coastline(scene_id, footprint):
    """OpenStreetMap coastline ways [[(lat, lng), ...], ...] around a scene; one request, then cached in data/shadow/."""
    path = os.path.join(ROOT, "data", "shadow", f"coast_{scene_id}.json")
    if not os.path.exists(path):
        x, y = [p[0] for p in footprint], [p[1] for p in footprint]
        q = f"[out:json][timeout:60];way[natural=coastline]({min(y) - .05},{min(x) - .1},{max(y) + .05},{max(x) + .1});out geom;"
        req = urllib.request.Request("https://overpass-api.de/api/interpreter", data=urllib.parse.urlencode({"data": q}).encode(),
                                     headers={"User-Agent": "aoslos/0.1 (open-source globe)"})
        with urllib.request.urlopen(req, timeout=90) as r:
            doc = json.load(r)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(doc, f)
    with open(path) as f:
        return [[(g["lat"], g["lon"]) for g in w["geometry"]] for w in json.load(f)["elements"]]


def metres_inland(t, ways):
    """Distance to the nearest coastline: positive on land, negative at sea, -inf without a coastline nearby."""
    k, best, side = math.cos(math.radians(t["lat"])), math.inf, -1
    for w in ways:
        for (a, b), (c, d) in zip(w, w[1:]):
            x0, y0, x1, y1 = (b - t["lng"]) * k, a - t["lat"], (d - t["lng"]) * k, c - t["lat"]
            dx, dy = x1 - x0, y1 - y0
            n = dx * dx + dy * dy
            u = max(0, min(1, -(x0 * dx + y0 * dy) / n)) if n else 0
            dist = math.hypot(x0 + u * dx, y0 + u * dy) * 111320
            if dist < best:
                best, side = dist, 1 if dy * x0 - dx * y0 > 0 else -1     # OpenStreetMap draws coastlines with land on the left
    return side * best


def drop_land_echoes(targets, ways):
    """Returns (targets, number left out)."""
    limit = {"radar_only": -SHORE_M, "consistent": INLAND_M}
    keep = [t for t in targets if "lat" not in t or t["class"] not in limit or metres_inland(t, ways) <= limit[t["class"]]]
    return keep, len(targets) - len(keep)


def dist_m(a, b):
    return 111320 * math.hypot(a["lat"] - b["lat"], (a["lng"] - b["lng"]) * math.cos(math.radians(a["lat"])))


def merge_split_echoes(targets):
    """Drop radar-only echoes that belong to a matched ship or to an echo already kept. Returns (targets, dropped)."""
    matched = [t for t in targets if t["class"] == "consistent"]
    echoes = [t for t in targets if t["class"] == "radar_only"]
    near = lambda a, group: any(dist_m(a, b) <= SPLIT_M for b in group)
    drop, seen = set(), set()
    for t in echoes:
        if near(t, matched):
            drop.add(id(t))
    for t in echoes:
        if id(t) in drop or id(t) in seen:
            continue
        chain = [t]  # everything linked to t in steps of at most SPLIT_M is one object
        for a in chain:
            for b in echoes:
                if b is not t and id(b) not in seen and id(b) not in drop and dist_m(a, b) <= SPLIT_M:
                    seen.add(id(b)); drop.add(id(b)); chain.append(b)
    return [t for t in targets if id(t) not in drop], len(drop)


def scene(path, zones):
    d = json.load(open(path))
    m = d["metadata"]
    targets = []
    for f in d["features"]:
        p, g = f["properties"], f["geometry"]
        t = {"id": f"{len(targets) + 1}", "platform": p["platform"], "class": p["class"]}
        if g:
            t["lng"], t["lat"] = (round(v, 5) for v in g["coordinates"][:2])
        if p.get("broadcast_lat") is not None:
            t["sent_lat"], t["sent_lng"] = round(p["broadcast_lat"], 5), round(p["broadcast_lon"], 5)
        if p.get("likely_artefact"):
            t["class"] = "artefact"      # the source itself says this flag is probably a timing error
        t.update({new: p[old] for old, new in KEEP.items() if p.get(old) is not None})
        if t.get("seen_length_m", 0) >= MAX_LENGTH_M:
            del t["seen_length_m"]
        targets.append(t)
    land, footprint = 0, zones.get(m["scene_id"])
    if footprint and any(t["platform"] == "vessel" for t in targets):
        targets, land = drop_land_echoes(targets, coastline(m["scene_id"], footprint))
    targets, split = merge_split_echoes(targets)
    offsets = [t["offset_m"] for t in targets if t["class"] == "consistent" and "offset_m" in t]
    inj = m.get("injection") or {}
    return {"id": m["scene_id"], "time": m["time"], "sensor": m["sensor"], "broadcast_source": m["broadcast_source"],
            "attribution": m["attribution"], "verdict": m["region_verdict"], "median_offset_m": round(statistics.median(offsets), 1) if len(offsets) > 2 else None,
            "smallest_shift_found_m": inj.get("min_offset_warning_m"), "footprint": footprint, "split_echoes": split, "land_echoes": land, "targets": targets}


def main(src):
    zones = {}
    for path in glob.glob(os.path.join(src, "zones*.geojson")):
        for f in json.load(open(path))["features"]:
            for sid in f["properties"]["evidence"]:
                zones[sid] = f["geometry"]["coordinates"][0]
    paths = [p for p in sorted(glob.glob(os.path.join(src, "*.geojson"))) if not os.path.basename(p).startswith("zones")]
    scenes = sorted((scene(p, zones) for p in paths), key=lambda s: s["time"])
    if not scenes:
        sys.exit("no scene files in " + src)
    out = os.path.join(ROOT, "web", "data", "shadow.json")
    with open(out, "w") as fh:
        json.dump({"scenes": scenes}, fh, separators=(",", ":"), ensure_ascii=False)
    print(out, os.path.getsize(out), "bytes")
    for s in scenes:
        c = [t["class"] for t in s["targets"]]
        print(s["time"], {k: c.count(k) for k in sorted(set(c))}, "split echoes merged:", s["split_echoes"], "left out on land:", s["land_echoes"], "median", s["median_offset_m"])


if __name__ == "__main__":
    main(sys.argv[1])
