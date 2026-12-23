#!/usr/bin/env python3
"""Meshtastic node positions for the map layer (web/modules/mesh.js).

This script makes NO network request. Aoslos does not collect from the public MQTT broker or
from third-party node maps (reasons: docs/mesh.md).

  python ingest/mesh.py --from-json F.json   nodes whose owners asked to be shown -> web/data/mesh.json

F.json: [{"lat":..,"lng":..,"name":"..","role":"..","precision_bits":14,"t":unix_time,"consent":true}]
Every position is coarsened before it is written; records without "consent": true are dropped.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Meshtastic's public broker passes 10..16 bits on the default key. We stop at 14 (about +-1.5 km).
MIN_BITS, MAX_BITS = 10, 14
MAX_AGE_S = 7 * 86400
ROLES = ("client", "router", "gateway")


def coarsen(deg: float, bits: int) -> float:
    """Keep the top `bits` of the 1e-7 degree integer and return the middle of that cell."""
    i = int(math.floor(deg * 1e7)) & 0xFFFFFFFF
    i = (i & (0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF) + (1 << (31 - bits))
    if i >= 1 << 31:
        i -= 1 << 32
    return round(i / 1e7, 7)


def error_m(bits: int) -> int:
    """Largest north-south distance between the true and the written position."""
    return round((1 << (31 - bits)) * 1e-7 * 111_320)


def node(rec: dict, ident: str) -> dict | None:
    lat, lng = rec.get("lat"), rec.get("lng")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (lat, lng)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        return None
    bits = rec.get("precision_bits")
    bits = MAX_BITS if not isinstance(bits, int) else min(max(bits, MIN_BITS), MAX_BITS)
    role = rec.get("role") if rec.get("role") in ROLES else "client"
    t = rec.get("t")
    t = t if isinstance(t, (int, float)) and math.isfinite(t) else None
    return {"id": ident, "name": str(rec.get("name") or ident)[:40], "role": role,
            "lat": coarsen(lat, bits), "lng": coarsen(lng, bits), "precision_bits": bits,
            "error_m": error_m(bits), "t": int(t) if t is not None else None}


def from_records(records: list, now: float) -> list:
    out = []
    for rec in records:
        if not isinstance(rec, dict) or rec.get("consent") is not True:
            continue
        t = rec.get("t")
        if not isinstance(t, (int, float)) or not -3600 <= now - t <= MAX_AGE_S:
            continue                       # no usable time counts as too old (NaN fails the comparison too)
        n = node(rec, f"n{len(out) + 1}")  # hardware node ids are not published
        if n:
            out.append(n)
    return out


def document(nodes: list, now: float) -> dict:
    return {
        "generated": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Nodes whose owners asked to be shown. Positions are deliberately coarse.",
        "nodes": nodes,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-json", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    now = time.time()
    doc = document(from_records(json.loads(a.from_json.read_text(encoding="utf-8")), now), now)
    out = a.out or ROOT / "web/data/mesh.json"
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(doc['nodes'])} nodes -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
