# Images from stations

Weather-satellite pictures that volunteer stations received, placed on the globe. Also a decoder for SSTV
(pictures sent as sound over FM).

Files: `interp/images.py`, `web/modules/images.js`, `web/data/images.sample.json`, `tests/images/`.
`web/data/images.json` is generated and git-ignored; the page falls back to the sample if it is missing.

## Run

    uv venv .venvs/images --python 3.12
    uv pip install --python .venvs/images/bin/python numpy scipy pillow sgp4 soundfile   # to run
    uv pip install --python .venvs/images/bin/python pytest pysstv                       # to test

    .venvs/images/bin/python -m interp.images fetch            # download pictures, at most 40 files over all runs
    .venvs/images/bin/python -m interp.images build --sample web/data/images.sample.json   # about 2 minutes
    .venvs/images/bin/python -m interp.images sstv RECORDING.ogg --out PREFIX

`fetch` and `build` read SatNOGS observation records from JSON files (default: the two
`research/evidence/03-weather-imagery-obs-*.json`). They never call the SatNOGS API. `fetch` only downloads from the
two SatNOGS storage hosts, plus three Natural Earth map files (public domain). The cache is `data/images/`.

## How a picture gets its place

The station uploads a plain PNG: no coordinates, and no time of the first line. The pass window is much longer than the
picture, so the start time alone would leave an error of hundreds of km. Steps:

1. Pick one sensor picture per pass: false colour by day, infrared at night. Composites on which the decoder paints a
   stored map (MSA, MCIR) are not used, because gaps would look like received ground.
2. Reject it if under 35% was received, if it is black or flat, or if it has under 400 lines. Lost and smeared blocks
   become transparent.
3. Compute the ground point of each pixel from the TLE (SGP4) and the scan geometry (110.1 degrees, 6.5 lines/s).
4. Find the time of the first line, best method first. `placement.method` in the JSON says which was used:
   - `land`: slide the picture along the orbit until land and sea match the map.
   - `coast`: fit the coastlines that the station's decoder drew. Not checked against the picture.
   - `window`: centre it in the pass window. Off by up to hundreds of km. Drawn with a dashed yellow outline, like `coast`.
5. Resample to a latitude/longitude rectangle. The JSON has `rect` [W, S, E, N], four `corners`, the curved `outline`
   and the picture as a WebP data URI. Pictures reaching beyond 80 degrees latitude are refused.

## Result on the real records (2026-12-21 and 22)

21 usable records: 11 pictures downloaded, 5 placed, 6 rejected (4 black or flat, 2 with 25% and 7% received), 10 not
downloaded because of the file limit (39 of 40 used). All 5 were placed by `land`.

| Observation | Station | Land score | Near-coast score |
|---|---|---|---|
| 15711519 | NKUA EVRIPOS - VHF | 0.56 | 0.58 |
| 15706909 | VK4ATW - Discone | 0.68 | 0.63 |
| 15709205 (infrared, night) | NKUA EVRIPOS - VHF | 0.63 | 0.41 |
| 15706912 | Hamiltron | 0.49 | 0.69 |
| 15707785 | AstroUFRO (VHF + UHF) | 0.66 | 0.82 |

## Accuracy

About 10 km in the middle of the swath, worse at the left and right edges. This is an estimate, not a survey:

- Matching each half of a picture separately (top, bottom, left, right) moved it at most 5 km along the track, in the
  16 of 20 halves where the match worked (a one-off check, not in the tests). The other 4 halves had too little coast and gave no usable match.
- On 15707785 the match and the coastlines drawn by the station's decoder agree to 1 km. That is the only independent check.
- The sideways tilt is fixed at 0.4 degrees. An error of 0.5 degrees moves the middle by 7 km but the edges by about 40 km.
- One second of time error is 6.6 km along the track.
- On both NKUA EVRIPOS pictures the decoder's own coastlines are about 345 km from our position. The land and sea visible
  in the picture agree with ours. The cause at that station is unknown.

False matches: each picture was also tried on 11 other parts of the orbit, 55 wrong places in all. None was accepted. The
thresholds were chosen on these same 5 pictures, so this is not proof for new ones. The closest wrong place
scored 0.59 / 0.42 (needed 0.35 / 0.5). The infrared limit (0.33 near the coast) rests on one picture.

## SSTV

A pure Python decoder was straightforward, so it is in `images.py` (numpy and scipy only): Robot 36, Martin M1,
PD 90, 120, 160, 180 and 240. It finds the header, reads the mode and corrects the sound card clock.

- Pictures encoded with pySSTV, an independent encoder, decode with a mean error of 1.2 to 5.7 of 255 (Robot 36,
  Martin M1, PD 90, PD 120, PD 180). PD 160 and PD 240 are untested.
- With added noise the Robot 36 error rises to 22 (noise RMS 0.25) and 39 (RMS 0.5).
- The Martin M1 example recording of github.com/colaclanth/sstv (GPL-3.0; used only as a local test file, not in the
  repository) decodes to a clear picture. Mean difference from that project's own result: 18.5 of 255.
- All 26 recordings in `data/fixtures/audio` give no picture, as expected: no false alarms.
- **Not tested on a recording from a satellite**: there is none in the fixtures. Doppler shift and fading are not covered.
- A picture whose header was missed is not decoded. SSTV pictures are not shown on the page; the command only writes PNGs.

## Page

Toggle "Images from stations" and button "Station images". The panel lists each picture with time, satellite, station,
share received and position quality, and the rejected ones with the reason. Click a picture to fly to it. The satellite,
station and clicked-place panels list matching pictures. The browser reads only `web/data/`.

## Tests

    .venvs/images/bin/python -m pytest tests/images -q                       # 24 passed (2026-12-23)
    NODE_PATH=<dir with puppeteer-core> node tests/images/page.test.js       # 13 checks, all passed (2026-12-23)
    .venvs/images/bin/python tests/images/false_matches.py                   # 0 of 55 accepted, over 10 minutes

Tests on real pictures are skipped without `data/images`. Screenshots go to `~/aoslos-shots/images-*.png`.

## Limits and what is not done

- Only Meteor-M N2-3 and N2-4 LRPT pictures. The input is a fixed set of records; nothing fetches new ones yet.
- Not official weather data. Brightness is stretched for display, so values are not measurements.
- Pictures lie 3 km above the ground so that they do not flicker, and are not darkened on the night side.
- Pictures are embedded in one JSON file (428 KB for 5). With many more, separate files would be better.
