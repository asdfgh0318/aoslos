# Telemetry interpreter (`telemetry` builder, 23 Dec 2026)

Turns raw frames of SatNOGS observations into named values, using the open-source
[satnogs-decoders](https://gitlab.com/librespacefoundation/satnogs/satnogs-decoders) 1.136.0 as a library.

| File | What |
|---|---|
| `interp/telemetry.py` | satellite -> decoder map, frame decoding, build of the page data |
| `web/modules/telemetry.js` | "Telemetry" section in the satellite panel |
| `web/data/telemetry.json` | full output (local, git-ignored) |
| `web/data/telemetry.sample.json` | small extract to publish; the page falls back to it |
| `tests/telemetry/` | 14 Python tests, 11 browser checks |

## How to run

```
uv venv .venvs/telemetry && uv pip install --python .venvs/telemetry/bin/python satnogs-decoders==1.136.0
.venvs/telemetry/bin/python -m interp.telemetry map                     # which fixture satellites have a decoder
.venvs/telemetry/bin/python -m interp.telemetry decode io86 FRAMEFILE   # one frame as JSON
.venvs/telemetry/bin/python -m interp.telemetry build --morse           # writes both JSON files
```

Dependencies: `satnogs-decoders` (brings `kaitaistruct`, `versioneer`). `--morse` also needs
`.venvs/morse` and `comms/morse.py`; without them the Morse satellites are skipped. `--download` fetches
missing frame files from SatNOGS storage; the cap of 40 is **used up** (counted in
`data/telemetry/downloads.json`), so it fetches nothing now. No SatNOGS API is called. The decoder map
comes from `ingest/cache/satellites.json` (field `telemetries`), written by `ingest/snapshot.py`.

## Result on the fixtures

75 observations, 30 satellites:

| | Satellites |
|---|---|
| Have a decoder in SatNOGS DB | **13 of 30** |
| At least one frame or beacon decoded | **7 of 30** |
| of these, with numeric telemetry | **6**: CUBESAT XI-IV, CUTE-1.7+APD II, KOSEN-1, LAPAN-A2, OrigamiSat-2, SEEDS II |
| text only | ISS (the APRS beacon text; no numbers) |
| decoder, but only relayed user messages received | SONATE-2 (not shown as telemetry) |
| decoder, frames unreadable | AISat, ARICA-2, CUBESAT XI-V, STARS |
| decoder, no frames | QMR-KWT 2 |
| no decoder | the other 17 |

- SatNOGS frames alone: 66 of the 174 listed frames were tried: 25 decoded, 2 relayed messages, 39 failed.
  That gives 4 satellites (CUTE-1.7, ISS, LAPAN-A2, OrigamiSat-2).
- The 39 failures are all text from the SatNOGS Morse decoder, mostly noise (`EE E E E`).
- Our own Morse decoder on the 8 fixture recordings gave 16 complete beacons, which adds XI-IV, KOSEN-1 and
  SEEDS II.

The fixtures were chosen by mode (CW, FM, AFSK), so 13 of 30 says nothing about the whole catalogue. There,
about 6% of satellites with an active transmitter have a decoder (`research/01`).

## Why the values can be believed, and where not

Checked:

- **CUTE-1.7**: a data frame (15:49 UTC) and a Morse beacon (18:55 UTC), received by different stations with
  different demodulators, give the same 5 V rail and battery voltages 0.05 V apart.
- **OrigamiSat-2**: the attitude quaternion has length 1, position and velocity fit a circular orbit, and its two
  clocks agree with each other. Both clocks are about 9 days behind the reception time.
- **SEEDS II, XI-IV**: tested against the format documents that the decoders cite (Nihon University PDF,
  University of Tokyo page, both from the Internet Archive).

Handling of Morse beacons:

- A beacon must have exactly the right number of characters, otherwise it is refused.
- For SEEDS, up to 2 unreadable characters are allowed. The fields they touch are left out and named on the page.
- A wrong but valid hex character is **not** detected: these beacons have no checksum. The page shows the
  confidence and the beacon text.

Known problems:

- **Bug in the co57 decoder (XI-IV):** three panel temperatures (+Y, -Y, +Z) are computed from the -X reading.
  We leave them out. Worth reporting upstream.
- XI-IV sends only the top 4 bits of panel temperatures and currents, so temperatures move in steps of about 11 °C.
- XI-IV's battery temperature reads -77 °C (raw value 0). It is shown and marked implausible. Only temperatures
  (-60 to 100 °C) and voltages (-1 to 100 V) are checked this way.
- KOSEN-1's battery current reads about -1,300 without a unit. Not checked against a document.
- Units appear only where the decoder formula, the format document or the field name settles them. LAPAN-A2's
  `analog1..5` are raw channel numbers; their meaning was not looked up.
- Time is the reception time (file name, or offset in the recording), not the satellite's own clock.

## Output format

`satellites[]` has `norad`, `name`, `decoders`, counters, `status` (`decoded`, `only_relayed`, `undecodable`,
`no_frames`, `no_decoder`), `latest` (one record), `groups` (newest value of every field, grouped by frame; this
is what the page shows), `history` (last 30 numeric records, for charts later) and `failures`. A record has
`time`, `obs`, `station`, `decoder`, `source` (`satnogs-frame` or `morse-audio`), `values`, `units`, `suspect`,
and for Morse also `text`, `conf`, `lost`. `decoders` maps NORAD id to decoder names for the whole snapshot.

Messages a satellite relayed for people on the ground are counted, never written out.

## Licences (not legal advice)

- satnogs-decoders is **AGPL-3.0**. `interp/telemetry.py` imports it, so the safe reading is that the
  combination may only be distributed under AGPL-3.0 (or a compatible licence, with the whole under AGPL terms).
  This fits the AGPL-3.0 proposal in `research/00-synthesis.md`; the repo has **no licence file yet**.
- If we run a *modified* version of AGPL code as a network service, its users must be offered the source
  (section 13). A public repo linked from the page covers that.
- If the project chose MIT or Apache, this module would have to stay a separate AGPL program that only hands over
  JSON files. The page module reads only JSON and includes no decoder code.
- Frames and observations are SatNOGS data under CC BY-SA 4.0. The section credits both.

## Tests (run 23 Dec 2026)

```
.venvs/telemetry/bin/python -m unittest discover -s tests/telemetry     -> Ran 14 tests, OK
NODE_PATH=<dir with puppeteer-core> node tests/telemetry/page.js        -> 11 checks, all ok
```

Tests that need cached real frames are skipped when `data/frames/` is empty. The page test covers values,
station, time, the "no decoder" and other notes, fallback to the sample, hostile data shown as text, and that the
browser contacts no SatNOGS host. Screenshots: `~/aoslos-shots/telemetry-*.png`.

## Not done

- Only the fixtures are processed. No regular fetching of new frames: that needs the SatNOGS token.
- No charts, although `history` is there for them.
- gr-satellites, which covers more satellites, is not used.
- KOSEN-1's second beacon (`S2 ...`, load and solar currents) is received but not decoded, because the callsign
  the decoder requires comes in an earlier transmission.
- XI-V beacons (`XIV...`) have no layout rule yet; the only recording was too noisy to test one.
