"""Detection and classification rate against carrier-to-noise ratio (FM) and SNR (SSB), on simulated
receiver audio with real read speech (LibriSpeech dummy set under data/speech, if present).

    .venvs/activity/bin/python tests/activity/calibrate.py        (needs pyarrow for the speech set)

Each cell: 6 transmissions of 8 s in noise; "found" = a segment overlaps it by more than half,
then the share given each kind. FM noise bandwidth 16 kHz, 3 kHz deviation; no fading, no Doppler.
"""
import collections
import io
import pathlib
import sys

import numpy as np
from scipy import signal

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import synth as S  # noqa: E402
from comms.activity import ActivityDetector  # noqa: E402

SR, DUR, N, GAP = S.SR, 8.0, 6, 8.0


def speech(n):
    import pyarrow.parquet as pq
    import soundfile as sf
    t = pq.read_table(ROOT / "data/speech/librispeech_dummy/clean/validation-00000-of-00001.parquet").to_pylist()
    out = []
    for r in t:
        y, sr = sf.read(io.BytesIO(r["audio"]["bytes"]))
        if len(y) / sr >= DUR:
            y = signal.resample_poly(y[: int(DUR * sr)], SR, sr)
            y = signal.sosfilt(signal.butter(4, [300, 3000], "band", fs=SR, output="sos"), y)
            out.append(np.clip(y / np.percentile(np.abs(y), 99.5), -1, 1))
        if len(out) == n:
            return out
    return out


def segments(x, mode, params=None):
    d = ActivityDetector(SR, mode, params)
    out = []
    for i in range(0, len(x), SR):
        out += d.feed(x[i:i + SR])
    return out + d.flush()


def cell(parts, mode, level, params=None):
    spans = [(20 + i * (DUR + GAP), 20 + i * (DUR + GAP) + DUR) for i in range(len(parts))]
    total = spans[-1][1] + 5
    y = S.place(total, [(a, p) for (a, _), p in zip(spans, parts)])
    if mode == "fm":
        x = S.fm_channel(y, level, present=S.mask(total, spans))
    else:
        x = S.ssb_channel(y, level)
    segs = segments(x, mode, params)
    c = collections.Counter()
    for a, b in spans:
        ov = collections.Counter()
        for s in segs:
            ov[s["kind"]] += max(0, min(b, s["end"]) - max(a, s["start"]))
        c[ov.most_common(1)[0][0] if ov and ov.most_common(1)[0][1] > DUR / 2 else "missed"] += 1
    false = sum(not any(s["start"] < b + 1 and s["end"] > a - 1 for a, b in spans) for s in segs)
    return c, false


def sources():
    t = np.arange(int(DUR * SR)) / SR
    key = S.morse_keying("CQ DE SP5XYZ CQ DE SP5XYZ", 18)[: len(t)]
    key = np.pad(key, (0, len(t) - len(key)))
    src = {"morse": [0.7 * key * np.sin(2 * np.pi * 800 * t)] * N,
           "afsk": [0.7 * S.afsk(DUR, seed=i)[: len(t)] for i in range(N)]}
    try:
        src["speech"] = speech(N)
    except (ImportError, FileNotFoundError) as e:
        print("real speech not available:", e)
    return src, t


if __name__ == "__main__":
    params = eval(sys.argv[1]) if len(sys.argv) > 1 else None
    src, t = sources()
    for mode, levels in (("fm", (-3, 0, 3, 5, 7, 10, 15, 25)), ("ssb", (-9, -6, -3, 0, 3, 6, 10, 20))):
        s2 = dict(src)
        s2["carrier"] = [(np.zeros_like(t) if mode == "fm" else np.sin(2 * np.pi * (1000 + 5 * t) * t))] * N
        for name, parts in s2.items():
            for lv in levels:
                c, false = cell(parts, mode, lv, params)
                print(f"{mode:3} {name:8} {lv:4} dB  " + "  ".join(f"{k} {v}/{N}" for k, v in c.most_common())
                      + (f"   false segments {false}" if false else ""))
