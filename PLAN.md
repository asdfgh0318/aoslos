# Plan (22 Dec 2026, updated 24 Dec 2026)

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

`README.md`, "Status", lists what is built and how well it works. Decided by Adam on 23 Dec: licence AGPL-3.0; the speech model is Cohere Transcribe 2.0 Nano; "Shadowcut" is the private project `gnss-spoof-check`; no invented data on the page.

## Next, in order

1. **SatNOGS token** (Adam: network.satnogs.org, profile page) in `~/.config/aoslos/satnogs_token`, never in the repo. Then write the part that finds and downloads new observations and runs the pipeline on a timer. Without it the feed stays at the 26 recordings of 22 Dec.
2. **Listen to the voice recordings** (a person, about an hour) and correct the transcripts, so there is a real error rate. Until then speech is not published.
3. **Ask for live audio:** BATC and AMSAT-UK about the QO-100 WebSDR, Libre Space about the node agent. Drafts are ready; a person sends them. The server side already works on replays.
4. **First node agent** on one consenting station (`docs/node-agent.md`). The SatNOGS client already offers Doppler-corrected signal on the station's own network during an observation, so the agent need not touch the radio.
5. **Record AIS** from Digitraffic for two weeks, then test when a ship's silence means anything (`docs/shadow.md`, `tools/ais_gaps.js`).
6. **Hosting**, with page and live server behind one address. Before that, ask receiverbook.de about reusing its list.
7. Raise the share of transmitters we can read. Largest gaps first: telemetry modes without a decoder, then the unknown FM entries.

## Open for Adam

1. Communications scope: amateur traffic only (built that way)? Publish callsigns and speech one day, with which retention and takedown route?
2. NLnet application (deadline 3 Jan 2027, 12:00 CET), yes or no. The text has to be written by a person.
3. Is `simplifaisoul/osiris` the "Osiris" you meant?
4. The decisions at the end of `docs/shadow.md`.

## Communications mode (Adam's request, 22 Dec)

Goal: when someone talks through a satellite and any ground station picks it up, it pops up on the globe; speech is transcribed, Morse is decoded. Also: signals in direct range of a station.

What the research allows:

- A station hears the satellite's downlink. So this works for satellites that re-transmit people: FM voice repeaters, linear transponders, digipeaters (APRS via ISS), and for Morse beacons.
- SatNOGS Network has no live stream. (The client on a station does have one, see `docs/node-agent.md`.) Audio (`.ogg`) is uploaded minutes after the pass. So the pop-up comes a few minutes after the contact, not during it. Live needs our own node agent (later).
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

The archive route is built (`docs/pipeline.md`) except for finding and downloading new observations.

Calls for help (Adam, 22 Dec): the feed should show when someone calls for help through a small satellite such as a CubeSat repeater or digipeater.

- Detect in the interpreted text, whatever the source: "mayday", "pan-pan", "SOS", "emergency", "help" and their equivalents in other languages in voice transcripts; `SOS` (...---...) in Morse; emergency status in APRS packets.
- Show it as **"possible call for help"**, pinned at the top of the feed and marked on the globe at the receiving station, with time, satellite, the exact text heard, the confidence, and the audio link so a person can listen.
- Say plainly next to it: machine detection, may be wrong, Aoslos is not an emergency service, and what a listener should do (contact the national emergency number or the radio regulator; the official guidance still has to be looked up, see research 05 "Could not retrieve").
- Still excluded: identities and positions from Cospas-Sarsat 406 MHz beacons, and any automatic forwarding to authorities.
- Test with recordings we make ourselves (spoken and keyed test phrases mixed into real satellite noise), never by transmitting a false distress call.

Known risks: satellite FM audio is noisy with several people talking at once; some "active" voice satellites are dead (trust recent observations, not the catalogue flag); the token limit (240 requests an hour for observations).

### Meshtastic for the ground segment (module 7, detail)

Research (report 02): no SatNOGS station is linked to Meshtastic today, and nobody runs a working Meshtastic-to-satellite relay; this would be new work. Meshtastic carries short text at hundreds of bits per second with a 10% airtime limit in the EU bands, so no audio, images or raw signal.

What it can do for us:

1. **Results out of an off-grid station.** A station with no internet decodes a pass locally and sends the short result (callsign, decoded Morse, a telemetry line, "heard ISS at 14:02") over the mesh to a node that has internet, which posts it to Aoslos.
2. **Alerts into the mesh.** "ISS repeater pass in 10 minutes", "voice heard on SO-50", pushed to local Meshtastic users through a gateway node or the public MQTT broker.
3. **Station health.** Heartbeat and status from remote stations.
4. **A map layer** of Meshtastic nodes next to ground stations (the public MQTT feed exists; no documented map API was found).

Limits: a Meshtastic radio on 868 MHz cannot hear 400-436 MHz satellites, and satellite LoRa uses different settings, so the mesh is the backhaul, not the receiver. First step when we get there: one gateway (a Meshtastic node on USB next to a station computer) and a small bridge script, tested with Adam's own station.
