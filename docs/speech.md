# comms.speech: speech to text

Turns voice in a recording or a live stream into text, on this computer, for free, with no audio sent anywhere.
Machine transcription: **it is often wrong in the details, including callsigns, and must be labelled so.**

- **Default model: Cohere Transcribe 2.0 Nano** (450M parameters, Apache-2.0, released December 2026). The owner
  confirmed on 23 Dec 2026 that this is the model meant by "transcribe 2" and "nano".
- Fallback if it cannot be loaded: faster-whisper `small`. The `model` field of the output says which one ran.
- On real SO-50 and ISS audio Nano was clearly better than Whisper small/base, faster, and silent on noise.

## Run

```
P=.venvs/speech/bin/python
$P -m comms.speech FILE.ogg [--start s --end s]         # one JSON object, format of docs/comms-format.md
$P -m comms.speech FILE.ogg --keep-dropped              # also what the guard refused, and why
$P -m comms.speech --stream FILE.ogg --chunk 2          # simulated live feed, one JSON line per segment
... | $P -m comms.speech --stream - --rate 16000        # live: raw 16-bit mono on stdin
```

`--model cohere-nano|small|base|moonshine-small` (or env `AOSLOS_SPEECH_MODEL`, read by the command line only), `--min-conf`, `--lang en`,
env `AOSLOS_SPEECH_THREADS` (default 4). From Python: `speech.transcribe(path)`, `speech.Streamer().feed(samples)`.

Install: `uv venv .venvs/speech`, then `uv pip install --python .venvs/speech/bin/python faster-whisper transformers
torch av scipy librosa soundfile` and for tests `pytest jiwer pyarrow`. Used here: faster-whisper 1.2.1, transformers 5.27.1,
torch 2.16.0. The default torch wheel pulls several GB of CUDA libraries that are not needed; use PyTorch's CPU index.
Weights download on first use (Nano: 0.9 GB) into `~/.cache/huggingface`.

Extra fields beyond the contract: `stats` (always), `dropped` (with `--keep-dropped`), `delay_s` (stream from a file).
**`lang` is `"und"` with Nano**: that model does not report the language it heard. Whisper does.

## How it works

1. **Find the overs.** An FM receiver without squelch gives loud noise until a carrier appears, then the noise drops.
   The module looks for that drop (6 dB or more in the 4.5-7.5 kHz band). Audio without such noise goes through Silero
   voice detection. The usual voice filter alone is not enough: on the FM recordings, **Silero (threshold 0.35)
   found nothing at all, also in the ISS recording where a contact is clearly readable.**
2. **Band-pass** 250-3400 Hz and transcribe each over.
3. **Guard.** Dropped, not shown: confidence under the model's threshold, overs shorter than 1.5 s, high no-speech
   probability, repetition loops, impossible speed, and known subtitle phrases ("Thanks for watching").

Confidence is the model's mean word (token) probability. It is not the chance that the sentence is right: wrong lines
below have 0.72-0.92.

## Candidates for "transcribe 2" and "nano"

From the makers' pages, read 23 Dec 2026, unless marked [S] (secondary article).

| Model | Licence | Size | Where it runs | Streaming | Benchmarked here |
|---|---|---|---|---|---|
| **Cohere Transcribe 2.0 Nano** | Apache-2.0 | 450M | local; also Cohere API | not native; we feed it overs | yes, **chosen** |
| Cohere Transcribe 2.0 | Apache-2.0 | 2B | local; also Cohere API | not native | no: about 4 times larger, too heavy next to the rest on this laptop |
| faster-whisper small / base | MIT | 484 / 145 MB files | local | no; we feed it overs | yes |
| Moonshine Streaming small | MIT | 123M, English only | local | yes by design, but not efficient in transformers | yes (not in streaming mode) |
| Voxtral Mini Transcribe 2 (Mistral) | closed | not stated | paid API, $0.003/min | no | no: paid |
| Voxtral Realtime (Mistral) | Apache-2.0 | about 4B | local or API, $0.006/min | yes, under 200 ms | no: too large for this CPU |
| Nemotron Speech Streaming 0.6B (NVIDIA) | NVIDIA Open Model License | 600M, English only | local; page lists GPUs, not CPUs | yes, 80 ms-1.1 s | no: not tried |
| Phonon Nano (Fermion) [S] | own community licence, not open source | 8.4 MB, English only | public package only for Apple computers | not stated | no: licence and platform |
| VoxNexus 24M [S] | own licence, non-commercial without registration | 24M, English | local | yes, 0.96 s | no: licence |
| gpt-4o-mini-transcribe (OpenAI) | closed | not stated | paid API | not checked | no: paid |

Sources: [Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano), [Transcribe 2.0](https://huggingface.co/CohereLabs/cohere-transcribe-2.0),
[Cohere docs](https://docs.cohere.com/docs/transcribe), [Moonshine](https://huggingface.co/moonshine-ai/moonshine-streaming-small),
[Voxtral](https://mistral.ai/news/voxtral-transcribe-2), [Nemotron](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b),
[Phonon](https://www.i-scoop.eu/phonon-nano/), [VoxNexus](https://ibl.ai/blog/voxnexus-24m-speech-model-beats-whisper-turbo-what-it-measured.md),
[OpenAI](https://developers.openai.com/api/docs/models/gpt-4o-mini-transcribe).

## Benchmark

CPU: Intel i3-1125G4 (8 threads, 4 used), no GPU. `calibrate.py` ran all four models one after the other.

**Read speech put into real satellite noise** (24 LibriSpeech clips; noise from a real SO-50 recording; open-squelch
noise before and after). Mean word error rate **before the guard**, calibration half / held-out half of the clips:

| Signal to noise | Nano | Whisper small | Whisper base | Moonshine small |
|---|---|---|---|---|
| 20 dB | **0.04 / 0.03** | 0.10 / 0.08 | 0.14 / 0.20 | 0.13 / 0.16 |
| 10 dB | **0.10 / 0.11** | 0.25 / 0.22 | 0.47 / 0.38 | 0.37 / 0.45 |
| 5 dB | **0.23 / 0.23** | 0.47 / 0.53 | 0.76 / 0.57 | 0.65 / 0.69 |
| 0 dB | **0.49 / 0.57** | 0.85 / 0.91 | 1.07 / 0.96 | 0.95 / 0.94 |

This is an easier test than real traffic: clear readers, plain English, no fading, no two people at once. LibriSpeech is
also a standard public set the models may have been tuned on, so trust the ranking more than the numbers.

**Invented text on audio without voice** (19 non-voice recordings, plus 54 noise windows of 20 s given to the model whole):

| | Nano | Whisper small | Whisper base | Moonshine small |
|---|---|---|---|---|
| model outputs with text, before the guard | 1 of 88 | **108 of 109** | 77 of 101 | 0 of 88 |
| after the guard: recordings / windows with text | 0/19, 0/54 | 0/19, 0/54 | 0/19, 0/54 | 0/19, 0/54 |

Correction made after seeing results: the first set had 64 windows, and Nano wrote text in two of them. Both came from
SO-50 passes in which people do talk (one gives the same locator as the transcript below), so all recordings of
such passes were removed from the negatives. With them counted, Nano has 2 windows with text before the guard and 1 after.

**Thresholds** (`MIN_CONF`): Nano 0.70, Whisper 0.55, Moonshine 0.60, picked on the calibration half. No threshold separates
right from wrong for Whisper on real audio: its correct ISS line scored 0.53 and an invented one in the same recording 0.54.
The 1.5 s minimum was set after seeing invented words in short bursts of recording 15699821, so it is not tested on held-out data.

**Speed.** Other builders were loading the machine, so compare CPU time; wall times are pessimistic.

| | Nano | Whisper small | Whisper base | Moonshine small |
|---|---|---|---|---|
| CPU seconds per second of audio (read speech) | 0.61 | 1.79 | 0.70 | 0.65 |
| wall seconds per second of audio (read speech, load 10-20) | 0.20 | 0.53 | 0.21 | 0.27 |

Nano over all 34 recordings (13,214 s, mostly noise that is skipped): 90 s wall at load 6-10. Peak memory 3.6 GB while
loading; loading took 10 s at high load. Keep it loaded (`server/worker.py` does).

**Streaming**, SO-50 recording 15699821 (664 s). The delay runs from the end of an over to its text, computed as waiting for the
chunk plus processing. The file was fed faster than real time; no real live stream was tested.

| Model, chunk | Real-time factor | Median delay | Longest |
|---|---|---|---|
| Nano, 1 s (load about 7) | 0.023 | 1.5 s | 2.3 s |
| Nano, 3 s (load about 7) | 0.023 | 2.7 s | 3.6 s |
| Nano, 2 s (load about 15) | 0.078 | 4.7 s | 6.2 s |
| Whisper small, 2 s (load about 12) | 0.228 | 9.1 s (only 3 segments kept) | 10.8 s |

An over is transcribed when it ends, or after 8 s if it goes on, so text for a long over comes in pieces. The cut can
fall inside a word and costs accuracy (one piece became "Twenty-six."). There is no word-by-word output.

## Real voice recordings

What people said is not printed here: the repo is public and permanent, and the speakers did not agree to it. Full
transcripts: `python tests/speech/transcripts.py`, which writes `data/speech/transcripts_cohere-nano.txt` (not in git). Nobody has
listened to the recordings yet, so the notes below compare models and are not ground truth.

| Recording | Result |
|---|---|
| 15701964 ISS | one line at 0.92: a station saying it listens on the ISS. Nano wrote the callsign in two different ways in the same line |
| 15701494, 15714697, 15714689 SO-50 | nothing above the 6 dB gate (the activity detector finds 11 faint carriers in the first) |
| 15701319 ISS, 15699829 and 15714735 ASRTU-1 | nothing above the gate |
| 15699821 SO-50 (extra) | the best one: 9 lines at 0.72-0.94 with normal contact phrases (73, 59, a locator) and one callsign that keeps coming back, so real traffic; two of the lines are not to be believed |
| 15713407 and 15714267 SO-50 (extra) | 5 lines at 0.79-0.93, partly right, with invented parts |
| 15713396, 15714275, 15713401, 15699820 SO-50, 15712695 (extra) | no text kept |
| 19 fixtures without voice | no text kept |

Typical errors: the French prefix F5 becomes "Florida 5", "Florina 5" or "Arena 5"; "Radio" is written for the letter R.
On weak voice Whisper small invents whole sentences, some of them alarming. **Never scan dropped text for calls for help.**

## Tests

```
.venvs/speech/bin/python -m pytest tests/speech -q                  # 33 passed (23 Dec 2026)
.venvs/speech/bin/python -m pytest tests/speech -q -m "not model"   # 21 logic tests, 3 s
.venvs/speech/bin/python tests/speech/calibrate.py --model small    # 10-35 min per model on a loaded machine
.venvs/speech/bin/python tests/speech/sweep.py                      # threshold tables, calibration and held-out
.venvs/speech/bin/python tests/speech/show.py small                 # everything a model wrote, before the guard
.venvs/speech/bin/python tests/speech/transcripts.py                # transcripts of all 34 recordings
```

Tests that need git-ignored data are skipped without it. Also run by hand: `server/worker.py` with a wav segment, raw audio on
stdin, and the fallback with the default model missing. The fallback works, but Whisper small then drops the ISS contact.

## Limits and what is not done

- Only 4 recordings with readable voice were found, 3 of them SO-50 on one day. That is a small sample with no reference
  transcripts, so there is **no word error rate for real satellite traffic**. A person should listen and correct the transcripts.
- **Weak voice under the carrier gate (less than 6 dB quieting) is missed, and that is a lot.** Of the stretches `comms.activity` calls
  voice in four SO-50 recordings, the gate covers 0 of 36 s (15713401), 0 of 55 s (15714275), 6 of 113 s (15713396) and 84 of 145 s
  (15699821). The live server avoids this by cutting out the detector's segments and passing them whole.
- **Doubtful text passes the guard on such short cuts.** The same cut can give a line at 0.77 with 3 s of context and nothing
  without. That is why the pipeline and the live server mark every speech text as uncertain.
- The noise reference: a file gets one reference (fixed gain is assumed); live, a carrier stays recognised for up to 30 minutes.
- The gate finds a carrier, not voice. Deciding voice/Morse/data is the job of `comms.activity`.
- SSB voice (QO-100) has no such noise drop and goes through Silero. Not tested: no recording was available.
- Nano offers word timestamps; not used, times are those of the whole over. It covers 14 languages, Polish included.
