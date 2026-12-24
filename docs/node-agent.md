# Node agent: live audio from a volunteer station

**Built on 24 Dec 2026: `node/aoslos_node.py`.** What follows it is the design of 23 Dec; where they differ, the code is right.

```
python3 -m venv node-env && node-env/bin/pip install numpy sgp4 websockets
install -Dm 600 node/node.example.toml ~/.config/aoslos/node.toml     # fill in the position
node-env/bin/python node/aoslos_node.py check               # records 2 s, asks the server, checks the clock
node-env/bin/python node/aoslos_node.py run
```

**Does satnogs-client run on the same computer?** Then `run` refuses to start, because it could take the receiver from an observation. Set
`SATNOGS_PRE_OBSERVATION_SCRIPT` to `node/satnogs-pre.sh` and `SATNOGS_POST_OBSERVATION_SCRIPT` to `node/satnogs-post.sh`, check with one
observation that both run, then set `satnogs_hooks = true`. The scripts have never run under a real client; in Docker the paths need more thought.

**Frequency error.** Cheap dongles are tens of ppm off (10 kHz and more at 437 MHz); the filter tolerates 3 to 4 kHz. The agent looks for the signal within
28 kHz, follows it and prints the error after each pass. A strong foreign signal close by could be taken for the repeater. A dongle
with a 1 ppm crystal (TCXO) is the better choice.

| | State |
|---|---|
| `run`: own RTL-SDR, passes, Doppler correction ten times a second (mode B) | tested on simulated signals and with a stand-in for `rtl_sdr`; never on a real dongle |
| Faults | tested: server down for a whole pass, server that never answers, receiver that stops, that is taken or missing, pause during a pass, cut or old orbit file |
| `udp`: listen along with satnogs-client (mode A) | a manual test tool: it ends after 20 s of silence and trusts the satellite number you give it. Tested with made-up packets only |
| Whole chain | read speech as an FM signal on a simulated 81 degree SO-50 pass: 3 of 3 sentences came back, 5 to 9 s after they ended; at 6 dB two were good and one garbled |
| Opus, detection on the node, pairing, one token per node | not built; audio goes as plain 16 kHz samples, about 32 kB/s |

Known limits: lost audio on a slow network shifts the times of later events in that pass; orbits older than 30 days (ISS 7) are not used.

Tests: `.venvs/node/bin/python -m pytest tests/node` (20 tests); `tests/node/_e2e.py` makes the simulated pass.

Design, 23 Dec 2026. Facts marked [V] were read at the source that day; the rest is proposal. Agree the approach with Libre Space before asking any station owner.

## The main finding

The official SatNOGS client already offers a live signal on the station's own computer, during every observation:

- "each SatNOGS flowgraph offers streaming of doppler corrected I/Q data via an UDP sink", set with `UDP_DUMP_HOST` and `UDP_DUMP_PORT` [V: satnogs-client `docs/userguide.rst`].
- In the FM flowgraph that stream is complex float32 at 48 kS/s [V: satnogs-flowgraphs `generic/fm.grc`].
- The same flowgraph publishes the demodulated FM audio as float32 at 48 kHz on `tcp://127.0.0.1:16889` (ZeroMQ) [V: same file, current master].

So live audio is possible **without touching the SDR and without competing with SatNOGS**, whenever the station is observing a voice satellite anyway. The installed version on real stations may be older than master; check it on the first test station.

## Two modes

| | A. Listen along (build first) | B. Own tuning (later) |
|---|---|---|
| When | A SatNOGS observation of a repeater is running | The SDR is idle and a repeater passes |
| Signal | Client's UDP or ZeroMQ output | Agent opens the SDR |
| Doppler, rotator | Done by the client | Agent does Doppler; rotator stays parked unless the owner allows it |
| Risk to observations | None to the SDR; some CPU | Must hand the SDR back in time |
| Coverage | Only scheduled passes | Any pass in the allowed hours |

Mode A coverage can grow through normal scheduling: an owner who wants SO-50 live schedules SO-50 on their own station.

## Parts

```
station computer                                             Aoslos server
satnogs-client --UDP/ZMQ--> agent: demodulate -> detect -> Opus --WSS, outbound--> relay -> interpreters -> /events
                                                                                         \-> listeners
```

One small process or container, separate from satnogs-client. It has no listening port reachable from the network.

### Detect before compressing

Measured with `tests/live/opus_check.py` (three 60 s clips, constant bitrate):

| Audio | Transmissions found, 3 in the clip | Morse "SOS SOS DE SP5XYZ" / "CQ DE SP5XYZ" |
|---|---|---|
| Uncompressed | 3, correct ends | both read |
| Opus 48 kbit/s | 3, two ends far too late | both read |
| Opus 32 kbit/s | 2 (two merged) | both read |
| Opus 24 kbit/s | 2 (two merged) | both read, joined by about 20 junk letters |
| Opus 16 kbit/s | 3 plus 2 false carriers | both read, mostly junk around them |

The detector finds an FM signal by the noise above the voice band getting quieter, and Opus distorts that noise. Therefore:

- `comms.activity` (numpy only) runs **on the node, on uncompressed audio**, and sends its marks beside the audio.
- FM voice: Opus 24 kbit/s. Speech-to-text gave nearly the same text at 24 and 16 kbit/s on the synthetic clip.
- CW/SSB: Opus 32 kbit/s or more, or decode Morse on the node.
- Audio is sent only while something is detected, with 2 s of context, unless a listener is connected.

At 24 kbit/s a 10-minute pass is about 1.8 MB.

## Protocol

One WebSocket over TLS, opened by the agent: `wss://<server>/agent`, `Authorization: Bearer <node token>`. No TURN server, no VPN: a VPN would give access to the owner's network, which we do not need.

| Direction | Message |
|---|---|
| agent -> server | `hello`: agent version, station id, allowed bands and hours, mode A/B |
| agent -> server | `start`: norad, frequency, mode, UTC time of sample 0, SatNOGS observation id if any |
| agent -> server | binary: 1 byte type, 8 bytes sample number, Opus packet |
| agent -> server | `activity`: start, end, kind, snr_db |
| agent -> server | `stop`: reason (`pass_end`, `satnogs`, `owner`, `error`) |
| server -> agent | `want`: norad, frequency, mode, from, until (mode B only) |
| server -> agent | `stop`, `bye` |

The server can only **ask**. The agent checks each `want` against the owner's local settings and refuses what they do not allow. There is no message that runs a command, changes settings or updates software. Reconnect after 5 s, doubling to 5 minutes. Buffer at most 10 s of audio, then drop the oldest: late audio has no use here.

The current `/ingest` takes PCM only. Needed on the server: Opus decoding, activity marks as input, one token per node.

## Mode B: tuning during a pass

1. The server knows repeater passes from the same orbit data as the globe and sends `want` about 2 minutes ahead.
2. The agent computes the pass itself (SGP4, station coordinates, current orbit elements) and checks elevation, allowed band and hours.
3. Doppler: tune the SDR once, offset from the signal, and correct in software 10-20 times a second. `f_received = f_downlink * (1 - range_rate / c)`. The largest shift for a low orbit is about 11 kHz at 437 MHz and 3.6 kHz at 145 MHz.
4. FM: 48 kS/s, about 15 kHz filter, demodulate, resample to 16 kHz.
5. Do not squelch; the detector needs the noise.

Candidate downlinks from our catalogue snapshot: SO-50 436.795 MHz, ISS repeater 437.800, LAPAN-A2 435.880, Diwata-2 145.900, ASRTU-1 435.400. "Active" in the catalogue is not proof that a repeater is switched on.

### SatNOGS always wins

satnogs-client can run a command just before and just after an observation: `SATNOGS_PRE_OBSERVATION_SCRIPT` and `SATNOGS_POST_OBSERVATION_SCRIPT`. It **waits for the pre-script to end, without a time limit, before it starts the receiver** [V: `observer.py`]. This is the hand-over point:

1. Pre-script `aoslos-yield` tells the agent over a local Unix socket to release the SDR.
2. The agent stops, closes the device and answers. Target under 1 s.
3. After 3 s without an answer, the script kills the agent and exits 0. It must never hang, because that would block the observation.
4. The post-script `aoslos-resume` allows the agent to use the SDR again.

More safeguards:

- The agent does not start a pass if the owner's schedule has an observation within 3 minutes. The schedule comes from our server's cache, not from new API calls.
- If the owner already uses these scripts, the installer does not overwrite them; it shows the line to add.
- With no hook installed, mode B stays off.
- Mode B is released only after a week on one test station with no failed or shortened observation.

## Consent and revocation

- **Off until switched on.** The owner installs the agent, starts pairing, and confirms a one-time code (valid 10 minutes) on our site while logged in as owner.
- Proof that they own the SatNOGS station: a method agreed with Libre Space. Until then, manual approval. We never ask for their SatNOGS API key.
- The settings live in a file **on the station**, and the server cannot change them: bands, satellites, hours, mode A/B, may listeners hear audio or only see text, maximum upload per day, position rounded or exact.
- Defaults: amateur-service repeaters only, mode A, text only, rounded position.
- The page shows which station is live, and the owner sees a log of what was sent.
- **Stopping**, any of: stop the container; a "pause" command; a button on our site, which cancels the token and closes the connection at once. Target: no audio accepted 5 s later.
- On leaving, the owner can also have past events from their station deleted.

## What may be sent

- A fixed list of satellites and downlinks in the amateur service, shipped with the agent. A `want` outside it is refused on the node.
- 406 MHz (Cospas-Sarsat) is blocked in code, in both modes.
- In mode A the agent checks the frequency of the running observation first; most SatNOGS observations are not voice repeaters and are ignored.
- The server keeps no audio by default. Text retention follows the project's rule (not decided).
- No callsign look-ups. A possible call for help is shown as "possible", never forwarded.
- Relaying and transcribing other people's radio contacts is regulated differently in each country. This needs legal advice before volunteers join.

## Security

| Threat | Answer |
|---|---|
| Our server is taken over | It can only ask for allowed satellites. No shell, no remote update, no remote settings |
| Agent is attacked from the network | No open port; UDP and ZeroMQ bound to 127.0.0.1 or a private container network |
| Agent code is malicious or broken | Open source, signed releases, runs as its own user, read-only file system, no access to satnogs-client's settings or key, CPU and memory limits |
| Token stolen | One token per node, stored hashed on the server, cancelled with one click, one connection per token |
| Fake station sends false audio or a false call for help | Manual approval at first; events carry the node name; compare with other stations and with the satellite's position; quick block |
| Hostile text in station data | Already limited in `server/pipeline.py`; the page escapes everything |
| Listener overload | Listeners connect to the relay, never to the station; limits per station and per IP address |

## Order of work

1. Mode A on our own test station: UDP or ZeroMQ -> 16 kHz PCM -> `server.feed -`. This needs no new protocol and is a day-sized test once a station exists.
2. Post in the Libre Space forum: explain, ask about station opt-in, ownership proof and their view on live audio.
3. Agent with Opus, activity marks, pairing; two or three invited stations.
4. Mode B on the test station for a week, then as an option.

## Not known

- Which client versions on real stations have the UDP and ZeroMQ outputs, and whether a Raspberry Pi has CPU to spare during an observation.
- Libre Space's position on live audio from stations.
- Whether other flowgraphs (CW, AFSK) use the same rates as FM; only `fm.grc` was read.
