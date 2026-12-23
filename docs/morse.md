# Morse (CW) decoder

`comms/morse.py` turns a recording or a live audio stream into text, following `docs/comms-format.md`.
It only receives. Tested 23 Dec 2026.

## Run it

```
uv venv .venvs/morse
uv pip install --python .venvs/morse/bin/python numpy scipy soundfile pytest

.venvs/morse/bin/python -m comms.morse FILE.ogg                      # one JSON object
.venvs/morse/bin/python -m comms.morse FILE.ogg --start 60 --end 180
.venvs/morse/bin/python -m comms.morse FILE.ogg --stream --chunk 0.5 # same file through the stream decoder
some-receiver | .venvs/morse/bin/python -m comms.morse --stdin --rate 48000   # raw s16le mono; one JSON line per segment
```

`--min-conf` (default 0.5) changes what is dropped; `--chars` adds character times.

From Python: `decode(path)`, `decode_array(samples, rate)`, and for live audio
`st = MorseStream(rate)`, `st.feed(chunk)`, `st.partial()`, `st.flush()`.

Each segment has the agreed fields plus `snr_db`. In the text, `*` is a pattern that is not Morse
and `<SOS>`, `<SK>`, `<SN>`, `<HH>` are signs sent as one character. A silence of 3 s ends a segment.

## How it works

1. Tone: finds the frequency whose level switches on and off, and follows it as it drifts. Steady
   and slowly sweeping carriers are ignored, even when much stronger.
2. Envelope: mixes that tone to zero, filters to +-60 Hz, thresholds against a running noise floor.
3. Timing: finds the dot length that best explains all marks and gaps, then follows small changes.
4. Text, speed, and `conf`: a score from signal-to-noise, timing fit, share of valid characters and
   whether the text is mostly E/I/T (what noise decodes to). It is for ranking, **not a probability**.

## Tests

```
.venvs/morse/bin/python -m pytest tests/morse -q -s      # 31 passed in 312 s, on a heavily loaded laptop
```

### Synthetic, known text (`test_synthetic.py`)

Four texts per cell; each cell is exact decodes and mean character error rate. SNR is in a 2500 Hz
bandwidth.

| Drift | SNR | 10 wpm | 15 wpm | 20 wpm | 25 wpm |
|---|---|---|---|---|---|
| none, 5 Hz/s, 600 Hz Doppler curve, uncorrected at 200 Hz/s | +10 and 0 dB | all exact | all exact | all exact | all exact |
| none | -3 dB | 4/4 | 4/4 | 4/4 | 4/4 |
| 5 Hz/s | -3 dB | 4/4 | 4/4 | 4/4 | 3/4, 0.009 |
| 600 Hz Doppler curve | -3 dB | 4/4 | 4/4 | 4/4 | 3/4, 0.017 |
| uncorrected, 200 Hz/s | -3 dB | 4/4 | 3/4, 0.027 | 3/4, 0.017 | 3/4, 0.027 |
| none | -6 dB | 4/4 | 1/4, 0.065 | 0/4, 0.186 | 0/4, 0.601 |
| stress, up to 570 Hz/s | +10 dB | 4/4 | 4/4 | 4/4 | 2/4, 0.036 |
| stress, up to 570 Hz/s | 0 dB | 3/4, 0.009 | 4/4 | 4/4 | 3/4, 0.027 |

The stress row was at first required to be exact and failed 5 of 32 cases. It was then moved out of the
"must be exact" set, because it drifts about three times faster than a real pass: the steepest rate at
435 MHz is about v^2 f / (h c), 170 Hz/s at 500 km. The 200 Hz/s row was added in its place.

Also tested: Farnsworth spacing, 12 % timing jitter, SOS and prosigns, a speed change between
transmissions, a strong sweeping carrier, and 5 minutes of pure noise (no output).

### Streaming (`test_stream.py`)

- Same text as sent for five sample rates and for chunks from 3 ms to 10 s.
- A finished segment comes out 4.2 and 4.5 s after the sender stops (it waits for 3.5 s of silence).
  `partial()` gives the text so far during the transmission.
- About 3 minutes without a pause is cut at word gaps and nothing is lost.
- Cost: 0.05 to 0.09 CPU seconds per second of audio.

### Real beacons (`test_real.py`; recordings are not in git)

| Observation | Satellite | Read (examples) | Confirmed? |
|---|---|---|---|
| 15714351 | KOSEN-1 | `JR5YGJ KOSEN-1` three times, `S1 56 23 94 3C` | **Yes**: catalogue lists JR5YGJ |
| 15708580 | SEEDS II | `JQ1YGU SEEDS G4 348FE4C4 ... 007 000 000 7C3 750 88F 82C ...` | **Yes**: satellite name; SatNOGS's own decode of the same pass has `JQ1YGU` and the same number groups |
| 15708579 | XI-IV | `UT1WWW.SPACE.T.U-TOKYO.AC.JP` | **Yes**: the web address the catalogue lists for it |
| 15714952 | XI-IV | the same address, `UT3E0AA003B`, `UT43B4300` | **Yes**: as above |
| 15714968 | XI-IV | `UT201FDFF`, `UT3E0AA003B`, `UT43B4300` | **Yes**: same strings at the same moments as 15714952, from another station of the same owner at the same site |
| 15708571 | CUTE-1.7+APD II | `CUTE 87 CB AC 92 3C 30 2D 84 42 32 17` | **Name yes**, four times. The hex values are not checked against anything |
| 15701500 | XI-V | `XIV57DE6N MI E ...` (conf 0.63) | **No**: `XIV` fits the name, the rest is damaged (6 dB) |
| 15701497 | STARS (KUKAI) | `T3 75 A0 FI ...` (conf 0.71) | **No**: weak; the callsign JR5YBO was never read |

So six of eight recordings are confirmed, from four different satellites. Confirmed means the
quoted text; weaker stretches of the same recordings contain errors (for example
`S2 1D 00 00 MW0`, almost certainly `00`), and single telemetry digits should not be trusted alone.

SatNOGS's own decoded text for these passes is mostly E/I/S strings, so it was usable as a
reference only for 15708580 (for KOSEN-1 it has the damaged `OREYGJ KOETNP`). 32 of those small files were downloaded to `data/morse_ref/`.

### Not Morse

On the 18 FM and AFSK recordings the decoder produced 2 segments, with conf 0.52 and 0.69.

## Limits

- One tone at a time: with two Morse signals at once, only the better one is read.
- Below about -3 dB (2500 Hz) errors rise quickly, first at higher speeds.
- Word gaps are the least reliable part; streaming sometimes adds or loses one in a weak signal.
- `conf` can be high for text with a wrong character: `S2 1D 00 00 MW0` scored 0.94. Two unconfirmed
  decodes scored up to 0.71.
- Hand-sent Morse was only simulated (timing jitter), never tested on a real operator.
- Speeds were tested from 10 to 25 wpm. The search covers roughly 4 to 38 wpm (faster keying can come out as short wrong text with high confidence).

## Not done

- No live receiver was connected; streaming was tested with files.
- No meaning is given to beacon fields (voltages, temperatures).
