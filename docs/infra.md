# Infrastructure: page tests, test runner, vendoring, licences, measurements

Written 2026-12-23 while other modules were still being built in the same checkout.

## Tests

`tests/run.sh` runs everything under `tests/`; `tests/README.md` says how. The page tests of `web/app.js`
are in `tests/page/`:

- `core.test.js` (modules blocked): load and counts line against the snapshot, wheel zoom with a
  satellite dot under the cursor, click on the ground -> "From here" with passes, `#sat=`, `#station=`,
  `#at=`, recent feed, search, web receiver layer, the three map layers, filter and toggles.
- `modules.test.js`: every file in `web/modules/` registers and causes no page error.

Results on 2026-12-23:

Full run of `tests/run.sh` (about 27 minutes, other agents using the machine, load average up to 17):
**25 passed, 1 failed, 0 skipped.**

- `tests/page/core.test.js`: 49 checks passed, 0 failed (200 s). `tests/page/modules.test.js`: 10 passed,
  0 failed. Modules covered: interpreters, comms, gapmap, telemetry, images, nav, mesh, shadow.
- Python directories: activity 38, images 24, live 29, mesh 43, morse 31, nav 9, speech 30 (pytest);
  interpreters, packets, telemetry OK (unittest).
- **Failed: `tests/comms-page/live_server.js`** (3 passed, 2 failed; not one of the files of this part). It
  expects only live server events on the page. The log shows 154 events with a file's "generated" time and
  "live connection open": a generated `web/data/comms.json` was on disk (150 events now) and the page listed
  it together with the 4 live ones. So the test depends on that file being absent. Not rerun without it.
- In the map test, the VIIRS layer got 9 of 12 tile responses ok; the check needs only one. Natural Earth
  18/18, Sentinel-2 38/38.

Screenshots looked at: `page-load`, `page-from-here`, `page-sat`, `page-map-viirs`, `page-all-layers`.

### What the zoom test does not prove

With the old bug put back (the served `app.js` rewritten to opaque point collections) the behaviour
checks of the zoom test **still passed**, with both SwiftShader and the Intel GPU, although
`pickPosition` did hit the satellite dot. Several other zoom patterns did not turn the camera into NaN
either. So the crash has not been reproduced in headless Chromium, and those checks alone would not catch
its return. The test therefore also asserts that the dot layers are translucent, which is the fix itself.
One run of the mutated page ended with the browser target closing during a zoom; it did not happen again
and was not explained.

## Vendoring

- **satellite.js 5.0.0** (MIT, 23 KB): copied to `web/vendor/`. Worth it.
- **CesiumJS 1.124.0** (Apache-2.0): not copied. `Build/Cesium` is 19 MB (Cesium.js plus Workers,
  Assets, ThirdParty, Widgets loaded at run time) and would stay in the git history of every upgrade.
  Keep the CDN, pin the exact version, add integrity hashes.

The page asks for `cesium@1.124`, which jsDelivr resolves to the newest 1.124.x (1.124.0 today).

### The tags in `web/index.html`

Stylesheet:

<!-- css -->
```html
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/cesium@1.124.0/Build/Cesium/Widgets/widgets.css" integrity="sha384-ghEeMdcWWzRv/BPeUcX835vcKDGrxvROXisl/Btpv3GeekBUXTSPVcFJpI1Tcrgp" crossorigin="anonymous">
```

Libraries:

<!-- js -->
```html
<script src="https://cdn.jsdelivr.net/npm/cesium@1.124.0/Build/Cesium/Cesium.js" integrity="sha384-5oazsHA45lZs9jgvxUv40qbMATfjwmtR/wQePfqDAeIDIhGmSK2V0gpRoCpZVBzJ" crossorigin="anonymous"></script>
<script src="vendor/satellite.js-5.0.0/satellite.min.js" integrity="sha384-e6V1JVpc+kVNTxT0gEOla7yL4c92Romsw7itPoipfzHbEjzUwPhTv6oeVDMHHzqT" crossorigin="anonymous"></script>
```

Checked by serving `index.html` with exactly these lines through request interception:
all three tags carried integrity attributes, the vendored satellite.js was loaded, 1641 satellites were shown,
and there were no errors.

Limit: the hashes cover `Cesium.js` and `widgets.css` only. The workers and assets that Cesium fetches
later come from the same pinned path without a check.

If the page must work with no internet (the resilience goal), vendor Cesium too: unpack the npm tarball's
`package/Build/Cesium` into a git-ignored `web/vendor/cesium/` at install time and point the two tags
there. Map tiles would still need the network except the bundled Natural Earth layer.

## Licence

`LICENSE` is the unmodified AGPL-3.0 text from <https://www.gnu.org/licenses/agpl-3.0.txt>.
The owner accepted it on 23 Dec 2026. Two facts behind it:
`interp/telemetry.py` imports satnogs-decoders (AGPL-3.0), and `meshtastic` (GPL-3.0-only, mesh bridge)
can be combined with AGPL-3.0 but not relicensed permissively. Not legal advice.

The licence covers our code only, not the data below.

## Attribution obligations

"Seen" = read at the source for this file or in the report named. Anything else is marked.

### Data and imagery

| Source | Terms | What we must do | State in the page |
|---|---|---|---|
| SatNOGS Network and DB (satellites, transmitters, TLE, stations, observations, audio, frames) | CC BY-SA 4.0 (Network page footer links to that version, read 23 Dec 2026; DB: `research/01`) | credit, link, name the licence, say if changed; share derived **data** under the same licence (`comms.json`, `images.json`, `telemetry.json`, samples, fixtures) | footer: done. Data files committed to the repo should carry a `licence` field or a NOTICE |
| Sentinel-2 cloudless **2016**, EOX | CC BY 4.0 (WMTS capabilities, read 2026-12-23) | "Sentinel-2 cloudless - https://s2maps.eu by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016)", link to the licence | footer text is there, **no links**. Do not switch to a later year: those layers are CC BY-NC-SA 4.0 |
| NASA GIBS | open; asks for an acknowledgement (GIBS API docs, read 2026-12-23) | "We acknowledge the use of imagery provided by services from NASA's Global Imagery Browse Services (GIBS), part of NASA's Earth Science Data and Information System (ESDIS)." | footer says "NASA GIBS, VIIRS..." only; put the full sentence in README or an About panel |
| Natural Earth (layer, land masks) | public domain (terms page, read 2026-12-23) | nothing required | credited anyway |
| receiverbook.de | **no terms of reuse stated** (only an Impressum link was found) | ask the operator before publishing the list; keep `receivers.json` out of git | footer names it |
| SondeHub | CC BY-SA 2.0 (per `docs/nav.md`) | credit, licence, share alike | nav layer panel (per `web/modules/nav.js`) |
| adsb.lol | ODbL 1.0 (per `docs/nav.md`) | credit, licence, share-alike of the database | same |
| Fintraffic Digitraffic | CC BY 4.0, Fintraffic's own wording (per `docs/nav.md`) | credit as they word it | same |

`docs/nav.md`, `docs/shadow.md` and `docs/mesh.md` hold the terms for their further sources; they were not
re-checked here. `docs/images.md` did not exist when this was written.

### Software

| Library | Licence | Obligation |
|---|---|---|
| CesiumJS 1.124.0 | Apache-2.0 (package.json) | keep licence and notices when redistributing (`LICENSE.md`, `ThirdParty.json`). The page hides `.cesium-widget-credits`, so imagery credits must stay in our footer |
| satellite.js 5.0.0 | MIT (package) | keep the copyright and permission notice (done in `web/vendor/`) |
| satnogs-decoders | AGPL-3.0 | source offer to network users; public repo linked from the page (**the page has no source link yet**) |
| meshtastic (Python) | GPL-3.0-only | only when distributed together |
| faster-whisper, CTranslate2, onnxruntime | MIT | notice when redistributing |
| torch, transformers, NumPy, SciPy, PyAV, soundfile, librosa, FastAPI, uvicorn, websockets, sgp4, Pillow, kaitaistruct | permissive (Apache/BSD/MIT/ISC, from installed package metadata) | notice when redistributing. PyAV and soundfile wheels bundle FFmpeg / libsndfile (LGPL): check before shipping binaries, not checked |
| Speech models (Cohere Transcribe Nano: Apache-2.0; Whisper small/base: MIT) | per `docs/speech.md` | not re-checked here; weights are not in the repo |

## Measurements

`node tests/page/_measure.js gpu`, all modules loaded, 1400x850, headless Chromium on the Intel UHD
(TGL GT2) GPU, i3-1125G4. Load average was 1.6 at the start and 13.8 at the end (other work started
during the frame measurement, which also includes Chromium's own load). "x4" is Chromium's CPU throttling,
a rough stand-in for a phone.

| | x1 | x4 |
|---|---|---|
| `passes()` for a clicked point (652 passes), main thread blocked | 1.43 s median, 1.51 s max | 6.7 s median, 7.3 s max |
| `passes()` for one station (214 passes) | 0.50 s | 2.6 s |
| select a point -> table on screen | 1.68 s | 6.3 s |
| 1 s tick `updateSatellites()` | 6 ms | 34 ms |

| Frame rate (x1) | fps | median frame | 95th percentile | worst |
|---|---|---|---|---|
| as loaded | 41 | 23 ms | 43 ms | 67 ms |
| every checkbox on | 39 | 24 ms | 47 ms | 86 ms |
| every checkbox on, "From here" open | 31 | 31 ms | 55 ms | 108 ms |

An earlier run on a busier machine gave 1.20 s / 5.3 s for the clicked point and 55 / 41 / 43 fps, so take
the frame rates as 30-55 fps, not as exact figures.

Not measured: a real phone, a visible (non-headless) window, zoomed-in views with much tile loading.

### Pass computation

A click on the ground freezes the page for about 1.5 s here and 5 to 7 s with the CPU throttled four times; the globe,
the toast pop-ups and the panel all stop. Frame rate and the 1 s tick do not need a worker.

Done differently since: `passesAsync` in `app.js` computes in slices of about 12 ms, so the globe keeps moving, and a clicked
place now asks for the antenna band, which cuts the list. The table above is from before that change.

## Dependencies

Tests: Node 22, `puppeteer-core` (not in the repo; `npm install --no-save puppeteer-core` in any directory
and set `NODE_PATH`), system Chromium. No Python venv was created for this part.
