# Ships: radar and AIS check (module `shadow`)

Status: works on real archived scenes. Detecting ships that go silent over time is designed below but not built, because it needs AIS history that nobody has recorded yet.

"Shadowcut" in `PLAN.md` is the owner's private project `gnss-spoof-check` (confirmed by the owner on 23 Dec 2026). It compares the positions that ships and aircraft broadcast with where satellite images show them.

## What is built

| File | Content |
|---|---|
| `web/modules/shadow.js` | Layer "Ships: radar and AIS check (archive)", off by default; panels for the list, a scene and a single target |
| `web/data/shadow.json` | Results of five real scenes. No ship names, MMSI numbers or aircraft addresses. This is not anonymity: with time and position, a ship can be looked up again in the public Danish archive |
| `tools/import_spoofcheck.py` | Makes that file from the GeoJSON export of `gnss-spoof-check` and drops all identities |
| `tools/ais_gaps.js` | The gap rules and geometry described below. Not used by the page until there is AIS history |
| `tests/shadow/` | Tests of the gap maths (on an invented fixture that the page never loads) and of the page |

Results shown, exported by `gnss-spoof-check` at version `e52689d`:

| Scene | Agree (before the corrections) | Radar only (before) | Broadcast, not seen | Typical difference | Smallest false shift found in 90% of tests |
|---|---|---|---|---|---|
| Sentinel-1, 21 Feb 2025 05:24 UTC, Kattegat | 26 | 1 (10) | 3 | 121 m | 1 km |
| Sentinel-1, 21 Feb 2025 05:25 UTC, Fehmarn | 33 (41) | 1 (20) | 6 | 163 m | 5 km |
| Sentinel-1, 21 Feb 2025 16:37 UTC, east of Bornholm | 5 | 2 (4) | 0 | 214 m | 2 km |
| Sentinel-2, 21 Apr 2026 09:55 UTC, Baltic west of Latvia, aircraft | 2 | 0 | 0 | too few | not tested |
| Sentinel-2, 16 Jul 2026 09:36 UTC, eastern Poland, aircraft | 1 | 0 | 2 | too few | not tested |

No spoofing was found in these scenes. One aircraft in the April scene was flagged at 810 m, but the offset lies exactly along its track, so the source marks it as a likely timing error of about 5 s; the page says the same.

**What the difference means for ships.** Radar draws a moving ship beside its true place. The difference is given after correcting for that, so it is smaller than the distance between the two positions in the file (median about 289 m against 121 m for Kattegat). Up to 800 m counts as agreement.

 "Radar only" does not mean a hidden ship: it can be a small boat, a ship the archive did not hear, a structure or a false echo.

**Corrections made at import** (`tools/import_spoofcheck.py`). The source counts 34 radar-only echoes; 4 remain.

1. **Land.** The source masks land with Natural Earth 1:10 million, which lacks the island of Fehmarn and draws the coast of Lolland too coarsely. Checked
   against the OpenStreetMap coastline, most radar-only echoes of the Fehmarn scene lie on land or at the shore. Unmatched echoes on land or
   within 200 m of it are left out. So are 8 echoes counted as agreeing with a ship although they lie about 400 m inland at the port of Rødby:
   most likely buildings that happened to be within the 800 m gate of a ship in port.
2. **Split echoes.** One big ship often gives several echoes, 54 to 208 m apart and often with the same measured length. Echoes within 250 m of a
   matched ship or of each other are merged. Two ships that close together would be merged too.
3. **Length.** The source measures length in a window of 61 pixels of 10 m, so 600 m or more only means that the window was full. Such lengths are
   left out. Both remaining echoes east of Bornholm are of this kind, so they may not be ships at all.

The 200, 100 and 250 m limits are our choice. All three points should be fixed in `gnss-spoof-check` itself. The rates of the false-shift tests in the
last column come from the source and were not recomputed after the corrections.

The source project has four more aircraft tiles from 1 July 2025, but their broadcast data came from ADS-B Exchange, whose terms forbid passing it on, so its export leaves them out. The AIS comes from the Danish Maritime Authority; the credits required by each source are shown in the scene panel.

## Run and test

```
python3 tools/import_spoofcheck.py EXPORT_DIR        # only when gnss-spoof-check has new results
node --test tests/shadow/maths.test.js
python3 -m unittest tests/shadow/test_import.py
NODE_PATH=<folder with puppeteer-core> node tests/shadow/page.test.js    # page served on 127.0.0.1:8765
```

Results on 23 Dec 2026: maths 8 of 8 passed; import 5 of 5; page, all checks passed (no identities in the file, loads on demand, scene panel, click on an echo, hides without page errors, escaping of hostile text).

## Method

### 1. Finding gaps

Global Fishing Watch (GFW) keeps a gap as probably deliberate only if all four rules hold (S1):

| Rule | Reason |
|---|---|
| 12 hours or longer | Satellite coverage varies through the day |
| Starts 50 nautical miles or more from shore | "Gap events less than 50 nautical miles from shore are unreliable due to differences in satellite and terrestrial AIS." |
| More than 10 positions a day are normally received there | Poor reception looks like silence |
| At least 14 satellite positions in the 12 hours before | The ship was being heard well |

The paper behind it reports "a false-positive rate of 3.72% and a precision of 0.86" (S2), so about 1 in 7 flagged gaps was wrong. That was measured on **fishing vessels**. How it performs on tankers is unknown. The same paper says "intentional disabling of AIS may signal both legal and illegal activities".

**Consequence:** these rules exclude the Baltic coast and most port approaches. Near shore, a different test is needed: a dense network of coast receivers, and a comparison with neighbouring ships heard by the same receiver at the same time. That test is not designed or validated here.

### 2. Radar without a broadcast

Sentinel-1 radar works at night and through cloud. GFW matched it with AIS worldwide and found that "72-76% of the world's industrial fishing vessels are not publicly tracked", and "21-30% of transport and energy vessel activity is missing from public tracking systems" (S3). Limits:

- Detection is above 70% for 25 m vessels and above 90% for 50 m and larger (S3); "we miss most vessels under 15 m in length" (S4).
- "Sentinel-1 SAR data does not sample most of the open ocean" (S4), while the gap rules only work far from shore. The two methods overlap in a limited belt.
- Radar gives a position and an approximate length, not an identity. Several ships may fit one echo.

### 3. Sanctions lists

Match on the **IMO number only**, never on name. AIS position messages carry the MMSI, so the IMO number has to come from the ship's own static AIS message, which the crew enters and can falsify. Store the list, its date and the entry reference with each match.

### 4. False positions

Ships can also broadcast false positions while appearing never to go silent. Checks for impossible speed, or for a radar image with no ship at the claimed place, belong in a later step.

### 5. How satellite AIS and our ground stations fit

- **AIS satellites.** The snapshot holds 45 satellites named SITRO-AIS, and one of them has a telemetry decoder. The data seen from it was the satellite's own health, not ship messages (`research/06`). Eaglet 1 is listed with an "AIS Downlink" on 435.8 MHz (GMSK, 9600 baud). It was not checked whether this is on air or readable.
- **Legal side.** Downlinks of commercial or government operators are not meant for the public. `research/05` advises "no AIS or DSC content". This module follows that for anything we would receive ourselves.
- **Direct reception.** 17 online SatNOGS stations list an antenna covering 162 MHz. They could hear nearby ships, but only within coast range.
- **Conclusion:** the grid is not a source of ship positions today. Use data that its publisher has released under an open licence.

## Data sources and terms

Read on 23 Dec 2026. Counts are from files downloaded that day.

| Source | Gives | Terms | Fit |
|---|---|---|---|
| Digitraffic (Fintraffic, Finland) | Live AIS without a key; one request returned 981 ships, mostly 18-30° E, 58-66° N | CC BY 4.0, credit required (S5). Class A only; "All fishing vessels (vessel type 30) are filtered out" (S6) | **Best start.** History has to be recorded by us |
| Danish Maritime Authority, history | Daily AIS files for Danish waters | "free for down-load" (S7). Its access policy forbids combining data so that persons become identifiable, without a permit (S8); whether that covers the free files is unclear | Good for tests |
| BarentsWatch (Norway) | Norwegian AIS | NLOD open licence "unless API documentation specify otherwise" (S9). Access steps not tested | Candidate |
| Global Fishing Watch API | Ready-made gap events and radar detections | CC BY-NC 4.0, non-commercial only, credit required, 50,000 requests a day. Personal token that must not be visible in a web page (S10) | Good second step, from our server only. Not tested: needs an account. Not checked: whether gap events cover tankers |
| aisstream.io | Worldwide AIS | Closes on 31 Dec 2026, no new keys (S11) | Do not use |
| Sentinel-1 (Copernicus) | Radar images | "free, full and open access", with the notice "Copernicus Sentinel data [Year]" (S12) | Yes, but detection needs our own computing |
| UK Sanctions List | XML and CSV; 694 ships, 693 distinct IMO numbers | Open Government Licence v3.0 (S13) | Yes |
| US OFAC SDN list | CSV and XML; 1,556 vessels, 1,539 distinct IMO numbers | Offered for download (S14). No licence text found | Yes, after confirming terms |
| EU, Annex XLII of Regulation 833/2014 | CSV from the Danish Maritime Authority: 801 rows, 737 of them under Regulation 833/2014 | Official text on EUR-Lex could not be fetched, and no licence text was seen for the CSV | Yes, after confirming terms; the regulation itself governs |
| OpenSanctions, maritime set | Merged lists | CC BY-NC 4.0 (S15) | Easier, but non-commercial. The official lists are cleaner |

The lists differ: 305 IMO numbers are on both the UK and the US list. Entries are also removed, so every match needs a date and a daily refresh.

**An objection to know about.** The International Maritime Organization's safety committee "condemned the regrettable publication on the world-wide web, or elsewhere, of AIS data transmitted by ships" and urged governments to discourage it (S16). The statement dates from 2004. National authorities have since published AIS data under open licences, but the owner should decide knowingly.

## Design of the real version

```
AIS recorder  ->  track store  ->  gap finder  ->  list matcher  ->  human check  ->  web/data/shadow.json
Digitraffic       30 days          4 rules +       UK, US, EU        before any
                                   reception map   by IMO number     name is shown
                                        ^
                          radar matcher (GFW detections, later our own)
```

1. **Recorder.** One server connection to Digitraffic, never from visitors' browsers. Keep one position per ship every 5 minutes, delete after 30 days.
2. **Reception map.** For each 0.25° cell and hour: how many ships and positions were received. Without it, a receiver failure looks like many ships going dark, so discard gaps that start together in one area.
3. **Gap finder.** Same fields as `tests/shadow/gaps.fixture.json`: `start`, `end`, `track`, `after`, `shore_nm`, `reception_per_day`, `positions_12h_before`.
4. **List matcher.** Adds `lists[]` with list, reference, match type, listing date and check date.
5. **Radar matcher.** A detection fits a gap only if the ship could reach it from the last position and still reach the next one. `radarReachable()` in `tools/ais_gaps.js` already does this.
6. **Publication.** With a delay, an "appeal this entry" contact and a removal log. No crew, owner or person names, no yachts or small boats, no pop-up alerts.

Suggested order: record Digitraffic for two weeks and measure how often gaps occur for ordinary reasons; then test the rules on Danish history; only then consider showing real ships.

## Not done

- The radar and AIS scenes are an archive: nothing new is processed automatically.
- No sanctions data is shown or processed.
- No recorder, gap finder or reception map exists yet, only the assessment and geometry.
- The reach area ignores land and currents. Areas that contain a pole are not handled.
- No lawyer was consulted about defamation, data protection or sanctions law.

## Decisions for the owner

1. **Real ships by name?** Recommended: not in the first version. Show anonymous gaps or statistics by area first. A wrong public hint of sanctions evasion can harm people and expose the operator.
2. **Is AIS in scope at all?** `research/05` said no. Recommended: allow openly licensed published feeds, keep our own reception out.
3. **Delay.** Recommended: at least 72 hours for any real event, because live positions can put crews at risk.
4. **Non-commercial data.** GFW and OpenSanctions cannot be passed on under a fully open licence. Accept a separately labelled layer, or use only open sources?
5. **GFW account.** Someone has to register and accept the terms personally.
6. **Region.** Recommended: Gulf of Finland and northern Baltic, where the open feed is. This needs the separate near-shore test.
7. **Who checks events** before publication, and who answers complaints?

## Sources

Copies are in `data/shadow/sources/` (not in git). Quotes are verbatim, except that dashes in S3 are written as hyphens.

| | |
|---|---|
| S1, S4 | GFW, Data caveats, "AIS Off Event" and "SAR Vessel Detections": https://globalfishingwatch.org/our-apis/documentation/docs/v3/general-api-doc/data-caveats |
| S2 | Welch et al. 2022, "Hot spots of unseen fishing vessels", Science Advances, Methods and Introduction, read in the PMC full text: https://pmc.ncbi.nlm.nih.gov/articles/PMC9629714/ |
| S3 | Paolo et al. 2024, "Satellite mapping reveals extensive industrial activity at sea", Nature, abstract and main text, PDF read: https://www.nature.com/articles/s41586-023-06825-8 |
| S5, S6 | https://www.digitraffic.fi/en/terms-of-service/ and https://www.digitraffic.fi/en/marine-traffic/ais/ |
| S7, S8 | https://www.dma.dk/safety-at-sea/navigational-information/ais-data and its page "AIS data management policy" |
| S9 | https://www.barentswatch.no/en/articles/api-terms-and-conditions/ |
| S10 | https://globalfishingwatch.org/our-apis/documentation/docs/license-rate-limits |
| S11 | https://aisstream.io/ |
| S12 | https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice |
| S13 | https://www.gov.uk/government/publications/the-uk-sanctions-list |
| S14 | https://ofac.treasury.gov/sanctions-list-service |
| EU list | https://www.dma.dk/growth-and-framework-conditions/maritime-sanctions/general-information/eu-vessel-designations |
| S15 | https://www.opensanctions.org/docs/commercial/exemption/ |
| S16 | https://www.imo.org/en/OurWork/Safety/Pages/AIS.aspx |

Not retrieved: the EUR-Lex text of Regulation 833/2014 (the site returned an empty page) and any OFAC reuse terms.
