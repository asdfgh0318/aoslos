# 06 - Special satellites and further modules (state: 2026-12-22)

Evidence prefix: `research/evidence/06-special-satellites-modules-` (abbreviated `ev:` below).
Tags: [V] seen at the source today, [S] secondary / memory-grade source, [?] not confirmed.

## 1. How "alive" was checked (and what failed)

- SatNOGS DB `https://db.satnogs.org/api/satellites/?format=json` returned 2900 satellites: 1710 "in orbit", 1146 "re-entered", 43 "future", 1 "launch failed". Its `reception_status` field is "Unknown" for 2884 of 2900 (15 Verified, 1 Partially Verified) [V] (ev:satnogs-db-counts.txt). The DB's own verification flag is therefore useless for ranking; the app has to compute its own "receivable now" score.
- A DB status of "in orbit" is not proof of a live signal. The best open proof I found is the **time of the newest decoded frame** in the SatNOGS dashboard database. `https://dashboard.satnogs.org/api/datasources/proxy/1/query?db=satnogs_db&q=SELECT * FROM "<NORAD>" ORDER BY time DESC LIMIT 1` answered anonymously, with no key [V]. 278 NORAD measurements exist, 97 of them for in-orbit satellites (ev:dashboard-influx-last-frame-per-norad.txt). The "last frame" column below comes from this. It is an undocumented Grafana proxy, so it may be closed to anonymous users at any time (see Risks).
- The Grafana search `https://dashboard.satnogs.org/api/search?type=dash-db` lists 163 dashboards [V] (ev:dashboard-search.json).
- **Could not use:** per-satellite observation counts from `network.satnogs.org/api/observations/`. The `satellite__norad_cat_id` filter was silently ignored (every call returned the same 25 rows), and after about 10 calls the anonymous IP was throttled for about 1 hour [V] (ev:network-api-throttle.txt). The app needs an API token and a local cache, and must not call this API live per page view.
- Decoder column: "GR" = listed by NORAD id in gr-satellites "Supported satellites" (410 NORAD entries) [V] (ev:gr-satellites-supported.txt, https://gr-satellites.readthedocs.io/en/latest/supported_satellites.html). "KSY" = a file exists in satnogs-decoders `ksy/` (175 files) [V] (ev:satnogs-decoders-ksy-list.txt, https://gitlab.com/librespacefoundation/satnogs/satnogs-decoders). A "-" in GR can mean "listed under another id/name", so it is a lower bound.
- Frequencies and modes come from the SatNOGS DB transmitters API (5224 entries, 2924 alive+active) [V]. The "why interesting" lines come from the DB transmitter descriptions plus my own knowledge. The latter are [S]/[?] where marked.

## 2. Candidate table (33 objects, all "in orbit" in the DB today)

"Last frame" = newest decoded frame on the dashboard, 2026-12-22 unless a date is given. "none" = no measurement in the dashboard DB.

### 2a. Images, SSTV and voice from space

| NORAD | Object | Downlink / mode (DB) | GR / KSY | Last frame | Why interesting |
|---|---|---|---|---|---|
| 25544 | ISS | 437.800 SSTV (Mode U, Robot-36 at 437.550), 145.800 SSTV "Mode V Imaging", 145.825 APRS AFSK1200, 437.800 FSK9600 IORS TLM, 437.800 FM repeater, 2395 HamTV DVB-S2 | - / KSY iss | 16:43Z | The only crewed station. Earth images by SSTV, a voice repeater and APRS in one object, 41 transmitters listed. SSTV only runs during ARISS events (schedule not retrieved, [?]). |
| 59112 | SONATE-2 | 145.880 SSTV Martin M1, 437.025 GMSK9k6, 145.825 APRS digipeater, 145.840 CW, 2267.7 S-band QPSK | GR / - | 17:43Z | Student satellite that downlinks images by SSTV and carries a digipeater and a tic-tac-toe dashboard (Grafana lists "SONATE-2: Tic-tac-toe") [V]. |
| 67291 | QMR-KWT 2 | 436.950 SSTV, GMSK telemetry, FM transponder | GR lists "QMR-KWT" (first unit) / - | 18:34Z | Newest SSTV-capable CubeSat in the DB. |
| 68446 | HADES-SA | 436.875 SSDV (JPEG over FSK) 800 bps, telemetry, Codec2 | - / - | none | Open image downlink in the SSDV format used by balloon projects; the same decoding code could cover balloons. |
| 61749 | Vizard-ion | 436.870 GFSK9k6 (Geoscan framing), 10475 MHz DVB-S2 | GR / - | 2025-06-18 (stale) | X-band video downlink is out of reach for amateurs. UHF telemetry has not been decoded on the dashboard for about 18 months (newest frame 2025-06-18) (corrected by fact-check 2026-12-22: https://dashboard.satnogs.org/api/datasources/proxy/1/query?db=satnogs_db&q=SELECT * FROM "61749" ORDER BY time DESC LIMIT 1). |
| 64880 | Geoscan-1 (6 sister craft 64879-64893) | 435.970 GFSK9k6 beacon + ham payload | GR / KSY geoscan | 2025-08-19 (stale) | Series of 6 identical craft, a good test of a "constellation" view. Stale on the dashboard. |
| 43678 | DIWATA-2 | 145.900 FM voice, 145.900 CW beacon | - / - | none | A Philippine Earth-observation satellite with an amateur FM voice mode. |

### 2b. Amateur transponders, digipeaters, repeaters

| NORAD | Object | Downlink / mode | GR / KSY | Last frame | Why interesting |
|---|---|---|---|---|---|
| 39444 | FUNcube-1 (AO-73) | 145.950 USB linear, 145.935 BPSK1200 | GR / - | none | Education-grade satellite built for school use. |
| 43803 | JY1Sat | 145.840 BPSK1200, 145.855 CW/SSB transponder | GR / - | none | Jordan's first satellite; a linear transponder. |
| 7530 | OSCAR 7 | CW beacons at 29.502, 145.9775, 435.100, 2304.1; V/A and U/V linear | - / - | none | Oldest active amateur satellite in the DB, so the beacons are CW-only. [?] launch year not checked. |
| 43017 / 43770 | Fox-1B (AO-91) / Fox-1C (AO-95) | 145.960 FM voice, DUV 200 bps; 145.920 DUV + AFSK9k6 | - / KSY fox | 06:05Z / 09:03Z | The AMSAT FM voice satellites. Telemetry is decoded on the dashboard ("AMSAT FOX Telemetry"). |
| 44909 | DOSAAF-85 (RS-44) | 435.605 CW beacon, 435.610 USB transponder, 435.660 BPSK19200 audio | - / - | none | High-orbit linear transponder with long passes, so easy to hear. |
| 44881 | CAS-6 (TO-108) | 145.915 linear, 145.890 GMSK4k8, 145.910 CW | GR / - | none | Chinese amateur linear transponder plus telemetry. |
| 50466 | XW-3 (CAS-9) | 435.575 CW, 435.725 GMSK4k8, 435.180 BPSK19200 audio | GR / KSY cas9 | 2022-12-20 (stale) | Telemetry file exists but nothing has been decoded to the dashboard for 4 years. |
| 40908 | LilacSat-2 | 144.390 APRS digipeater, 437.200 CW/BPSK9k6, 437.225 GFSK4k8 | GR / - | none | Has an FM-to-image downlink [?] (from memory, not checked). |
| 27607 | SaudiSat 1C (SO-50) | 436.795 FM voice (CTCSS 67 Hz), 149.025 FM TLM | - / - | none | Classic FM-voice pass for a handheld radio. |
| 53106 | GreenCube (IO-117) | 435.310 FSK AX.100 Mode 5 digipeater, 300/1200 bps | GR / KSY greencube | 2025-01-03 (stale) | Digipeater in a high orbit [?]. Telemetry is not on the dashboard. The DB lists ESA as operator [V]. |
| 62391 | LASARsat | 436.925 CW, GFSK9k6 AX.25, digipeater | - / KSY lasarsat | 18:47Z | Active digipeater with fresh decoded telemetry. |
| 101101 | UNNE-1B | 436.888 CW, BPSK200 TLM, FM repeater, AFSK1200 repeater | - / - | 09:36Z | Spanish amateur CubeSat, fresh data. |
| 101102 | HADES-L | 436.665 FSK800 TLM, FM voice repeater | - / KSY hades* | none | Sister of HADES-SA. |

### 2c. LoRa and IoT

| NORAD | Object | Downlink / mode | GR / KSY | Last frame | Why interesting |
|---|---|---|---|---|---|
| 46494 | NORBI | 436.703 LoRa (250 kHz), 436.700 GFSK9k6 | GR / - | none | LoRa from space, receivable with a cheap LoRa chip. |
| 62676 and ~10 more | FOSSASAT-2E19 ... 2E27 | 401.700 LoRa | - / - | none | Many identical LoRa craft; the DB lists 2E18-2E22, 2E25-2E27. This needs a LoRa demodulator (e.g. SX127x) and not an SDR. |
| 57792-57795 | Tianqi-21..24 | 400.450 LoRa 500 kHz | - / - | none | Commercial LoRa IoT constellation. It is not a ham signal, so using the data is a legal question [?]. |
| 98485 | ETRISat | 916.000 LoRa | - / - | none | LoRa in the 900 MHz band, so it needs a different filter and antenna from the UHF 70 cm setup. |

### 2d. Science, radiation, space weather, tracking

| NORAD | Object | Downlink / mode | GR / KSY | Last frame | Why interesting |
|---|---|---|---|---|---|
| 60237 | GRBBeta (SK) | 145.935 / 436.785 GFSK9k6, 2405 FSK100k, CW, digipeaters | GR / KSY grbbeta | 18:57Z (freshest on the whole dashboard) | Slovak gamma-ray-burst detector satellite [S: name and my memory]. The predecessor GRBAlpha re-entered 2025-06-09 per the DB [V]. A good "space science" demo. |
| 66778 | Foresail-1p (FI) | 437.125 GMSK9k6 Skylink, digipeater | - (GR lists FORESAIL-1) / KSY foresail1p | 10:31Z | Finnish radiation / plasma-brake mission [?] (my memory, payload not checked). |
| 63251 | UVSQ-SAT-NG | 401.850 BPSK9k6, 2208 S-band | - / - | none | Successor to UVSQ-SAT, which re-entered 2024-10-27 [V]. A Earth-radiation budget mission [?]. |
| 101093 | NIS-PQ (KZ) | 435.240 FSK QUBIK 9600, CCSDS | - / KSY qubik | 17:21Z | A PocketQube. The "QUBIK" decoder family fits it. |
| 43784 | SNUGLITE (KR) | 437.275 GMSK9k6 | GR / KSY | 18:24Z | Korean CubeSat. SNUGLITE-III (3 craft) follows. |
| 43804 | Suomi 100 (FI) | 437.775 MSK AX.100 Mode 5 | GR / - | none | Finnish "Earth imaging" 1U [?]. |
| 55015 | Birkeland (NL/NO) | 401.5 FM TLM, S-band 2206.5 BPSK 128 kbps | - / - | none | Very likely a Norwegian science mission [?]. |
| 42828 | NORSAT-2 (CA/NO) | 161.7875 GMSK9k6 (VDES) | - / - | none | VDES is the next-generation AIS. This is the only in-orbit VDES downlink I found in the DB [V as an entry; decodability unknown, [?]]. |
| 40054 / 57176 | AISat / SITRO-AIS-5 | not checked | - / KSY aisat | 2026-12-19 / 04:47Z | Their dashboard data is the satellite's own health, **not** ship AIS messages. [V as a dashboard entry]. |

### 2e. Polish and Central-European objects

| NORAD | Object | Downlink | Status / remark |
|---|---|---|---|
| 39431, 40119 | BRITE-PL Lem, BRITE-PL 2 (Heweliusz) | 437.365 FM + 2234.4 S-band; 2234.4 BPSK | In orbit per the DB [V]. UHF FM listed for Lem only. No decoder in GR or KSY under these ids [V]. |
| 98473-98475 | PIAST-S1, S2, M | 2273-2287 MHz FM (S-band only) | In orbit per the DB. S-band, so there is no UHF/VHF signal for the nodes. Military program [S]. |
| 98513 | PW-6U | 401.100 FM, 2265.5 S-band | In orbit per the DB. The DB gives no country; Polish origin only inferred from the name [?]. |
| 68497, 68995 | ICEYE-X75, X78 (country PL in the DB) | S-band 2263.5-2269.7 | Commercial SAR; only the health downlink is receivable. [V as DB entries]. |
| 60237 | GRBBeta (SK) | see 2d | The best Central-European target. |
| 53108 | TRISAT-R (SI) | 435.6125 GFSK1k TLM | GR yes. |
| 57175 | CubeBel-2 (BY) | not checked | Dashboard 17:50Z, KSY cubebel2. |
| gone | PW-Sat2 (2021-02-24), SkCUBE (2023-11-20), VZLUSAT-2 (2025-11-30), Intuition-1 (2026-03-23), EagleEye (2026-09-23), KrakSat (2022-01-17) | | Re-entered per the DB [V]. Do not list these as active. Nationality of Intuition-1 and EagleEye is from memory [S]. |

Weather satellites (APT/LRPT/HRPT) are covered in another report. For the module list, the live ones in the DB are NOAA 15/18/19 (APT 137.35 and HRPT 1698-1707), Meteor-M2-3 and M2-4 (LRPT 137.9) and the FengYun series [V as DB entries].

## 3. Open signals a node could add with the same hardware

| Signal | Open network / API (checked today) | Legal note |
|---|---|---|
| ADS-B 1090 MHz | adsb.lol: free API, `https://api.adsb.lol/v2/point/52/21/100` returned live aircraft, data under ODbL 1.0 [V] (ev: none; page https://www.adsb.lol/docs/open-data/api/). OpenSky `states/all` answered anonymously [V]. airplanes.live answered HTTP 403 "Missing or invalid API key" [V]. | Broadcast, unencrypted; receiving is generally unproblematic [?]. Check each API's terms before redistributing. |
| AIS 161.975 / 162.025 MHz | aisstream.io **closes 31 Dec 2026**, with no new keys [V] (ev:aisstream-closing.txt). AISHub gives an API key only to stations that share data [V, same page]. | Broadcast; receiving is common practice [?]. Sharing to AISHub is a licence decision. |
| APRS terrestrial 144.800 (EU) | APRS-IS network exists (https://www.aprs-is.net/ loaded [V]). The aprs.fi API page was not retrievable (HTTP 000) [?]. | Receive-only is fine. Transmit needs a licence. |
| Radiosondes 400-406 MHz | SondeHub `GET https://api.v2.sondehub.org/sondes?duration=1h` returned **524 sondes** [V] (re-check 2026-12-22 returned 520; the count is live and drifts, not a defect) (corrected by fact-check 2026-12-22: https://api.v2.sondehub.org/sondes?duration=1h) (ev:sondehub-count.txt). Wiki says "Do not regularly poll this endpoint ... Poll once, then use the MQTT feed" [V] (ev:sondehub-api-wiki.txt). Receiver software is radiosonde_auto_rx. | Open data, receive only. Best value on this list. |
| NOAA Weather Radio 162.4-162.55 | weather.gov page not retrievable (HTTP 000) [?]. | US only; no value in Poland [S]. |
| Iridium (1.62 GHz) | gr-iridium and iridium-toolkit exist [V] (ev:readmes-iridium-jaero.txt). | Decoding private traffic is illegal in many countries [?]; take legal advice. Show only burst counts and positions, never message content. |
| Inmarsat STD-C / AERO | JAERO decodes SatCom ACARS at about 1.5 GHz with an RTL-SDR [V] (same ev file). | Same caution as Iridium [?]. Needs an L-band patch antenna. |
| Meteor scatter (GRAVES, BRAMS) | BRAMS (Belgian network) site loads [V]. GRAVES frequency 143.050 MHz is from memory [?]. API/data licence not checked. | Receive only. |
| Starlink / OneWeb Ku beacons | Not fetched [?]. | Needs a Ku LNB, so not "the same hardware". |
| GNSS interference | gpsjam.org derives its map from airplanes.live and ADS-B Exchange aircraft reports, not from receivers [V] (ev:gpsjam-about.txt). No official API found [?]. | Free to view. Its creator's terms for reuse were not checked. |

## 4. Module ideas ranked (value / effort)

| Rank | Module | Value | Effort | Note |
|---|---|---|---|---|
| 1 | Pass predictor + "what can I hear now" at a chosen place, with alerts | High | Low | TLEs and transmitters are open (DB API). Filter by what the user's radio can receive. |
| 2 | **Receivable-now index** per satellite (DB status + last decoded frame age + transmitter alive flag) | High | Low | Fixes the 2884-of-2900 "Unknown" problem and the stale entries above (XW-3, GreenCube, Geoscan). |
| 3 | Telemetry health pages per satellite | High | Medium | Read from the dashboard DB or satnogs-decoders. 97 in-orbit satellites have data today. |
| 4 | Network coverage / gap map to place new stations | High | Medium | `network.satnogs.org/api/stations/` stayed available when observations were throttled [V]. |
| 5 | Radiosonde and ADS-B layers | Medium | Low | Open APIs above. SondeHub 524 live sondes. |
| 6 | Education mode (ISS SSTV event schedule, FM voice passes, CubeSatSim) | Medium | Low | CubeSatSim is in the dashboard DB (last frame 16:44Z) as a simulator [V]. |
| 7 | Space-weather effect overlays | Medium | Medium | Needs a separate NOAA SWPC source; not checked [?]. |
| 8 | Telemetry anomaly detection | Medium | High | Needs per-satellite history. |
| 9 | New-object identification (IDing) | Medium | High | Not checked [?]. |
| 10 | ML signal identification on waterfalls | Medium | High | Needs labelled data. |

**Build first (5):** 1 pass predictor + alerts, 2 receivable-now index, 3 telemetry health pages (start with GRBBeta, LASARsat, UNNE-1B, NIS-PQ, SNUGLITE, Foresail-1p, which have fresh data), 4 coverage/gap map, 5 SondeHub layer. They need only open public data, no node owner consent, and they make the globe useful before the live-listening feature exists.

## Could not retrieve

- Per-satellite observation counts, `https://network.satnogs.org/api/observations/` (throttled, filter ignored).
- ARISS SSTV schedule, https://ariss-sstv.blogspot.com/ (empty page).
- https://aprs.fi/page/api, https://www.weather.gov/nwr/, https://www.sondehub.org/, https://www.aishub.net/ (HTTP 000).
- gr-satellites file list via the GitHub API (rate limited); I used the docs page instead.
- Payload purposes of most CubeSats (not read from mission pages).

## Open questions for the owner

1. Should "alive" mean "decoded a frame in the last 24 h" or "last 7 days"? It changes the table size a lot.
2. Do node owners get any say over which satellites their node shows or serves?
3. Is ISS SSTV and amateur voice only, or also the commercial LoRa IoT constellations (Tianqi)?
4. May the app show Iridium or Inmarsat burst statistics at all?
5. Which country/regions come first (Poland and Central Europe)?

## Risks / blockers

- The anonymous dashboard database proxy is not a documented API; if LSF closes it, the freshness check breaks. Ask LSF for a supported route.
- The SatNOGS network API throttles anonymous clients to roughly 10 calls, then about 1 hour. A token and a cache are required.
- Stale DB entries (satellites listed as active that are silent or decayed) will erode trust; the receivable-now index must be shown prominently.
- Legal: satellite-signal decoding of private traffic (Iridium, Inmarsat, commercial IoT) is not cleared; no lawyer consulted. aisstream.io shuts down on 31 Dec 2026, so no AIS feed should depend on it.
- Community: gr-satellites and satnogs-decoders are volunteer projects; new modules for HADES-SA, NORBI-LoRa, FOSSASAT and Tianqi do not exist under their NORAD ids today.
