# live: the live server

Audio goes in while it is being received; communication events (`docs/comms-format.md`, `live: true`) come out on a WebSocket seconds later. Written 23 Dec 2026. The design for volunteer stations is in `docs/node-agent.md`.

**State: the path works end to end with recordings replayed in real time. No live radio source is connected yet**, because no public receiver was found that clearly allows automated listening (see "Public receivers").

## Run

```
uv venv .venvs/live
uv pip install --python .venvs/live/bin/python fastapi "uvicorn[standard]" numpy scipy soundfile websockets pytest httpx

AOSLOS_INGEST_OPEN=1 .venvs/live/bin/uvicorn server.app:app --host 127.0.0.1 --port 8766
.venvs/live/bin/python -m server.feed --fixture 15708580 --max-s 120        # replay a real beacon as if live
some_receiver | .venvs/live/bin/python -m server.feed - --meta '{"mode":"FM","norad":25544,"sat_name":"ISS"}'   # raw int16 16 kHz mono
```

Then open `http://127.0.0.1:8765/?events=8766`. The page already has the `?events=<port>` option.

| Address | What |
|---|---|
| `WS /events` | one event per message; the last 20 are replayed on connect with `replayed: true` |
| `WS /events?early=1` | also sends each detection at once with `pending: true` and no text; the final event follows with the same `id`, or `{"id", "withdrawn": true}` |
| `GET /api/events?limit=&kind=&help=1` | recent events, same shape as `comms.json` |
| `GET /api/status` | streams, backlog, dropped segments, errors, which interpreters are real |
| `WS /ingest` | JSON meta, then int16 LE 16 kHz mono chunks, then the text `end` |

Settings (environment): `AOSLOS_INGEST_TOKEN` (sent as `Authorization: Bearer`), `AOSLOS_INGEST_OPEN=1` (localhost only, no token), `AOSLOS_SPEECH_MODEL`, `AOSLOS_MAX_STREAMS` (8), `AOSLOS_MAX_BACKLOG` (10), `AOSLOS_INTERP_THREADS` (2), `AOSLOS_EVENTS_LOG` (off), `AOSLOS_FORCE_STUB=1`.

Ingest is closed by default and refuses anything that sends a browser `Origin`. Metadata from the feeder is limited in type and length, and `source` may only be an http(s) link or plain text. Events are held in memory only; audio is written to a temporary file for the interpreter and deleted.

## How it works

```
chunk -> comms.activity (streaming) -> segment -> queue -> comms.speech (own process, model stays loaded) -> callsigns, distress -> event
      -> comms.morse.MorseStream, CW/SSB streams only, continuous --------------------------------------------^
```

- `server/interpreters.py` is the adapter. A missing module becomes a stub that gives **no text**; each event says in `interpreters` what was real, missing or failed.
- Each speech module runs with the Python of its own venv (`.venvs/speech`), so this server needs no model libraries.
- A transmission longer than 12 s is cut into pieces, so text arrives while the person is still talking.
- If the machine is too slow, the oldest waiting segment is dropped and counted, so the stream stays near live.
- The meta field `mode` matters. SatNOGS DB lists the QO-100 transponder segments as `FM`; send `USB` or `CW` for them.

## Measured (23 Dec 2026)

`tests/live/e2e_replay.py`: real server, real sockets, real interpreters, 1x speed. Delay = arrival at the subscriber minus the end of the signal. The machine (8 cores) had a load average of 13-23 from other work, so the text delays are pessimistic and vary between runs. No idle-machine figure exists.

| Clip | Detection message, median (max) | Final event, median (max) | Result |
|---|---|---|---|
| Synthetic: 3 read sentences mixed into real SO-50 FM noise, load 16 | 1.4 s (1.6) | 5.1 s (7.3) | 3 of 3 transcribed, one with wrong names |
| Same, load 23 | 1.5 s (1.7) | 17.1 s (18.1) | same text |
| Synthetic: keyed "SOS SOS DE SP5XYZ" and "CQ DE SP5XYZ" in real CW noise | 1.7 s (5.1) | 1.7 s (5.1) | both read, SOS flagged after 4.6 s, callsign found |
| Real CW beacon SEEDS, fixture 15708580, 120 s | 4.8 s (8.8) | 4.9 s (8.8) | callsign JQ1YGU read; some characters wrong |
| Real ISS voice repeater, fixture 15701964, 60 s | 1.5 s (1.8) | 8.3 s (11.5) | 6 detections, **1 transcript, looks wrong** |
| Real SO-50, fixture 15714697, 60 s | - | - | no events; no quieting in that clip |

Morse is slower to detect because the decoder waits 3.5 s for the sender to pause.

The ISS transcript was "She's just doing two alpha-hostel X-rays, and she's just doing two to her brother-in-law", confidence 0.84. It is probably spelled-out letters turned into a fluent sentence. Nobody has listened to the clip to check. Transcribing the same minute as a file gave no text at all. **So a high confidence on real satellite voice does not mean the text is right.**

Speech models on the synthetic clip:

| Model | Text events | Median final delay | Load |
|---|---|---|---|
| Cohere Nano (current module default) | 3 of 3 | 5.1 s / 17.1 s | 16 / 23 |
| whisper `small` | 2 of 3 | 23.8 s | 23 |
| whisper `base` | 0 of 3 | 6.6 s | 15 |

Loads differ, so this is not a clean speed comparison; `docs/speech.md` is the place for that.

## Tests

| Command | Result |
|---|---|
| `.venvs/live/bin/python -m pytest -q tests/live` | 29 passed |
| `NODE_PATH=... node tests/live/page_live.js` | PASS: page connected to this server, 3 SEEDS events shown as LIVE, no page errors, no requests to SatNOGS |
| `.venvs/live/bin/python tests/live/e2e_replay.py --fixture 15708580 --start 0 --max-s 120` | table above |
| `.venvs/live/bin/python tests/live/opus_check.py detect` | see `docs/node-agent.md` |

The `demo_*.wav` files come from `.venvs/speech/bin/python tests/live/make_demo.py`. Screenshots: `~/aoslos-shots/live-toast.png`, `live-feed.png`.

Problems the end-to-end runs found, now fixed and covered by tests:

- The keyed SOS was lost: the detector called it "carrier", and it was cut into 12 s pieces. Morse now runs continuously on CW/SSB streams.
- Speech on the ISS downlink was published as Morse letters (confidence 0.68). On FM, Morse text now needs 0.80.
- Event times were up to 3 s late when the server was slow to set up a stream.

## Public receivers: may a program listen?

Checked 23 Dec 2026 by reading pages and source code. **No WebSDR or OpenWebRX audio connection was made.** Copies of what was read are in `data/live/terms/` (not in git).

### QO-100 narrowband WebSDR, Goonhilly: not clearly allowed, so not used

| Source | What it says |
|---|---|
| WebSDR page, `eshail.batc.org.uk/nb/` | Run by BATC and AMSAT-UK, hosted by Goonhilly Earth Station. "enables you to listen to the ... Narrow band transponder". No terms of use on the page |
| BATC wiki, station page | facilities "available for use by anyone worldwide". Nothing about programs |
| BATC Terms of Service (Aug 2025, "second draft") | About the Online Safety Act: forum, wiki, streaming, chat. Does not mention the WebSDR |
| `robots.txt` | Only blocks `/wb/chat/log/`. That is a rule for crawlers, not permission to hold an audio stream |
| websdr.org FAQ | Describes feeding a browser's audio to a decoder on the listener's own computer. Nothing about unattended listening or republishing |

People are welcome to listen, but nothing covers a permanent machine listener that publishes transcripts. That needs a yes from the operators.

Who to ask:

1. BATC (contact on batc.org.uk), and AMSAT-UK as co-operator.
2. AMSAT-DL, as a courtesy: they publish the transponder's operating guidelines.
3. PA3FWM, author of the WebSDR software, only if we would use its audio protocol. The software is not public.

What to ask: may one connection run all day; may we publish machine transcripts with callsigns; is there a feed they prefer. The best outcome is our agent running next to their receiver, with one outbound stream and no WebSDR slot used.

Path once allowed: source -> 16 kHz PCM -> `server.feed -` with `mode: "USB"`. SSB voice has not been tested here: no SSB fixture exists.

Alternative that needs no one's receiver: our own QO-100 station (small dish, LNB, SDR) running the node agent.

### OpenWebRX

How the audio works (source of `jketterl/openwebrx`):

1. The client opens a WebSocket and sends `SERVER DE CLIENT client=... type=receiver`.
2. It sends JSON: `connectionproperties` (audio rate), then `dspcontrol` with frequency and mode, and `action: start`.
3. Binary messages come back; the first byte is the type: 1 waterfall, 2 audio, 3 secondary waterfall, 4 HD audio. Audio is 16-bit PCM or IMA ADPCM.

Is automation acceptable? **Not without asking each owner.**

- `selectprofile` retunes the SDR for **everyone** using it. A program following satellites would disturb people.
- The number of clients is limited, so a permanent listener takes a person's place.
- The OpenWebRX+ fork works against robots: its changelog lists "Automatically banning profile-scanning robots" (1.2.89) and "Opted default OWRX+ install out of all bot scans" (1.2.133). Its source bans suspected robots for 12 hours by default.
- The project home page gives no rule for listeners; the owner of each receiver decides.

No individual receiver's page was checked, so this is about the software, not about one or two named sites. Keep the current "listen live" links for people. An owner who agrees can run the node agent instead.

## Not done, limits

- No live radio source, no SSB test, no test with several streams at once under real models.
- No packet decoding in the live path: AFSK audio gives a `data` event without text.
- No audio playback in the browser.
- No TLS, no per-node tokens, no limit per IP address. Keep it on localhost for now.
- Partial Morse text is not sent; a sender that never pauses is cut at a word gap after about 30 s.
