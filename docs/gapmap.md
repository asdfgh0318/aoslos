# Coverage gap map (`web/modules/gapmap.js`)

Shows where one new ground station would add listening time that no active station provides today.
It is a model, not a measurement.

## What it does

- Toggle **Coverage gap map** draws a 1° raster on the globe, with a legend. Two views:
  - **Value of a new station here** (orange): minutes a day a new station (horizon 10°) would hear one
    550 km satellite while no active station hears it. Clear means under half a minute.
  - **Stations hearing a satellite overhead** (blue): how many active stations hear a 550 km satellite
    right above the cell. Clear means none.
- **Count public web receivers** also counts directory entries that mention VHF/UHF (94 today).
- **Click the globe** with the layer on: the "From here" panel gets a section, at its end, with the pass time a new
  station would have, how much of it is new, the stations that already hear that cell, and the nearest ones.
- **Station panel**: how much of that station's coverage no other counted station has.
- Button **Coverage gaps**: offline stations whose return would add most (only ones that once delivered an
  observation and have a position), and the map's highest values on land.

The browser fetches nothing extra; the module uses the snapshot and receiver list already in the page.

## Method

1. A satellite at height h is above a station's horizon limit e when its ground point is within the Earth
   angle `acos(Re cos e / (Re + h)) - e` of the station: 23.0° (2,557 km) for e = 0°, 15.0° (1,664 km) for 10°.
2. Each 1° cell counts the active (Online or Testing) stations whose circle holds its centre.
3. Each cell gets the share of time a satellite spends over it. Longitudes are even over many days; latitude
   follows `F(L) = 1/2 + asin(sin L / sin i) / pi`. The inclinations are those of the 1,539 satellites in the
   snapshot with an active transmitter and at least 11 orbits a day.
4. Value of a new station = 1440 min x the sum of those shares over the unserved cells in its 10° circle.

The calculation runs in a Web Worker, with the main thread as fallback. The top of the colour scale is the
95th percentile by area, because a lat/lng grid over-counts the poles.

### Simplifications

- Round Earth, circular orbits, one height (550 km) for every satellite; no atmosphere.
- Every Online or Testing station is assumed to be free and able to receive the signal, whatever its bands. Real
  stations miss passes, so real gaps are larger.
- One horizon value per station, for all directions. Many stations list 0°, which is optimistic.
- Web receivers are assumed to have a 10° horizon; nobody checked that they hear satellites.
- "Someone hears it" is yes or no: no signal strength, no minimum useful pass length.
- Each place is judged alone. Building one station lowers the value of its neighbours.
- The number of passes in the panel is the pass time divided by a mean pass length (about 6 min), which ignores
  Earth rotation. This figure was not checked by the simulation.
- The land mask (2°, Natural Earth 1:110m, public domain) is used only for the list of highest values. It leaves
  out small islands.

## Results with the 22 Dec 2026 snapshot

359 active stations hear a 550 km satellite about 50% of the time. The highest values are near the South
Pole (89 min/day), because most orbits here are near-polar.

## Tests

No Python packages and no virtual environment are needed.

```
node tests/gapmap/maths.test.js
NODE_PATH=<folder with puppeteer-core> node tests/gapmap/page.test.js
```

Both passed on 23 Dec 2026.

- `maths.test.js`, 20 checks. The two-station toy case matches a brute-force count (0 mismatches; largest
  difference in value 1.8e-6 min/day). Against a 30-day simulation of an orbit over a turning Earth, at 5 places,
  pass time agrees within 0.5 min/day and new time within 0.5 min/day. The real snapshot took 166 ms.
- `page.test.js`, 19 checks, in Chromium with software rendering: worker used, raster matches the grid with north up,
  dots drawn over the raster, quick clicks end in the right state, panels, no page errors, no SatNOGS API requests.
  A recompute blocked the page for 50 to 154 ms over three runs. Screenshots go to `~/aoslos-shots/gapmap-*.png`.

To rebuild the land mask: save
`https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_land.geojson` as
`data/gapmap/ne_110m_land.geojson`, run `python3 tests/gapmap/make_landmask.py` and paste the output into `LAND`.

## Known problems and what is not done

- **The first switch-on can freeze the page for a few seconds in the test browser**: 2.8 and 4.2 s measured on a busy
  machine with software rendering. The module's own drawing took about 0.1 s of that; the rest is probably Cesium
  preparing the shader, which was not confirmed. Not measured on a real graphics card.
- No filter by band (VHF, UHF, S), no choice of orbit height or horizon.
- Not compared with real SatNOGS observations.
- Some offline entries may still have a wrong position (for example station "a" at 83.5° N).
