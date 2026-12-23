# Activity detector (`comms/activity.py`)

Finds when something is transmitted in receiver audio and says what it is: `voice`, `morse`, `data` or `carrier`. No machine learning: short-time spectra, band levels and envelopes. It gates the transcription, so when in doubt between speech and an empty carrier it leans towards `voice`.

## Run

```bash
uv venv .venvs/activity --python 3.12
uv pip install --python .venvs/activity/bin/python numpy soundfile          # the module (soundfile only for files)
uv pip install --python .venvs/activity/bin/python scipy pytest pyarrow     # tests and calibration

.venvs/activity/bin/python -m comms.activity FILE.ogg                  # one JSON object (docs/comms-format.md)
.venvs/activity/bin/python -m comms.activity FILE.ogg --tx-mode CW     # demodulator from the catalogue mode
... | .venvs/activity/bin/python -m comms.activity - --sr 48000        # live: raw s16le mono PCM on stdin, one JSON line per event
```

```python
from comms.activity import ActivityDetector, detect, regime_for_mode
det = ActivityDetector(sr=48000, mode="auto")   # "fm", "ssb" or "auto"
closed = det.feed(chunk)     # float -1..1, any length; segments that ended
det.current()                # the open segment with its provisional kind, or None
det.flush()                  # end of stream
```

Beyond the contract, a segment has `conf` (share of the weighted block votes, not a probability), `detector` (what triggered it: `quieting`, `tone`, `energy`, `squelch`) and, for morse and carrier, `tone_hz`. `detect()` also returns `duration_s`, `regime`, `sr`.

## How it works

FFT of 1024 samples at 48 kHz, half overlap; a decision every 0.25 s.

| Audio | Something is on the air when | Reference |
|---|---|---|
| **fm** (FM demodulator, no squelch: loud noise when empty) | the 4-10 kHz noise drops ("quieting") by 1.2 dB, or by 0.75 dB on average over 1 s; or a tone stands out | 85th percentile of each sub-band over 60 s |
| **ssb** (SSB/CW demodulator) | a tone is 7 dB above its neighbour bins, or one 500 Hz slice of the passband is 3 dB above its usual share | median passband shape of idle blocks, so gain changes do not count |
| **squelched** (digital silence for 30% of recent blocks) | there is sound | none |

`auto` picks fm or ssb by whether there is noise above 4 kHz. On all 26 fixtures `auto` gives the same segments as the catalogue mode.

Classification of an active block:

- **morse**: a tone (up to 4 are followed, so a beacon is found under a drifting carrier) switching by 8 dB or more, 0.7-18 times a second, on 8-90% of the time, at a stable frequency, level while on within 7 dB, carrying at least half of the voice-band power.
- **voice**: over the last 1.5 s both the 300-1000 Hz level and its ratio to 1000-3000 Hz swing by 5 dB or more (8 dB if the spectrum is tonal, to separate voiced speech from AFSK); in fm the quieting must reach 3 dB.
- **data**: (fm) the voice band is quieted 4 dB less than the noise above it, or the spectrum is tonal; (ssb) steady energy without a tone.
- **carrier**: everything else. In fm this means "a signal, content not recognised", **not** proof of an empty carrier.

A segment takes the majority of its blocks, strongly quieted blocks counting more; voice needs only 35%. It closes after 1 s without activity (2.5 s for morse). All thresholds are in `PARAMS` with a comment each.

**`snr_db` is not one quantity.** Tone detections: tone power over noise in 2500 Hz (negative values are normal for readable Morse). `quieting`: dB of noise quieting. `energy`: rise of the strongest passband slice. `squelch`: voice band over the band above. Compare only within one `detector`.

## Results (23 Dec 2026)

### Tests

`.venvs/activity/bin/python -m pytest tests/activity -q` : **41 passed**. They cover noise only, the four kinds in simulated FM and SSB audio, Morse at 12/18/28 wpm and -5/0/10 dB, a beacon under a drifting carrier, gain steps, squelch, 16 kHz, transmissions of 2 and 9 minutes, identical output for chunks of 0.137/1/2 s, constant state size over 25 minutes, both CLI modes, and 5 checks on real recordings (skipped where `data/` is missing). The voice in these tests is a crude synthesiser; its level was raised after the first run because it was about 10 dB below real speech prepared the same way.

### The 26 fixtures

`.venvs/activity/bin/python tests/activity/eval_fixtures.py [--segments] [--auto]`. Nobody listened. Evidence used: times of the frames SatNOGS decoded, transmitter mode, and spectrograms of every recording with the segments drawn on them.

| Recording | Frames within 5 s of a segment (share of the pass that is within 5 s anyway) | Found |
|---|---|---|
| CW 15701500 XI-5 | 1/1 (0.38) | morse 3, 20 s; carrier 138 s |
| CW 15708580 SEEDS | 5/5 (1.00) | morse 7, 267 s; carrier 56 s |
| CW 15708579 XI-4 | 5/6 (0.71) | morse 13, 125 s; carrier 121 s |
| CW 15714351 KOSEN-1 | 8/8 (0.31) | morse 10, 108 s |
| CW 15701497 STARS | 0/1 (0.05) | morse 2, 3 s |
| CW 15708571 CUTE-1.7 | 4/5 (0.48) | morse 6, 149 s; carrier 2 s |
| CW 15714968 XI-4 | 1/1 (0.39) | morse 4, 34 s |
| CW 15714952 XI-4 | 6/6 (0.39) | morse 9, 98 s |
| FM 15699829 OBJECT AY | 22/22 (0.35) | carrier 12, 46 s |
| FM 15701494 SO-50 | none decoded | carrier 11, 42 s |
| FM 15714697, 15714689 SO-50 | none decoded | nothing |
| FM 15714735 OBJECT AY | none decoded | nothing |
| FM 15701319 ISS | none decoded | nothing |
| FM 15701964 ISS | none decoded | voice 8, 57 s; carrier 14 s; data 4 s |
| FM 15715328 GLOBAL-2 | none decoded | carrier 2, 43 s |
| FM 15715322 GLOBAL-2 | none decoded | carrier 1, 1 s |
| FM 15714969 OBJECT B | none decoded | carrier 6, 76 s |
| FM 15714503 KINEIS-5C | none decoded | data 160 s; carrier 8 s |
| FM 15707916 ORBCOMM | none decoded | carrier 17, 282 s |
| AFSK 15701499 MAGNARO-II | none decoded | carrier 1, 4 s |
| AFSK 15702542 OBJECT J | 3/3 (0.16) | data 5, 8 s |
| AFSK 15708222 SONATE-2 | 2/2 (0.10) | data 3, carrier 2; 5 s |
| AFSK 15714691 LAPAN-A3 | 0/1 (0.00) | nothing |
| AFSK 15703807 LAPAN-A2 | 0/2 (0.08) | data 3, carrier 2; 6 s |
| AFSK 15713966 CUTE-1.7 | 0/1 (0.00) | nothing |

57 of 64 frames fall within 5 s of a segment. This is weak evidence where the share in brackets is high (SEEDS proves nothing). Frame times are when the station's decoder wrote the file, seconds after the signal. The 7 others:

- LAPAN-A2 (2): 5.7 s after the end of a detected data burst, so probably that burst.
- CUTE-1.7 CW (1): 8.4 s after a detected beacon. XI-4 (1): 15 s after one.
- STARS (1): the beacon is very weak at about 250 Hz; only fragments are found. **Mostly missed.**
- LAPAN-A3 (1), CUTE-1.7 AFSK (1): nothing detected, and nothing visible in the spectrogram at that time. Missed signal or a false decode; undecided.

Where the kind disagrees with the catalogue: OBJECT AY (22 decoded frames) and ORBCOMM are data transmitters reported as `carrier`. OBJECT AY quiets the noise by only about 1.5 dB, too weak to tell; ORBCOMM leaves no pattern these features recognise. GLOBAL-2 and OBJECT B are also telemetry and also `carrier`. In the ISS recording the segment at 83 s is called `data`; its spectrogram shows steady band-limited noise with little else (an open microphone would look like that).

### Voice repeater recordings that were not in the fixtures

8 further FM recordings downloaded by the speech builder (`data/speech/audio/`). On six of them, speech-like patterns are visible in the spectrogram, and the strong stretches were all inside `voice` segments: 15699821 (145 s of voice), 15713396 (113 s), 15713401 (36 s), 15713407 (72 s), 15714267 (69 s), 15714275 (55 s). Fainter speech next to them (for example 15714275 at 160-185 s, 15713396 at 145-170 s) was called `carrier`. 15712695 gave 11 short bursts (7 data, 4 carrier), 15699820 only carrier. They were first run as a held-out check, but then used to choose the envelope smoothing, so they are no longer independent.

### Rate against signal strength (simulated, no fading, no Doppler)

`.venvs/activity/bin/python tests/activity/calibrate.py`: 6 transmissions of 8 s per cell. Speech is real read English (LibriSpeech, one speaker). FM values are carrier-to-noise ratio in 16 kHz, SSB values are SNR in 2500 Hz.

| Signal | Correct kind 6/6 from | Below that |
|---|---|---|
| FM speech | 3 dB | found, called `carrier` (0 and -3 dB) |
| FM Morse tone | 3 dB | found, called `carrier` |
| FM AFSK | 5 dB | found, called `carrier` |
| FM empty carrier | -3 to 3 dB and from 10 dB | **5 dB: called `voice` 6/6**; 7 dB: 1/6 |
| SSB Morse | -6 dB | missed at -9 dB |
| SSB speech | 3 dB | 0 dB: 5/6; -3 dB: 1/6 |
| SSB AFSK | 3 dB | missed at 0 dB |
| SSB drifting carrier | -6 dB | -9 dB: 5/6 |

Near the FM threshold the clicks of the demodulator look like syllables. Stronger smoothing (median of 7 frames, mean of 5) was tried. At the same 5 dB swing threshold it cut the false calls only partly (3/6 at 4 dB, 6/6 at 5 dB, 0/6 at 6 dB) and lost all voice in 15713401 and 15714275 and most of it in 15713396, so it was not used. A false `voice` costs one useless transcription; a missed one loses the message.

### Live use

- A signal is reported 0.25 s after it starts and as `voice` after 1.5 s (18 simulated FM speech transmissions, 5/10/20 dB, 0.25 s chunks). With 1-2 s chunks add up to one chunk. A segment closes 1 s after the signal ends.
- Processing takes 1-3% of real time on one core of this machine, with other jobs running.

## Limits

- No human has listened to any of this, and there is no labelled ground truth for the real recordings.
- **No real SSB voice was available.** That path is tested only on simulated audio. QO-100 has several stations side by side in the passband; that case is untested.
- FM telemetry (FSK/GMSK) is often `carrier`. If the catalogue says the transmitter sends data, trust the catalogue for the label.
- Real Morse sent by hand, and speech in languages other than English, were not tested separately.
- A stream joined in the middle of a transmission: nothing is found until the noise has been heard once. The first 15 s use a reference that is still being learned.
- A transmission is followed for up to 30 minutes. The price: a lasting drop in FM audio volume looks like quieting and gives a false `carrier` for up to 30 minutes. If the receiver changes volume, start a new detector.
- FM needs a sample rate of 12 kHz or more; below that quieting cannot be measured (a warning is printed).
- After about 20 s of digital silence (a stream dropout) the returning noise is reported as a `carrier` for up to about 40 s.
- One transmission can be split (fades, or a beacon whose tone jumps at the start), and quick replies less than 1 s apart are merged.
- Constant interference tones count as `carrier`: a receiver's own drifting birdie is indistinguishable from a satellite carrier here.

## Not done

Listening check; tuning on real SSB voice; telling several simultaneous signals apart in the output (only a beacon inside a carrier is separated); a test inside the running server.
