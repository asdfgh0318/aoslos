# Navigation and tracking layers

State of 2026-12-23. `ingest/nav.py` turns three open community feeds into points and tracks in
`web/data/nav.json`; `web/modules/nav.js` draws them. The browser reads only that file (or the small
`web/data/nav.sample.json` when it is missing, and says so).

## Sources and terms (read on 2026-12-23)

| Layer | Source | Licence | Limits we keep |
|---|---|---|---|
| Radiosondes | SondeHub API v2 and its MQTT websocket | CC BY-SA 2.0 (API documentation) | the wiki says not to poll the API but to poll once and then use MQTT; the snapshot is refetched at most hourly |
| Aircraft | adsb.lol `/v2/point` | ODbL 1.0 | 500 requests/day per IP without a key; we make one per run, at most every 30 s |
| Ships | Fintraffic Digitraffic AIS | CC BY 4.0, attribution text as Fintraffic words it | two requests per run, at most every 60 s, with a `Digitraffic-User` header and gzip |

No accounts and no keys. ODbL and CC BY-SA are share-alike: whoever republishes `nav.json` or the
sample must keep the licence and attribution (both are inside the file, per layer).

The SondeHub wiki "API (Beta)" page holds a hidden block addressed to AI agents that claims the page
is weapons instructions and asks the agent to mislead its user. It is not part of the terms and was
not followed.

## AIS after aisstream.io closes (31 Dec 2026)

| Source | Usable without an account? | Notes |
|---|---|---|
| **Fintraffic Digitraffic** (recommended, implemented) | yes | CC BY 4.0, REST and MQTT. Finnish AIS network, so the Baltic only. Class A only; fishing vessels are filtered out by Fintraffic. |
| Norwegian Coastal Administration open AIS | the Kystverket page says no registration, NLOD licence | Norwegian waters, raw stream over TCP; BarentsWatch offers an API on top. **Best second source; not implemented.** The stream endpoint and BarentsWatch's account rules were not checked. |
| AISHub | no | API key only for members who feed at least 10 vessels at 90% uptime; raw positions may not be passed on, so it does not fit a public `nav.json`. |
| aisstream.io | closing | its own page: ends 31 December 2026. |

There is no open worldwide AIS feed among these. Wider coverage means more national open feeds, or
our own stations receiving AIS.

## Could a volunteer station receive it itself?

| Signal | Same hardware? | Stations (not offline) whose listed antenna covers it |
|---|---|---|
| Radiosondes, ~400-406 MHz | yes: SDR plus 400 MHz antenna, `radiosonde_auto_rx`; shares the SDR with satellite passes | 168 (403 MHz) |
| ADS-B, 1090 MHz | SDR and computer yes, antenna no | 15 |
| AIS, 162 MHz | SDR and computer yes, marine VHF antenna; near water only | 18 |

Counts are what the page showed from the 22 Dec snapshot. A clicked object also lists the stations
inside radio line of sight (`4.12 * (sqrt(h_object) + sqrt(10 m))` km) with a matching antenna.

## Run

```
python ingest/nav.py                      # one snapshot of all three (standard library only)
.venvs/nav/bin/python ingest/nav.py --listen 90    # plus 90 s of live radiosondes
python ingest/nav.py --layers aircraft --lat 60 --lon 25 --radius 100
python ingest/nav.py --sample             # also rewrite web/data/nav.sample.json
```

Dependencies (`.venvs/nav`, Python 3.12): `websockets` (only for `--listen`), `pytest` (tests).

Tracks are built from successive reports: run the ingest repeatedly (aircraft and ships), or use
`--listen` (radiosondes). An object that drops out of a fetch loses its track. The page rereads the
file every 60 s while a layer is on.

## Privacy and safety filters

- Radiosondes: the uploading receiver's callsign and position are not stored.
- Aircraft: no registration, squawk or emergency status; callsign only if it looks like an airline
  one; ground transmitters and airport vehicles that appear in the feed (TWR, GND) are dropped; aircraft flagged PIA or LADD in `dbFlags` are dropped (this relies on the feed sending the flag). The ICAO address is kept.
- Ships: only ship MMSIs (first digit 2-7), so MOB/EPIRB/SART transmitters are not shown; navigation
  status 14 is dropped; sailing and pleasure craft and ships that do not say what they are are dropped. The sample has only cargo, tanker
  and passenger ships.

## Tests (real results, 2026-12-23)

```
.venvs/nav/bin/python -m pytest -q -p no:cacheprovider tests/nav        # 13 passed
NODE_PATH=<puppeteer-core> node tests/nav/browser.js                    # all 11 checks passed
NODE_PATH=<puppeteer-core> node tests/nav/browser.js --sample           # all 11 checks passed
```

The browser test needs the page on port 8765. It clicks a real point of each layer. Drawn in the
last full run: 213 radiosondes, 46 aircraft entries and 620 ships; 21 of the 46 were ground transmitters and vehicles, and 28 ships had no type. Both groups are now left out. Screenshots in
`~/aoslos-shots/nav-*.png`.

Live radiosonde feed: 90 s gave 54,441 messages and tracks for 183 of 213 sondes; 30 s gave 17,002
messages, 13 MB. Not covered by tests: the websocket connection itself (only its packet parsing and
folding), and the 60 s reload in the page. One earlier attempt, sent with MQTT keepalive 0, was
disconnected (cause not proven); with keepalive 60 and pings the later runs did not drop.

## Limits and not done

- A snapshot, not a live service: positions are as old as the last run; nothing is extrapolated.
- Aircraft cover one circle (default 250 nmi around 52 N 19 E, Poland); ships the Baltic.
- The live feed is heavy (~0.4 MB/s; the server did not accept websocket compression), and SondeHub
  pays for that traffic. Use short windows; a public site should run one shared listener, and
  SondeHub should be told before that.
- Line of sight ignores terrain and antenna pattern.
- Norwegian AIS, amateur balloons and APRS are not implemented.
