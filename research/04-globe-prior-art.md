# 04 - Globe view: prior art, rendering stack, orbital data

Date: 2026-12-22. Evidence: `research/evidence/04-globe-prior-art-*`.
Tags: [V] seen at source today (API/curl/raw file). [V-wf] seen at source today through a WebFetch summariser, not a raw dump (quote not grepped). [S] secondary only. [?] not confirmed.

## 1. What is "project Osiris"?

Most likely match: **OSIRIS, github.com/simplifaisoul/osiris** [V] ("Open Source Intelligence & Reconnaissance Integrated System", sold as "a Palantir Alternative").
- MIT licence, TypeScript, created 2026-05-12, 12,552 stars, last push 2026-12-21 (GitHub API, `evidence/...-osiris-repo.json`).
- Stack from README and package.json: Next.js 16, React 19, **MapLibre GL 6.7 (globe, WebGL)**, three 0.187, satellite.js ^7, react-map-gl (`...-osiris-package.json`).
- Shows: flights (OpenSky), 17,000+ public CCTV, USGS quakes, NASA FIRMS fires, EONET, NOAA SWPC and "Satellites" via **N2YO**, conflict zones, news streams, crypto/sanctions tracing, port scanner. Satellites are one small row of many [V] (`...-osiris-readme.txt`).
- Cautions: the repo description ends in a crypto-token string and the README links Patreon [V]. ForkLog reports the developer admitted the UI implied source-verified accuracy that it did not have [S, via web search; not fetched]. Several forks exist (bjdubb, carbon-evolution, WilliamTaack) [S].
- Other "Osiris" repos exist (SourceForge mirror, ST-Osiris-OSINT) [S]. I cannot prove this is what the owner meant, but "globe dashboard with many live layers" fits. **Ask the owner** (see Open questions).

Takeaway: Osiris is a layered "everything on a map" dashboard. It has no ground-station network, no RF data, no decoding. The owner's idea (RF-centred, live receive) is a different product that borrows the look.

## 2. Name clash: "OpenSpace"

- **OpenSpace** is an established open-source astrovisualisation project: github.com/OpenSpace/OpenSpace (1,354 stars, pushed today, MIT-style LICENSE.md "Copyright (c) 2014-2026") [V]; site openspaceproject.com returns HTTP 200 [V]; origin Linkoping University + American Museum of Natural History, NASA-funded, JOSS paper 2017 [S via web search].
- GitHub user/org `openspace` exists; npm `openspace` and PyPI `openspace` are taken [V] (`...-names-check2.txt`). Only `openspace.org` resolves in DNS; .com/.space did not [V, DNS only - not a registration check].
- Trademark: I found no registration or legal page for the name [?]. Confusion risk is real regardless: same words, same "space visualisation" audience, same search results. A USPTO/EUIPO search is not done.
- Recommendation: keep "OpenSpace" as a folder/working name only; pick another public name before publishing.

Eight alternatives, quick availability check (GitHub user page, npm, PyPI, DNS A record; "free" here means only "not found", not a trademark clearance):

| Name | GitHub user | npm | PyPI | DNS .com/.org/.space | Verdict |
|---|---|---|---|---|---|
| Aoslos (AOS/LOS) | free | free | free | none/none/none | looks free; opaque to non-hams |
| Orbitwatch | free | check failed | check failed | none/none/none | looks free; generic |
| Skyfoot (footprint) | taken | free | free | .com resolves | partly taken |
| Earshot | taken | free | taken | .com .org resolve | taken |
| Groundlink | taken | free | free | all three resolve | taken |
| Heliograph | user exists | ? | ? | ? | user exists; no repos found by name search [V] |
| Perigee | user exists, repos exist (31 stars max) | ? | ? | ? | crowded |
| Groundtrack | user exists, small repos | ? | ? | ? | taken as plain word |

Satlisten and Downrange were not checked (command timed out). Heliograph/Perigee/Groundtrack come from `...-names-github.txt`, GitHub only. Also note "Downlink" and "Overhead" are extremely crowded (425 and 2,255 repo-name hits) [V].

## 3. Prior art on satellites and ground stations

| Project | Open source / licence | What it does | Missing vs the owner's idea |
|---|---|---|---|
| SatNOGS Network (network.satnogs.org) | Network code AGPL-3.0 on GitLab [V-wf]; old GitHub mirrors dead since 2018 [V] | Station list/map, observations, scheduling. API: 4,646 stations of which 314 Online, 45 Testing, 4,287 Offline [V] (corrected by fact-check 2026-12-22: https://network.satnogs.org/api/stations/?format=json) | No 3D globe, no live listen-in, no weather overlay |
| SatNOGS DB (db.satnogs.org) | AGPL repo [S]; data API open | 2,900 objects: 1,710 in orbit, 1,146 re-entered, 43 future [V]; TLEs sourced from Space-Track [V] | Catalogue only |
| KeepTrack.space | **AGPL-3.0**, TypeScript, WebGL2, web workers; hosted app uses a private "Pro" module; KeepTrack names are trademarks [V]/[V-wf] | Full 3D catalogue, sensors, passes, launch/breakup sims | No RF/ground-station network. AGPL means a derived web app must publish its source |
| stuffin.space | jeyoder/StuffInSpace: 834 stars, **no licence file** (raw LICENSE 404) [V]; KeepTrack's ancestor was MIT [V-wf] | WebGL debris view | Unlicensed = cannot reuse |
| CelesTrak visualisation | Data site, not a globe app [V] | GP data, SOCRATES, etc. | n/a |
| N2YO | Closed; API needs a key, 1,000 TLE/positions per hour, 100 radio-passes per hour [V-wf] | Passes, "above" | Closed, quota-limited |
| satvis.space | **MIT**, CesiumJS + satellite.js + Vue, PWA, ground-station passes [V-wf]; 413 stars, pushed 2026-12-17 [V] | Closest open-source base for a Cesium design | No station network |
| gpredict | GPL-2.0, desktop, 1,226 stars [V] | Tracking + Doppler + rotator | Not web |
| Look4Sat | GPL-3.0, Android, 1,569 stars [V] | Pass prediction, SDR/rotator control | Not web |
| TinyGS (tinygs.com) | GPL-3.0 firmware repo, 1,515 stars [V]; site claims 2,250+ active stations, 8,750+ users, 65M+ packets [V-wf] | LoRa sats ground-station network on ESP32 | Map is a hero image, no API mentioned on page [V-wf]; not SatNOGS |
| satellitemap.space | Licence/terms not stated on page [V-wf] | Starlink/GPS live map, "SatNOGS amateur radio tracking" tool | Closed, constellation-focused |
| OSIRIS | MIT [V] | See section 1 | No RF |

**Gap the owner's idea fills:** one globe joining (a) station network status, (b) what each satellite transmits, (c) live audio/IQ from consenting stations, (d) decoded imagery as an overlay, (e) a feed of decoded messages. No project above does (c)-(e). Whether each is feasible and legal is covered in other reports.

## 4. Rendering stack for ~15-30k objects + ~2k stations + raster overlays

Scale check: the CelesTrak active group and SatNOGS lists are in the low tens of thousands at most; satellite.js blog speaks of "over 30 000 satellites" in the full database [V-wf]. The SatNOGS station count is 4,646 including offline, so ~2k "stations" is the right order if only recently seen ones are drawn [V].

| Option | Licence | Fit | Concerns |
|---|---|---|---|
| **CesiumJS** | Apache-2.0, 16.1k stars, pushed today [V] | True 3D globe, camera, time model, imagery layers (WMS/WMTS/XYZ), terrain optional. satvis proves satellite use [V-wf] | Heavy bundle. Per-entity API is slow: one report 8,000 Entities ~18 ms/frame vs ~0.3 ms with one PointPrimitiveCollection; another report 37,000 points at 1-2 FPS [S, forum/blog, anecdotal]. Cesium ion tiles are a separate commercial service [?] |
| **MapLibre GL globe** (as OSIRIS) | BSD-style (GitHub says NOASSERTION) [V] | Light, raster overlay is native (image/raster sources), same API as flat map, good for station markers and footprints | Satellites at altitude need a custom layer (deck.gl/three) because the globe is a surface projection. Terrain/3D tilt is thinner than Cesium [?] |
| **deck.gl GlobeView** | MIT, 14.9k stars [V] | Strong at 100k+ point layers on GPU | GlobeView page says "This class is experimental"; TileLayer/MVTLayer support experimental; HeatmapLayer unsupported; no high-precision above zoom 12 [V-wf] |
| **three.js + globe.gl** | MIT, 3.3k stars, last push 2026-08-22 [V] | Fast to prototype, nice visuals | You build tiles, picking, time, LOD yourself; weak for real map overlays |
| KeepTrack engine | AGPL-3.0 [V] | Complete catalogue UI | Forces AGPL, trademark limits, engine not designed as a library [?] |

No authoritative benchmark exists for "satellite.js in a worker, 20k objects, 60 fps" (searched; none found) [V negative]. Plan to benchmark ourselves.

### SGP4 in the browser

- **satellite.js 7.2.0** (2026-11-12), MIT [V]. Since 7.0.0 (2026-03-24) it has a **Bulk Propagation API in C++/WASM, "3x to 12x improvement compared to `propagate` loop ... speed up is not guaranteed in all cases"** [V, CHANGELOG, `...-satellitejs-changelog.txt`]. Multi-thread build needs `SharedArrayBuffer`, so COOP/COEP headers on the host [V-wf]. That constrains embedding third-party iframes/images.
- It takes OMM JSON ("preferred for new applications") [V], and adds `alpha5ToNumber` for TLE catalogue numbers above 99999 [V].
- Design that works without proof of speed: propagate all objects in a Web Worker once per second (or every N frames), interpolate on the GPU between samples, and write one typed array into a point primitive/instanced layer. Orbit lines only for selected objects. Do not create one Entity per object.
- GPU propagation exists in KeepTrack-style engines [?]; not needed at this scale.

### "Which satellites are over this station now" (footprint maths) [derived, standard geometry]
For altitude h, Earth radius R, minimum elevation e: Earth central angle to the horizon edge `lambda = arccos( R/(R+h) * cos e ) - e`. Footprint radius on ground = `R * lambda`. A satellite is visible when the elevation from the station, computed from the ECI->ECEF->topocentric transform, exceeds the station's `min_horizon` (SatNOGS station records carry `min_horizon`, `altitude`, `lat`, `lng`) [V sample in `...-satnogs-stations-sample.json`]. Use the central-angle test for a fast prefilter over 30k objects, then exact elevation for survivors. Doppler: satellite.js provides `dopplerFactor` [V]; note its change planned in the next major version [V].

## 5. Orbital element sources and terms

| Source | Access | Limits and terms | Notes |
|---|---|---|---|
| **CelesTrak GP** (`celestrak.org/NORAD/elements/gp.php?GROUP=...&FORMAT=json`) | No account. JSON returned HTTP 200 today with OMM-style fields (`NORAD_CAT_ID`, `MEAN_MOTION`, `BSTAR`...) [V] (`...-celestrak-gp-json-sample.json`) | "CelesTrak only checks for new GP data once every 2 hours" [V]; temporary IP blocks; firewall after >1,000 HTTP 403/301/404 in a day [V]; ~100 MB/day warning [V-wf]. Redistribution terms not stated on that page [V-wf] | Cache server-side and serve to clients from our own backend |
| **Space-Track** | Account required, separate account per user [V-wf] | <30 requests/min and <300/h; GP once per hour; multi-account circumvention banned [V-wf]. "Basic SSA data" has blanket redistribution approval with citation; other data may not be transferred without approval [V-wf] | Read the full agreement before mirroring. Legal read needed |
| **SatNOGS DB TLE** (`db.satnogs.org/api/tle/`) | No key; returned ISS TLE today [V] | `tle_source: "Space-Track.org"` so Space-Track terms probably flow through [V] | Handy because it is keyed to SatNOGS `sat_id` |
| N2YO | Key [V-wf] | 1,000/h TLE | Not for bulk |

### 5-digit catalogue rollover and OMM
[?] (not re-verified by fact-check 2026-12-22: celestrak.org timed out on every request; only the REST-API note "Update July 20, 2026: The API now supports objects with catalog numbers greater than 100000" was seen elsewhere, https://celestrak.org/NORAD/elements/) CelesTrak banner today: **"URGENT: We ran out of 5-digit catalog numbers on 2026-07-11. The official USSF SATCAT is now at 101750. All newly cataloged objects have 6-digit catalog numbers of 100000+ and GP data will not be available for them usi[ng the TLE format]"** [V, raw page grep]. The same page says TLE "will not support objects with catalog numbers above 99999", recommends OMM XML and allows CSV/JSON [V-wf]. The page also carries an older "69999" statement, so it is internally inconsistent; trust the banner [V]. Implication: **ingest OMM JSON only, store NORAD id as integer (not 5-char string), never parse TLE for new objects.** SatNOGS DB `norad_cat_id` is an integer in its API sample [V]. Check that SatNOGS still emits TLE for 6-digit objects [?].

## 6. Recommendation

1. **Renderer: CesiumJS** for the 3D globe (Apache-2.0, time model, imagery layers for weather overlays, proven by satvis), with satellites in a single point primitive collection fed from a worker, not Entities. Fallback if bundle weight or Cesium learning curve hurts: MapLibre globe + deck.gl/three custom layer (the OSIRIS route), accepting less terrain and camera polish. Prototype both with 30k points before committing; that is a one-day test.
2. **Propagation:** satellite.js 7.x, bulk WASM API in a worker; OMM JSON in.
3. **Data backend:** nightly/2-hourly fetch of CelesTrak GP + SatNOGS DB/Network into our own cache, served as one compressed JSON/binary file. Clients never hit upstream.
4. **Licence of our code:** MIT or Apache-2.0 is compatible with satellite.js, Cesium, deck.gl, MapLibre. Do **not** copy KeepTrack code (AGPL + trademark) unless the owner chooses AGPL for the whole project; do not copy stuffin.space (no licence). GPL code (gpredict, Look4Sat, TinyGS) can be studied, not copied, into a permissive project.
5. Weather imagery overlays and station audio: handled by other reports; the globe should expose a generic "image-on-ground" layer (georeferenced raster with timestamp) and a "station detail panel".

## Could not retrieve
- satellitemap.space terms/licence (page has none) and tinygs.com map internals/API (page text only).
- MapLibre globe example page (https://maplibre.org/maplibre-gl-js/docs/examples/globe/ returned 404); CelesTrak `gp-api.php` documentation (404).
- Space-Track "Basic Services/How To" pages (behind login); full Space-Track user agreement beyond the visible text.
- n2yo Terms of Use page; USPTO/EUIPO trademark search for "OpenSpace".
- satellite.js benchmark charts (images only).
- ForkLog article on OSIRIS accuracy admission (seen only as a search snippet).
- SatNOGS Network licence confirmed only through a summariser on GitLab; the map view is JS-rendered.

## Open questions for the owner
1. Is "Osiris" the simplifaisoul/osiris dashboard? If you meant something else (a game, a different map), what?
2. Public name: keep any link to "OpenSpace" or rename now? Pick from the list above or give your own.
3. Licence for the code: permissive (MIT/Apache) or copyleft (AGPL, needed if you want to reuse KeepTrack code)?
4. Is 3D globe with terrain and camera work essential, or is a MapLibre-style lightweight globe acceptable?
5. Must the app work without our own backend (static/serverless like satvis), or is a server that caches data and relays audio acceptable?
6. Will you run Space-Track-sourced data publicly, or restrict to CelesTrak and SatNOGS?

## Risks / blockers
- **Name:** "OpenSpace" collides with a NASA/AMNH-backed project; pick another name.
- **Licence:** KeepTrack AGPL + trademark; stuffin.space has no licence; copying code from either is risky.
- **Data terms:** Space-Track redistribution beyond "basic SSA data" needs approval; CelesTrak blocks aggressive clients; both force a caching backend.
- **TLE obsolescence:** 6-digit catalogue numbers since 2026-07-11; any TLE-only code path breaks for new objects.
- **Performance:** no published benchmark for 20-30k satellites at 60 fps in Cesium; budget a prototype. SharedArrayBuffer multithreading needs COOP/COEP headers, which can break embeds.
- **Station status:** only ~314 of 4,646 SatNOGS stations are "Online" [V] (corrected by fact-check 2026-12-22: https://network.satnogs.org/api/stations/?format=json); a map of "all ground nodes" will be mostly dead stations. Filter by `last_seen`.
- **Community/ethics:** OSIRIS's crypto-token and accuracy problems show the "OSINT dashboard" genre attracts hype; label data provenance clearly.
