"""Builds the 2-degree land mask embedded in web/modules/gapmap.js (LAND).

Input: Natural Earth 1:110m land polygons, public domain, saved by hand as
data/gapmap/ne_110m_land.geojson (see docs/gapmap.md for the address).
Output: base64 of 90 x 180 bits, rows from the south, columns from 180 W, high bit first.
A cell is land if any of 16 sample points in it lies on land. No dependencies.
"""
import base64
import json
import pathlib

src = pathlib.Path(__file__).resolve().parents[2] / "data/gapmap/ne_110m_land.geojson"
polys = []
for f in json.loads(src.read_text())["features"]:
    g = f["geometry"]
    for p in [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]:
        xs, ys = [c[0] for c in p[0]], [c[1] for c in p[0]]
        polys.append((min(xs), max(xs), min(ys), max(ys), p))


def inside(x, y):
    for x0, x1, y0, y1, rings in polys:
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        odd = False  # even-odd rule over all rings, so holes (Caspian Sea) count as water
        for ring in rings:
            for (ax, ay, *_), (bx, by, *_) in zip(ring, ring[1:]):
                if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                    odd = not odd
        if odd:
            return True
    return False


bits = bytearray(90 * 180 // 8)
OFF = (0.25, 0.75, 1.25, 1.75)
for r in range(90):
    for c in range(180):
        if any(inside(-180 + 2 * c + i, -90 + 2 * r + j) for i in OFF for j in OFF):
            k = r * 180 + c
            bits[k >> 3] |= 128 >> (k & 7)
print(base64.b64encode(bits).decode())
