"""Build two demo recordings with KNOWN content for the live end-to-end test (made here, never transmitted).

  .venvs/speech/bin/python tests/live/make_demo.py

data/live/demo_voice.wav  real SO-50 FM noise (fixture 15714689, no signal in it) with three LibriSpeech
                          read-speech clips inserted the way an FM repeater sounds: the noise quiets by
                          20 dB and band-passed speech appears at +10 dB over the remaining noise.
data/live/demo_morse.wav  real CW receiver noise (fixture 15701500, a part with no beacon) with keyed
                          "SOS SOS DE SP5XYZ" and later "CQ DE SP5XYZ" at 700 Hz, 18 wpm.
data/live/demo_truth.json what is where, for checking the events.
LibriSpeech dummy subset: data/speech/librispeech_dummy (downloaded by the speech builder; CC BY 4.0).
"""
import io, json, sys
from pathlib import Path
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import synth  # noqa: E402


def load16k(path, start=0.0, max_s=0.0):
    from scipy.signal import resample_poly
    info = sf.info(path)
    a = int(start * info.samplerate)
    x, sr = sf.read(path, start=a, stop=a + int(max_s * info.samplerate), dtype="float32", always_2d=True)
    return (resample_poly(x.mean(1), 1, sr // SR) * 32767).astype(np.int16)

SR = 16000
OUT = ROOT / "data/live"
LIBRI = ROOT / "data/speech/librispeech_dummy/clean/validation-00000-of-00001.parquet"


def bandpass(x, lo=300, hi=3000):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def libri(ids):
    import pyarrow.parquet as pq, av
    rows = {r["id"]: r for r in pq.read_table(LIBRI).to_pylist()}
    keys = sorted(rows)
    out = []
    for i in ids:
        r = rows[keys[i]]
        c = av.open(io.BytesIO(r["audio"]["bytes"]))
        a = np.concatenate([f.to_ndarray().reshape(-1) for f in c.decode(audio=0)]).astype(np.float32)
        if np.abs(a).max() > 2:
            a = a / 32768.0
        out.append((r["id"], r["text"], a))
    return out


def bp(x):
    return float(np.mean(bandpass(x) ** 2))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    truth = {"voice": [], "morse": []}
    # --- voice over real FM noise -------------------------------------------------------------
    noise = load16k(str(ROOT / "data/fixtures/audio/FM_15714689.ogg"), start=20, max_s=75).astype(np.float32) / 32768
    t = 8.0
    for uid, text, a in libri([0, 3, 7]):
        a = a[: int(14 * SR)]
        sp = bandpass(a)
        i, j = int(t * SR), int(t * SR) + len(sp)
        noise[i:j] *= 10 ** (-20 / 20)
        k = np.sqrt(bp(noise[i:j]) * 10 ** (10 / 10) / max(bp(sp), 1e-12))
        noise[i:j] += k * sp
        truth["voice"].append({"start": round(t, 2), "end": round(j / SR, 2), "text": text, "libri_id": uid})
        t = j / SR + 8.0
        if t > 60:
            break
    noise = noise[: int((t + 2) * SR)]
    noise = 0.9 * noise / np.abs(noise).max()
    sf.write(OUT / "demo_voice.wav", noise, SR, subtype="PCM_16")
    # --- Morse over real CW receiver noise ------------------------------------------------------
    cw = load16k(str(ROOT / "data/fixtures/audio/CW_15701500.ogg"), start=100, max_s=60).astype(np.float32) / 32768
    lvl = np.sqrt(np.mean(bandpass(cw, 500, 900) ** 2))
    for t0, msg in ((8.0, "SOS SOS DE SP5XYZ"), (35.0, "CQ DE SP5XYZ")):
        m = synth.morse(msg, wpm=18, tone=700, amp=1.0)
        m = m * lvl * 10 ** (20 / 20) / np.sqrt(np.mean(m[m != 0] ** 2))
        i = int(t0 * SR)
        cw[i:i + len(m)] += m
        truth["morse"].append({"start": t0, "end": round(t0 + len(m) / SR, 2), "text": msg})
    cw = 0.9 * cw / np.abs(cw).max()
    sf.write(OUT / "demo_morse.wav", cw, SR, subtype="PCM_16")
    (OUT / "demo_truth.json").write_text(json.dumps(truth, indent=1))
    print(json.dumps(truth, indent=1))


if __name__ == "__main__":
    main()
