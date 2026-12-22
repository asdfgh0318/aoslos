# 03 - Weather-satellite imagery as a ground overlay

Date of research: 2026-12-22. Tags: [V] seen at the source today, [S] secondary only, [?] not confirmed.
Evidence files: `/home/adam/ŻYCIE/OpenSpace/research/evidence/03-weather-imagery-*`.

## Bottom line

1. The US NOAA POES fleet (NOAA-15/18/19) is decommissioned. Only Meteor-M N2-3 / N2-4 LRPT on 137 MHz is a practical, active VHF target for volunteer nodes today. [V]
2. SatNOGS already stores decoded Meteor images per observation, retrievable through the public Network API. But they are flat PNGs, not georeferenced, and only about 5 stations produce them. [V]
3. A "weather overlay from all nodes" is feasible for Meteor only, and the coverage is patchy. It needs our own re-projection step (TLE + timestamps, via SatDump). Official data (NASA GIBS, RainViewer) must be the base layer. [V]

## 1. Satellite status (Dec 2026)

| Satellite | Status | Downlinks | Hobby hardware | Source |
|---|---|---|---|---|
| NOAA-18 | Decommissioned 2025-06-06 17:40 UTC (S-band TX failure) [V] | APT 137.9125, HRPT 1707 | - | NESDIS notice |
| NOAA-19 | Decommissioned 2025-08-13 16:55 UTC [V] (one OSPO page says 18:55 [S]) | APT 137.1, HRPT 1698 | - | same |
| NOAA-15 | Decommissioned 2025-08-19 20:37 UTC [V] | APT 137.62, HRPT 1702.5 | - | same |
| Meteor-M N2-3 | SatNOGS DB "in orbit". LRPT and HRPT transmitters listed active [V]. 10 LRPT observations among the latest 100, real images from 4 stations in 3 weeks [V]. WMO OSCAR says X-band link failed, so no global/SAR data [S] | LRPT 137.1/137.9/137.9125 (72/80 kbps), HRPT 1700 | V-dipole/QFH + RTL-SDR for LRPT. 1.7 GHz dish + tracker + LNA for HRPT | `evidence/...db-transmitters.txt`, `...obs-57166.json` |
| Meteor-M N2-4 | In orbit [V]. 8 LRPT of latest 100 observations, real images from 5 stations [V]. A May 2026 community thread mentions an "LRPT TX glitch" (no detail) [?] | LRPT 137.1/137.9/137.9125, HRPT 1700/1705 | same | same |
| MetOp-B / MetOp-C | SatNOGS DB "in orbit" [V]. AHRPT 1701.3 MHz [V, SatDump README example]. NOAA alerts show repeated MetOp-B AVHRR delays in 2026 [S] | AHRPT 1701.3 MHz, QPSK, ~3.5 Mbit/s | 1.2-1.5 m dish + tracker, or large helix. Not a V-dipole job | |
| FengYun-3 series, NOAA-20/21 (X-band HRD), GOES/Elektro/GK-2A LRIT/HRIT | I did not check these at source today [?] | | Dish + tracking. GEO is fixed dish | list under "Could not retrieve" |

Quote (NESDIS): "NOAA-15 was decommissioned on August 19, 2025 at 20:37 UTC and NOAA-19 was decommissioned on August 13, 2025 at 16:55 UTC." Also: "APT/LRPT - service will be left enabled, but do not use this service for operational use". Source: https://www.nesdis.noaa.gov/news/suspension-of-poes-data-users-after-june-16-2025-and-decommissioning (`evidence/...noaa-decommission.txt`).

Caveat: SatNOGS Network still shows NOAA-15 APT observations on 2026-12-18 from station WHS-SN-VHF, each with a 2080x1800 grayscale PNG (~1.3 MB). I did not view the content, so whether NOAA-15 still transmits usable APT is [?]. The SatNOGS DB marks the NOAA-15 APT transmitters "inactive" but the satellite "in orbit". Treat NOAA APT as unreliable and out of scope for v1.

## 2. What SatNOGS actually provides [V]

- Stations: the `/api/stations/` call returned 4,646 stations in one response. Status: 4,285 Offline, 315 Online, 46 Testing. About 145 non-offline stations list an antenna band covering 137 MHz; only 11 cover 1.7 GHz (my own filter on `antenna.frequency`/`frequency_max`). So HRPT/AHRPT from SatNOGS is practically nil. (`evidence/...stations-page1.json`)
- Observation artifacts: the observation record has `demoddata[].payload_demod` URLs on `s3.eu-central-1.wasabisys.com`. For Meteor, stations upload decoded imagery:
  - SatDump-style stations (VK4ATW, NKUA EVRIPOS, AstroUFRO, Wroclaw): dozens of PNGs per pass (MSU-MR channels, `MSA`, `MCIR`, `AVHRR_221_False_Color`, plus `_corrected`, `_map`, and `Filled_` variants). Example: observation 15710687 has about 60 PNGs.
  - "stusat" client (Hamiltron): one `*.lrpt-rgb.png` per pass, with a waterfall PNG. Observation 15713413, client_version `stusat 1.1.0`.
- Georeferencing: none. Files are plain PNG (e.g. 1568x1384 uncorrected, 2800x1384 `_corrected_map`). No GeoTIFF, no corner coordinates. The `_map` variants burn a coastline into pixels. The API gives station lat/lon, start/end time and the TLE used (`tle1/tle2` in each observation), which is enough to recompute the swath. [V]
- Image quality is uneven. Of 19 "good" Meteor observations I size-checked, one main image was 11 KB and rendered fully black; 17 were 0.3-9.6 MB; one HEAD failed. "Good" status is therefore not a guarantee of a usable image. (`evidence/...image-size-check.txt`)
- Volume: in the latest 100 observations per satellite, only 5 distinct stations (N2-4) and 4 (N2-3) delivered images. Most of the 100 are FSK telemetry observations of the 137.9 MHz carrier with no image. Order of magnitude: roughly 10-30 Meteor images a day worldwide from SatNOGS. This is a small sample (first page only, 100 rows per satellite), not a census. [V for sample, ? for global rate]
- API limits: I hit HTTP 429 from `network.satnogs.org` after about 15 requests in a few minutes. Any production ingest must be polite and cached.

## 3. Decode and projection tooling

| Tool | Licence | State | Use for us |
|---|---|---|---|
| SatDump | GPL-3.0 [V] | Latest release 1.2.2 (2024-11-29), repo pushed 2026-11-03 [V]. CLI: `satdump pipeline <id> baseband <file> <outdir>`, `satdump legacy live ...`, `satdump_sdr_server` [V]. Pipelines list at docs.satdump.org/pipelines.html (404 when I curled it, not read) [?] | Decoder on volunteer node. Its pipeline output already includes projected products on its side (the `_map` PNGs above come from it) [S] |
| noaa-apt | GPL-3.0 [V] | Last push 2024-02 [V] | NOAA APT only. Irrelevant now |
| meteor_demod (MIT), meteor_decoder (GPL-3.0) | | last pushes 2021 / 2020 [V] | Stale. Use SatDump |
| satpy (pytroll) | Apache-2.0 [V] | v0.60.0, 2026-03, active [V] | Server-side georeferencing/resampling to a grid. Needs readers for the input format, so best fed with calibrated/L1 data, not screenshots [S] |

To make a map tile from a SatNOGS PNG: take the image, observation start/end, the TLE (given in the observation), and the instrument scan geometry (MSU-MR swath about 2,800 km, 1.1 km at nadir [S, not rechecked]). Compute the sub-satellite track, build per-line ground points, warp onto Web Mercator (GDAL/GCPs). Accuracy depends on TLE age and clock error: expect errors of a few km to tens of km [?, my estimate, not measured]. Edge pixels are stretched by the wide swath. Clock error at the node (a second equals about 6.7 km along track) is the largest unknown. SatDump's own projection removes the guesswork if the node uploads its processed product (not just PNG) - that requires owner opt-in and a custom upload path.

## 4. Existing aggregators

| Source | What | Verdict |
|---|---|---|
| SatNOGS Network / DB | Observation artifacts, API, as above | Only machine-readable source with a public API [V] |
| usradioguy.com | Personal gallery (WXtoImg era), NOAA tracker | No API or shared archive found [V] |
| sat-archive.cpt-dingus.cc | Browsable historical archive, 430 GB, IQ/frames/images | Historical, asks for submissions. API not checked [S] (rtl-sdr.com) |
| "sat.fg8oj", community HRPT networks | Not retrieved | [?] |

## 5. Official imagery for base layer and gap filling

| Source | Latency | Licence / terms | Ease | Fit |
|---|---|---|---|---|
| NASA GIBS WMTS | Docs: "When requesting a visualization for the current date, much of the world may be empty" [V]. Daily layers (VIIRS NOAA-20/SNPP true colour) | Terms not in docs I fetched [?] | Excellent. I fetched a real tile (HTTP 200, image/jpeg 11.5 KB) from `epsg3857/best/VIIRS_NOAA20_CorrectedReflectance_TrueColor/default/2026-12-21/GoogleMapsCompatible_Level9/3/2/4.jpg` [V]. Layers also include `GOES-East_ABI_GeoColor`, `Himawari_AHI_...`, `IMERG_Precipitation_Rate_30min` per Capabilities XML [V] | Base layer. Note: MODIS Terra capabilities default date is 2026-12-02, i.e. about 3 weeks behind [V] |
| RainViewer | Radar frames every 10 min (observed `generated` timestamp and `radar.past` list) [V] | "available for personal and educational use only"; attribution required; best-effort, no SLA [V] | Very easy (`weather-maps.json` + tiles) | Radar layer for demos only. Commercial or heavy use is blocked [V] |
| NOAA on AWS | Buckets `noaa-nesdis-n20-pds`, `noaa-nesdis-n21-pds`, `noaa-goes19` (GOES-19 became GOES-East 2025-04-04) [S, search results; registry page 404 for the URL I guessed] | Open NODD data [S] | Needs S3 + format handling (NetCDF) | Good for GEO and VIIRS source data; heavier pipeline |
| EUMETSAT Data Store / EUMETView | Policy (Jan 2026): "Access to Core Data and Products is granted to all users world-wide on a Free and Unrestricted basis under a CC-BY-4.0 licence" [V]. Meteosat L1 with latency under 1 h is "Recommended" (licence, may be fee) [V]. AHRPT data is in the Core column [V, table layout from pdftotext] | CC-BY-4.0 for Core | Needs registration; API details not verified today [?] | Optional later for Europe GEO |

## 6. Recommended hybrid design

1. Base: GIBS GOES/Himawari GeoColor (near-real-time, tiled) and VIIRS true colour (daily). Tiles loaded directly by the browser, no storage on our side.
2. Crowd layer: ingest SatNOGS Meteor observations (status good, image artifact present, size above a threshold), pick one canonical PNG, recompute the swath from the TLE in the observation, warp to tiles with GDAL, and show on top of the base with an age stamp. Label each swath with station and time. Hide images tagged near-black.
3. Opt-in "raw" path: for owners who allow it, a SatDump post-processing step uploads projected products (GeoTIFF) with correct geometry. This is the only route to accurate georeferencing.
4. Fill gaps with GIBS; never present crowd images as official.
5. Do not build a v1 around HRPT/AHRPT: nearly no SatNOGS station can receive 1.7 GHz.

## Could not retrieve
- https://ospo.noaa.gov/data/messages/2025/08/MSG_20250820_1410.html (HTTP 403)
- https://registry.opendata.aws/noaa-nesdis-n20-pds/ (404); bucket names from search results only
- https://docs.satdump.org/pipelines.html (404 on my curl); I could not list SatDump's supported pipelines or projection options
- GitHub API for SatDump contents (rate-limited)
- FengYun-3, NOAA-20/21 HRD, GOES/Elektro/GK-2A LRIT/HRIT current status
- sat.fg8oj and community HRPT networks
- GIBS usage terms; EUMETSAT Data Store API pages; RainViewer "API Transition Summary"
- Page https://www.rtl-sdr.com/ posts quoted via fetch summary only (marked [S])

## Open questions for the owner
1. Is v1 Meteor LRPT only, and are you willing to accept that crowd imagery is sparse (a handful of stations)?
2. Will you ask station owners to opt in to upload georeferenced products, or only reuse what SatNOGS already stores?
3. Is the project commercial in any way? That decides whether RainViewer is usable and affects the GPL-3.0 choice for any SatDump-derived code.
4. Do you want to run your own receiving nodes (a few V-dipole + RTL-SDR sites) to guarantee coverage?
5. Is a 1.7 GHz (HRPT/AHRPT) mode a goal, given about 11 stations can receive it?

## Risks / blockers
- Legal: image artifacts on SatNOGS are community data; the licence terms for reuse were not checked [?]. SatDump is GPL-3.0 (copyleft if linked). RainViewer is personal/educational only. EUMETSAT "Recommended" data needs a licence.
- Technical: no georeferencing in SatNOGS artifacts; blank "good" observations; SatNOGS 429 rate limits; TLE and node clock errors; Meteor-M N2-3 X-band failure and N2-4 glitch reports mean either satellite could drop out; LRPT on 137 MHz is a single-vendor-satellite dependency after NOAA's retirement.
- Community: Meteor transmissions can be switched off by Roscosmos without notice; NOAA APT/HRPT left "enabled but not operational" can vanish at any time.
