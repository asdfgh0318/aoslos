# Plan (written 22 Dec 2026, end of the first session)

Read with `research/00-synthesis.md`. This file is the work queue; the research governs facts.

## Guiding requirement (Adam, 22 Dec 2026)

The app must have **built-in interpretation of every kind of data we can receive**: sound, pictures, navigation, anything else. A visitor should never get a raw file and be told to decode it elsewhere. Every transmitter mode in the catalogue therefore maps to an interpreter, and the globe shows the interpreted result.

| Kind of signal | Interpreter to build in | Shown as |
|---|---|---|
| Voice (FM, SSB) | speech-to-text | transcript with confidence, audio link |
| Morse (CW) | Morse decoder | text, callsign, speed |
| Text packets (AX.25, APRS, LoRa) | frame parser | sender, message, position if the sender published one |
| Telemetry (BPSK, FSK, GMSK ...) | per-satellite decoders (satnogs-decoders, gr-satellites) | named values, charts, health |
| Pictures (SSTV, LRPT, HRPT, camera downlinks) | image decoders (SatDump and others) | image, placed on the ground where it was taken when possible |
| Navigation and tracking (GNSS, AIS, ADS-B, radiosondes) | position decoders or existing open feeds | tracks and points on the globe |
| Anything not yet understood | signal identification on the waterfall | "unknown signal", with what is known about it |

When choosing what to build next, prefer the interpreter that turns the most received data into something a person can read. A mode with no interpreter is shown as such, so the gaps are visible.

## Where we are

- Public repo, research done and fact-checked, globe + catalogue running locally (`README.md`, "Run it").
- In the page now: satellites and stations, transmitters per satellite, live position, orbit, footprint, stations in view; click anywhere for "what can be heard from here" with passes for the next 2 hours; station coverage circles; feed of recent good observations; three map layers (Sentinel-2, yesterday's clouds from NASA, Natural Earth); shareable links.
- Zoom bug fixed (wheel zoom crashed when a satellite dot was under the cursor).
- Not built: anything that needs a server of ours. Everything so far is a static page plus one snapshot file.

## Needed from Adam before the next session

1. **SatNOGS account and API token** (network.satnogs.org, profile page). Without it we get 60 requests an hour and are often cut off after 8-20. Put it in `~/.config/aoslos/satnogs_token`, never in the repo.
2. **Licence**: AGPL-3.0 proposed. The repo is public with no licence file.
3. **Scope of the communications mode** (see below): amateur-service traffic only? Show callsigns? Keep audio or only text?
4. NLnet application (deadline 3 Jan 2027, 12:00 CET), yes or no. The text has to be written by a person.
5. Is `simplifaisoul/osiris` the "Osiris" you meant?

## Communications mode (Adam's request, 22 Dec)

Goal: when someone talks through a satellite and any ground station picks it up, it pops up on the globe; speech is transcribed, Morse is decoded. Also: signals in direct range of a station.

What the research allows:

- A station hears the satellite's downlink. So this works for satellites that re-transmit people: FM voice repeaters, linear transponders, digipeaters (APRS via ISS), and for Morse beacons.
- SatNOGS has no live stream. Audio (`.ogg`) is uploaded minutes after the pass. So the pop-up comes a few minutes after the contact, not during it. Live needs our own node agent (later).
- Signals in direct range of a station that do not go through a satellite are not in SatNOGS at all. That is the node agent again.
- Law and privacy (report 05): amateur-service traffic is the safe scope. No callsign-to-name lookups, no distress-beacon identities or positions, short retention, a takedown route. Voice transcription of amateur contacts had no legal opinion; treat as open.

**Requirement (Adam, 22 Dec): listening to everyone who uses the available repeaters must be live.** The SatNOGS route above is minutes late, so it is the archive and fallback, not the answer. Live needs a stream that exists while the pass is happening:

| Live source | What it gives | State |
|---|---|---|
| QO-100 (Es'hail-2) narrowband transponder through the public BATC WebSDR at Goonhilly | a geostationary amateur transponder, on the air all day over Europe, Africa and western Asia; no pass to wait for | exists today (research 05); check the WebSDR's terms for automated listening before building on it |
| Public OpenWebRX / WebSDR receivers that cover 145 and 435 MHz (about 550 sites listed) | live audio from a receiver under the satellite during a pass | exists, but each is tuned by its visitors; no API or terms found, so first step is a "listen live" link to the nearest receiver with the frequency filled in |
| Our own node agent on consenting stations | the real solution: tune to the repeater downlink with Doppler correction when a pass starts, stream Opus audio to our server | to build; must yield to scheduled SatNOGS observations |
| Adam's station | first test node for the agent | not permanent yet |

Live pipeline: pass predictor says which repeater is over which live receiver now -> audio stream (Opus) -> browser plays it -> the same stream goes through streaming speech-to-text and the Morse decoder in chunks of a few seconds -> text, callsigns and call-for-help flags appear on the globe with a delay of seconds. So the speech model must also be judged on streaming use on a CPU, not only on accuracy.

**Detection of such activity (Adam, 22 Dec):** the app must notice by itself that someone is using a repeater, not wait for a person to listen. On every live stream run an activity detector: signal level above the noise floor on the repeater's downlink, then classify what it is (voice, Morse, data burst, empty carrier). Each detection is an event: satellite, receiving station, start, duration, kind, signal strength. Events drive the pop-ups on the globe ("someone is talking through SO-50 over Poland now"), start the transcription only when there is something to transcribe, and are kept as a history per repeater (how busy, at what hours, over which regions). The same detector runs over SatNOGS recordings for the archive.

Order: (1) QO-100 live with transcription, because it needs no pass and no node; (2) live links to public receivers per pass; (3) node agent on one station, then opt-in for others. Scope stays the amateur service.

Pipeline to build for the archive route (server side, Python):

1. `comms/find.py`: list voice and Morse transmitters from the snapshot (modes FM, FMN, SSB/USB/LSB, CW; type Transponder or Transceiver for voice), then poll good observations for those satellites with the token. Cache; never re-fetch an observation.
2. `comms/fetch.py`: download each observation's audio once into `data/audio/` (not in git).
3. `comms/speech.py`: faster-whisper, model `small` (already cached on pocket3, `base` as fallback), CPU, voice-activity filter on. Output: segments with time offsets, language, confidence. Drop segments below a confidence threshold instead of showing guesses.
4. `comms/morse.py`: tone detection, envelope, timing clustering, decode to text with estimated speed. Test first on synthetic Morse at several speeds and noise levels, then on real CW beacon observations where the expected callsign is known from the catalogue.
5. `comms/callsigns.py`: extract callsign-shaped tokens from transcripts and Morse text (regex for ITU formats). No lookups.
6. Output `web/data/comms.json`: time, satellite, station, kind (voice/morse/packet), text, confidence, link to the SatNOGS observation.
7. Page: "Communications" feed and pop-ups at the receiving station, line to the satellite, text with a confidence mark, link to the audio at SatNOGS. Clear label: machine transcription, may be wrong.
8. Text packets (no speech model needed): AX.25/APRS frames already decoded by SatNOGS (`demoddata`), then APRS-IS filtered to satellite digipeaters.

Speech model (Adam, 22 Dec): use a small transcription model; Adam named "transcribe 2" or a "nano" model as candidates. Neither name is checked yet. First task of the speech piece: compare the candidates Adam means with faster-whisper `small`/`base` (already on pocket3) on the same real FM-satellite recordings, for accuracy on noisy audio, speed on a CPU, licence, and whether it runs locally (audio should not be sent to a paid outside service by default).

Calls for help (Adam, 22 Dec): the feed should show when someone calls for help through a small satellite such as a CubeSat repeater or digipeater.

- Detect in the interpreted text, whatever the source: "mayday", "pan-pan", "SOS", "emergency", "help" and their equivalents in other languages in voice transcripts; `SOS` (...---...) in Morse; emergency status in APRS packets.
- Show it as **"possible call for help"**, pinned at the top of the feed and marked on the globe at the receiving station, with time, satellite, the exact text heard, the confidence, and the audio link so a person can listen.
- Say plainly next to it: machine detection, may be wrong, Aoslos is not an emergency service, and what a listener should do (contact the national emergency number or the radio regulator; the official guidance still has to be looked up, see research 05 "Could not retrieve").
- Still excluded: identities and positions from Cospas-Sarsat 406 MHz beacons, and any automatic forwarding to authorities.
- Test with recordings we make ourselves (spoken and keyed test phrases mixed into real satellite noise), never by transmitting a false distress call.

Checks before calling it done: Morse decoder passes the synthetic tests and reads at least 3 real beacons correctly; speech tested on at least 5 real FM-satellite recordings with the transcripts read by a person; a page test shows the pop-up; no request goes from the browser to SatNOGS.

Known risks: satellite FM audio is noisy with several people talking at once, so transcripts may be poor; some "active" voice satellites are dead (trust recent observations, not the catalogue flag); the token limit (240 requests an hour for observations).

## Other modules, in order

| # | Module | What it does | Needs |
|---|---|---|---|
| 1 | Communications mode | above | token, small server or cron on pocket3 |
| 2 | Coverage gap map | where a new station would add the most pass time; today's circles become a computed heat map | nothing new |
| 3 | Telemetry pages | decoded values for the ~96 satellites that have decoders; start from the SatNOGS dashboard or overwatch's free API | agree with overwatch first |
| 4 | Public receivers near a place | links to OpenWebRX/WebSDR sites near the clicked point | terms of receiverbook.de unclear: link out only |
| 5 | Weather layer | Meteor-M LRPT images from the few stations that produce them, placed from the orbit; NASA layer already in | SatDump or satpy for projection |
| 6 | Node agent | owner opt-in live audio, and direct-range signals | agree rules with Libre Space; a test station |
| 7 | Meshtastic | text-only alerts and heartbeats | after 6 |
| 8 | Radiosondes (SondeHub), APRS | extra open layers | nothing new |

### Meshtastic for the ground segment (module 7, detail)

Research (report 02): no SatNOGS station is linked to Meshtastic today, and nobody runs a working Meshtastic-to-satellite relay; this would be new work. Meshtastic carries short text at hundreds of bits per second with a 10% airtime limit in the EU bands, so no audio, images or raw signal.

What it can do for us:

1. **Results out of an off-grid station.** A station with no internet decodes a pass locally and sends the short result (callsign, decoded Morse, a telemetry line, "heard ISS at 14:02") over the mesh to a node that has internet, which posts it to Aoslos.
2. **Alerts into the mesh.** "ISS repeater pass in 10 minutes", "voice heard on SO-50", pushed to local Meshtastic users through a gateway node or the public MQTT broker.
3. **Station health.** Heartbeat and status from remote stations.
4. **A map layer** of Meshtastic nodes next to ground stations (the public MQTT feed exists; no documented map API was found).

Limits: a Meshtastic radio on 868 MHz cannot hear 400-436 MHz satellites, and satellite LoRa uses different settings, so the mesh is the backhaul, not the receiver. First step when we get there: one gateway (a Meshtastic node on USB next to a station computer) and a small bridge script, tested with Adam's own station.

### Requests from the end of the session (22 Dec), not researched yet

- **Public web receivers (WebSDR, OpenWebRX, KiwiSDR) as part of the network.** Started: `ingest/receivers.py` builds the list from receiverbook.de (1,215 sites: 440 OpenWebRX, 103 WebSDR, 691 KiwiSDR; 94 sites mention VHF/UHF), and the page has a layer with a panel per receiver (links to listen live, satellites overhead, passes) and "nearest public web receivers" for a clicked point. Tested once in an automated browser (list loads, a receiver's panel opens with its links and overhead satellites, no page errors); not looked at by a person. The directory states no terms of reuse, so the list is not in git; ask its operator before a public launch. The directory does not list frequency coverage, so the panel assumes the 2 m and 70 cm bands.
- **Shadowcut modules: tracking the shadow fleet and vessels that disappear from AIS.** Adam asked to add these. Not looked at yet: find the Shadowcut code (Adam's project?), see what it needs (AIS feeds, Sentinel-1 detections as in `gnss-spoof-check`), and note that aisstream.io was reported to shut down on 31 Dec 2026 (research 06), so an AIS source has to be chosen first.

Also to do: tests in the repo (the browser test lives only in a scratch folder), a web worker for propagation, pin the CDN libraries or vendor them, write to Libre Space and to the overwatch author before any public launch.

## Workflow for the next session

Script: `workflows/next-session.js` (untested draft; run with the Workflow tool, `scriptPath` pointing at it). Agents run on Sonnet; the final integration and the read-through of real transcripts stay with the session model.

1. **Scout (main session, no agents):** check the token works, check the throttle, list voice and CW satellites that have good observations in the last 7 days. If there are none for voice, the speech part is tested on older recordings and reported as such.
2. **Build, in parallel, each in its own worktree:** (a) find + fetch, (b) speech, (c) Morse with tests, (d) packets, (e) page feed and pop-ups against a fixture `comms.json`, (f) coverage gap map.
3. **Verify:** one reviewer per piece runs its tests and tries to break it; findings go back to the builder once.
4. **Integrate (main session):** merge, run the whole pipeline on real observations, read the transcripts, browser test, update README, commit.
