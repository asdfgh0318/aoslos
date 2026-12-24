# Plan (22 Dec 2026, updated 24 Dec 2026)

Read with `research/00-synthesis.md`. This file is the work queue; the research governs facts.

## Goal

Anyone opens the page and, without knowing anything about radio, hears and reads what satellites are saying **while it happens**, sees who is listening, and can join with a station of their own.

Done when all of these are true:

1. **Easy.** (Reviewed on 24 Dec by an agent playing a first-time visitor; its findings are fixed.) A first-time visitor can say what the page is for and use it within a minute, without help. One question at a time (the six modes). New features go into a mode or make a new question; no loose toggles.
2. **Fresh.** New messages appear by themselves every hour, day and night.
3. **Live.** A contact through a repeater is on the page within 15 seconds, from at least one station.
4. **Honest.** Every text says how sure it is, and there is a measured error rate for speech.
5. **Open.** A stranger can set up a station with the instructions, and stop it at any time.

State on 24 December 2026: 1 built, not tried on strangers; 2 the round is written (`tools/update.sh publish`) but not on a timer; 3 works on a simulated pass; 4 marks exist, no error rate; 5 agent written, no instructions tried by anyone else.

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

1. **First real station** (after 3 January 2027, Adam): `node/aoslos_node.py check`, then `run`. Compare what it hears with SatNOGS recordings of the same pass.
2. **A home for the live server**, reachable from the public page over TLS. GitHub Pages cannot do it. Until then live events are visible only on the computer that runs the server. The same machine can take over the hourly update from the laptop.
3. **Try the page on three people** who know nothing about satellites. Watch, do not explain. Fix what stops them.
4. **Error rate for speech:** a person corrects the transcripts of the clearest recordings (about an hour).
5. **Ask for more ears:** BATC and AMSAT-UK about the QO-100 receiver, Libre Space about the agent, receiverbook.de about its list. Drafts are ready; a person sends them.
6. **Record ships' positions** for two weeks, then test when silence means anything (`docs/shadow.md`).
7. Raise the share of transmitters we can read (13% now).

## Open for Adam

1. Decided 24 Dec: the public page shows what people say, for 7 days, with a way to ask for removal. Amateur traffic only.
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

The archive route is built (`docs/pipeline.md`).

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
