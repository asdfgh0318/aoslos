#!/usr/bin/env python3
"""Build web/data/receivers.json: public internet receivers (OpenWebRX, WebSDR, KiwiSDR).

Source: the list embedded in https://www.receiverbook.de/map (one request; run at most daily).
The directory states no terms of reuse, so the list is kept out of git and the page links back
to it. Ask the directory's operator before running a public site on this data.
"""
import html
import json
import pathlib
import re
import sys
import time
import urllib.request

UA = "aoslos-ingest/0.1 (open-source globe; https://github.com/asdfgh0318/aoslos)"
URL = "https://www.receiverbook.de/map"
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "data" / "receivers.json"
CACHE = ROOT / "ingest" / "cache" / "receiverbook_map.html"
# Words in an owner's description that suggest the receiver covers satellite bands.
VHF_UHF = re.compile(r"vhf|uhf|\b2\s?m\b|70\s?cm|14[4-6]|43[0-9]|sat|airband|137", re.I)


def main():
    CACHE.parent.mkdir(exist_ok=True)
    if not CACHE.exists() or time.time() - CACHE.stat().st_mtime > 86400:
        req = urllib.request.Request(URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=120) as r:
            CACHE.write_bytes(r.read())
    page = CACHE.read_text(errors="replace")
    start = page.index("var receivers = ") + len("var receivers = ")
    sites, _ = json.JSONDecoder().raw_decode(page[start:])

    out = []
    for s in sites:
        lng, lat = s["location"]["coordinates"]
        rx = []
        for r in s["receivers"]:
            if not r["url"].startswith(("http://", "https://")):
                continue
            label = re.sub(r"<[^>]+>", " ", html.unescape(r["label"] or "")).strip()[:160]
            rx.append({"label": label, "url": r["url"], "type": r["type"],
                       "vu": r["type"] != "KiwiSDR" and bool(VHF_UHF.search(label))})
        if rx:
            out.append({"name": html.unescape(s["label"] or "").strip()[:80], "lat": lat, "lng": lng, "rx": rx})

    OUT.write_text(json.dumps({
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "attribution": "Receiver list: receiverbook.de",
        "sites": out,
    }, separators=(",", ":"), ensure_ascii=False))
    kinds = {}
    for s in out:
        for r in s["rx"]:
            kinds[r["type"]] = kinds.get(r["type"], 0) + 1
    hint = sum(1 for s in out if any(r["vu"] for r in s["rx"]))
    print(f"{OUT}: {len(out)} sites, receivers by type {kinds}, {hint} sites whose description mentions VHF/UHF")


if __name__ == "__main__":
    sys.exit(main())
