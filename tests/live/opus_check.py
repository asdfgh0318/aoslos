"""Does Opus at node-agent bitrates hurt the interpreters? Encode/decode three clips and compare what is found.

  .venvs/speech/bin/python tests/live/opus_check.py encode   (needs PyAV, numpy, soundfile)
  .venvs/live/bin/python   tests/live/opus_check.py detect   (activity + Morse)
Files go to data/live/opus/ (git-ignored). Results: docs/node-agent.md."""
import sys
from pathlib import Path
import numpy as np
import soundfile as sf
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data/live/opus"
RATES = (48, 32, 24, 16)


def encode():
    import av
    OUT.mkdir(parents=True, exist_ok=True)
    x, sr = sf.read(ROOT / "data/fixtures/audio/FM_15701964.ogg", start=80 * 48000, stop=140 * 48000, dtype="float32")
    assert sr == 48000, sr
    from scipy.signal import resample_poly
    sf.write(OUT / "iss-pcm.wav", resample_poly(x, 1, 3), 16000, subtype="PCM_16")
    for n in ("voice", "morse"):
        (OUT / f"{n}-pcm.wav").write_bytes((ROOT / f"data/live/demo_{n}.wav").read_bytes())
    for n in ("iss", "voice", "morse"):
        x, sr = sf.read(OUT / f"{n}-pcm.wav", dtype="int16")
        for r in RATES:
            f = OUT / f"{n}-{r}k.opus"
            with av.open(str(f), "w", format="ogg") as c:
                s = c.add_stream("libopus", rate=16000, layout="mono", options={"application": "audio", "vbr": "off"})
                s.codec_context.bit_rate = r * 1000
                rs = av.AudioResampler(format=s.codec_context.format or "s16", layout="mono", rate=16000)
                fr = av.AudioFrame.from_ndarray(x[None, :], format="s16", layout="mono"); fr.sample_rate = 16000
                fifo = av.AudioFifo()
                for q in rs.resample(fr):
                    fifo.write(q)
                while (q := fifo.read(320)) is not None:       # 20 ms frames
                    for p in s.encode(q):
                        c.mux(p)
                for p in s.encode(None):
                    c.mux(p)
            y = []
            with av.open(str(f)) as c:
                rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
                for q in c.decode(audio=0):
                    y += [z.to_ndarray().reshape(-1) for z in rs.resample(q)]
            sf.write(OUT / f"{n}-{r}k.wav", np.concatenate(y), 16000, subtype="PCM_16")
            print(n, r, "kbit/s nominal,", round(f.stat().st_size * 8 / (len(x) / 16000) / 1000, 1), "in the file")


def detect():
    from comms import activity, morse
    for r in ("pcm", *(f"{r}k" for r in RATES)):
        for n in ("iss", "voice"):
            print(r, n, [(s["start"], s["end"], s["kind"]) for s in activity.detect(str(OUT / f"{n}-{r}.wav"), mode="fm")["segments"]])
        print(r, "morse", [(s["text"], s["conf"]) for s in morse.decode(str(OUT / f"morse-{r}.wav"))["segments"]])


{"encode": encode, "detect": detect}[sys.argv[1]]()
