# Aoslos

**Open it: https://asdfgh0318.github.io/aoslos/**

![Aoslos in Listen mode: messages from satellites on the right, the satellites and the stations that heard them on the globe](docs/screenshot.jpg)

> **Working draft, 24 Dec 2026.** Where this file and `research/` disagree, `research/` governs. The name comes from AOS/LOS, acquisition and loss of signal: the moments a satellite rises above and sets below a station's horizon. (Local folder and early notes still say "OpenSpace", the first working name.)

## The main idea

Volunteers around the world run radio ground stations (about 300 online at any moment, several thousand registered), and well over a thousand satellites transmit signals anyone may receive. Together they form a **grid**: an open communications and data constellation that nobody owns and anybody can join. Today that grid is hard to see and hard to use unless you are a radio amateur.

This project makes the grid visible and usable for everyone, for free: one globe in the browser that shows what is in orbit, who on the ground can hear it, what it is sending, and lets you look and listen yourself. Open source, community run, built on top of existing open networks and not as a replacement for them.

## What it is for: six questions

The page answers one question at a time. Each mode says what it is for and what to do next, and shows only its own things.

| Mode | Question |
|---|---|
| **Listen** | What are satellites saying? |
| **My sky** | What can I hear from here? |
| **Satellites** | What is up there, and what does it send? |
| **Pictures** | What do satellites see? |
| **Traffic** | Who is moving down here? |
| **Network** | Who is listening, and where is a station missing? |

## What we have caught so far

From recordings of 22 and 23 December 2026, read by our own software, as first seen on 24 December:

- **People talking through a satellite.** Several amateurs in contact through SO-50 on 23 December, with "73" (best regards) and "Merry Christmas". Two stations recorded the same contact and our transcripts agree in places. Many words are wrong.
- **LASARsat** (Czech) in Morse: `DE OK0LSR = 73 FROM LASARSAT`.
- **KKS-1** (Japanese), badly garbled but readable: "HELLO THIS IS KKS-1".
- **KOSEN-1, SEEDS II, CUTE-1.7, XI-IV and XI-V**: names, callsigns and rows of sensor values in Morse. XI-IV was launched in 2003 and still sends its web address.
- **SATURN and LAPAN-A2**: telemetry and status in data packets.
- **Meteor-M weather pictures** from volunteers' antennas, placed on the globe.
- Calls for help: none.

## Concepts

| Term | Meaning |
|---|---|
| **Ground node / station** | A volunteer's receiver (antenna + software-defined radio + small computer) that records satellite passes. |
| **SatNOGS** | The largest open network of such stations, run by the Libre Space Foundation. It has a station network (who heard what) and a database (which satellite transmits on which frequency, in which mode). Our main data source. |
| **Pass** | The few minutes a satellite is above a station's horizon. Outside a pass the station cannot hear it. |
| **Transmitter / mode** | One signal a satellite sends: FM voice, CW (Morse) beacon, BPSK/FSK/GMSK telemetry, LoRa, SSTV pictures, and so on. The mode tells us what kind of data we can show. |
| **Telemetry** | Health and sensor values a satellite broadcasts; decodable into named fields for many CubeSats. |
| **APT / LRPT / HRPT** | Weather-satellite image downlinks (low to high resolution) that a station can turn into pictures of the clouds below it. |
| **Repeater / digipeater** | A satellite that re-sends what people transmit to it (voice or short text packets, e.g. APRS via the ISS), so everyone under it can hear the message. |
| **Meshtastic** | An off-grid LoRa mesh radio network; a possible way to move small messages to and from a node where there is no internet. |
| **TinyGS** | A second open ground-station network, for LoRa satellites. |

## What we are building

1. **Globe + catalogue (first version).** 3D Earth with every SatNOGS station and every tracked satellite moving in real time. Click a satellite: its transmitters, modes and latest received data. Click a station: what it can hear now and next.
2. **Live listening.** Where a station owner agrees, hear VHF/UHF from that region in the browser. We start with stations and web receivers that are already publicly available.
3. **Weather overlay.** Official open imagery as the base, plus images received by nodes placed where they were taken. In practice this means Meteor-M LRPT today: the NOAA APT satellites were retired in 2025 and very few stations can receive HRPT.
4. **Communications.** When someone talks through a satellite that relays it and any ground station picks it up, it appears on the globe: speech transcribed by a small speech model, Morse decoded, text packets parsed. A possible call for help ("mayday", SOS) through a small satellite is flagged at the top with the audio link. The app detects such activity by itself and raises an event (who is being relayed by which satellite, over which station, voice or Morse or data). This has to be live: heard and transcribed within seconds while the pass is happening, from live receivers and from stations whose owners opt in (SatNOGS recordings, which arrive minutes later, are the archive). Detection is by machine and can be wrong; the app is not an emergency service and does not publish distress-beacon identities or positions.
5. **More modules.** Telemetry dashboards, "what can I hear from here now", network coverage gaps, interesting CubeSats with special sensors. Candidates are being researched.

**One rule for all of it:** the app interprets every kind of data it can receive, itself: sound becomes text, Morse becomes letters, telemetry becomes named values, image downlinks become pictures on the map, navigation signals become tracks. Nobody should need separate decoding software.

## Why

- **Access.** Space technology is mostly closed and expensive. The signals overhead are not. A person with a browser should be able to use them.
- **Resilience.** A grid of independent volunteer stations and open satellites keeps working when central services do not.
- **Community.** Every new station improves coverage for everyone; a clear map of the gaps shows where the next one helps most.

## Status

- Research done and fact-checked: start with `research/00-synthesis.md`, details in `research/01`-`07`, raw evidence in `research/evidence/`. Claims are tagged verified, secondary or unconfirmed.
- Related work: `confinia/overwatch` (AGPL) already shows 23 decodable satellites and their receiving stations on a globe. We add the full catalogue, live listening, weather and messages, and want to cooperate, not compete.
- Public since 24 December 2026, refreshed from a laptop when it is on mains power: the globe and catalogue, orbits, footprints, passes for any clicked point, recent receptions, three map layers, public web receivers (WebSDR, OpenWebRX, KiwiSDR).
- Built on 23 Dec 2026, each with tests and a document that says how well it works:

| Part | State | Document |
|---|---|---|
| Communications feed | real events from SatNOGS recordings of the last days, minutes to hours after the pass. The public page shows what people said for 7 days, marked as uncertain; the repository never holds it | `docs/pipeline.md`, `docs/comms-page.md` |
| Morse | good on strong beacons: 6 of 8 real satellite recordings confirmed | `docs/morse.md` |
| Speech | Cohere Transcribe 2.0 Nano, runs locally; partly wrong on real satellite audio, always marked uncertain | `docs/speech.md` |
| Activity detector | finds and classifies transmissions, also live | `docs/activity.md` |
| Packets, callsigns, calls for help | text packets parsed; help phrases in several languages, tested on phrases, never on a real call | `docs/packets.md` |
| Live server | works on replayed recordings; **no live radio is connected yet** | `docs/live.md` |
| Station agent | tunes an RTL-SDR, corrects Doppler, sends the audio; a simulated SO-50 pass came back as text 5 to 9 s later. **Not tried on a real radio** | `docs/node-agent.md`, `node/` |
| Telemetry | named values for 7 of 30 satellites tried | `docs/telemetry.md` |
| Pictures | Meteor-M images placed on the globe, about 10 to 40 km off; SSTV decoder tested on synthetic audio | `docs/images.md` |
| Radiosondes, aircraft, Baltic ships | snapshots from open feeds | `docs/nav.md` |
| Ships and aircraft against satellite images | five archived scenes; does the broadcast position match what the satellite saw | `docs/shadow.md` |
| Coverage gaps | where a new station would help most (a model) | `docs/gapmap.md` |
| Meshtastic | message bridge tested without a radio; the map shows only nodes whose owners ask | `docs/mesh.md` |
| Interpreters | what we can read per satellite, and the gaps: 13% of active transmitters have an interpreter | `docs/interpreters.md` |

- The public page leaves out the list of web receivers, because its source states no terms of reuse.
- What needs a person: listen to the voice recordings and correct the transcripts, and ask the owners of live receivers. `PLAN.md` is the work queue.
- Open decisions are listed at the end of the synthesis. The original brief is in `1.md`.

## Run it

```
python3 ingest/snapshot.py          # 4 requests to SatNOGS, at most once an hour; writes web/data/snapshot.json
cd web && python3 -m http.server 8765
```

Open `http://127.0.0.1:8765`. The page reads only the snapshot, so visitors never query SatNOGS. Optional extras: `ingest/receivers.py` (web receivers), `ingest/nav.py` (radiosondes, aircraft, ships), `python3 -m comms.pipeline` (communications feed; needs the recordings and the environments named in the documents). It draws every in-orbit satellite that has orbit data in SatNOGS DB and every registered station. Click a satellite for its transmitters, live position, footprint and the stations that have it in view; click a station for its antennas, what it could hear right now and its passes for the next 2 hours; click anywhere on the Earth for the same from that point. Links can be shared: `#sat=25544`, `#station=2`, `#at=52.23,21.01`.

"What it could hear" is geometry plus the antenna's frequency range. It is not proof of reception: the catalogue's "active" flag is often stale.

## Tests

`tests/run.sh` runs everything (about half an hour), `tests/run.sh morse page` only matching parts. See `tests/README.md`.

## Licence and credits

Code: AGPL-3.0 (`LICENSE`). Data keeps the licence of its source:

- Satellites, transmitters, orbits, stations, observations, recordings and what is derived from them (`comms`, `telemetry`, `images` files): SatNOGS DB and Network, Libre Space Foundation and the station owners, CC BY-SA 4.0. Telemetry is decoded with satnogs-decoders (AGPL-3.0).
- Radiosondes: SondeHub and its volunteer stations, CC BY-SA 2.0. Aircraft: adsb.lol, ODbL 1.0. Ships: Fintraffic / digitraffic.fi, CC BY 4.0, filtered and reduced.
- Radar and AIS check: contains modified Copernicus Sentinel data 2025 and 2026; data from the Danish Maritime Authority, used in accordance with the conditions for the use of Danish public data; adsb.lol (ODbL); fixed structures and coastline © OpenStreetMap contributors (ODbL).
- Maps: Sentinel-2 cloudless 2016 by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2016), CC BY 4.0; Natural Earth, public domain. We acknowledge the use of imagery provided by services from NASA's Global Imagery Browse Services (GIBS), part of NASA's Earth Science Data and Information System (ESDIS).
- Libraries: CesiumJS (Apache-2.0), satellite.js (MIT).

## People

Adam (asdfgh0318) and Maksym (dontriskit).
