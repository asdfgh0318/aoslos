"""Sweep the guard threshold over data/speech/calib_<model>.json (written by calibrate.py).

    .venvs/speech/bin/python tests/speech/sweep.py small base cohere-nano

For each threshold: invented segments that survive on the non-voice recordings (want 0), and on
the synthetic positives the share of clips with accepted text and the word error rate.
WER counts dropped words as deletions, so dropping everything gives WER 1.0, not 0.
"""
from __future__ import annotations
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))
from comms.speech import judge  # noqa: E402
from calibrate import HEARD_VOICE  # noqa: E402

THRESHOLDS = [0.0, 0.4, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9]


def norm(t: str) -> str:
    t = t.lower().replace("mr.", "mister").replace("mrs.", "missus").replace("-", " ")
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return " ".join(t.split())


def wer(ref: str, hyp: str) -> float:
    import jiwer
    r, h = norm(ref), norm(hyp)
    if not r:
        return 0.0 if not h else 1.0
    if not h:
        return 1.0
    return jiwer.wer(r, h)


def passing(raw, t):
    return [s for s in raw if judge(s, min_conf=t)[1] is None]


def table(d, half):
    """half 0 = calibration, 1 = held-out: every other LibriSpeech clip, and the 1st / 2nd noise window
    of each recording. The whole-file negatives ("neg") are the same recordings in both."""
    ids = sorted({p["id"] for p in d.get("pos", [])})
    keep = set(ids[half::2])
    pos = [p for p in d.get("pos", []) if p["id"] in keep]
    win = [w for w in d.get("negwin", []) if w["k"] == half]
    neg = d.get("neg", [])
    rows = []
    for t in THRESHOLDS:
        by = {}
        for p in pos:
            hyp = " ".join(s["text"] for s in passing(p["raw"], t))
            b = by.setdefault(p["snr_db"], [0, 0, 0.0])
            b[0] += 1
            b[1] += bool(hyp.strip())
            b[2] += wer(p["ref"], hyp)
        rows.append((t, sum(bool(passing(x["raw"], t)) for x in neg), len(neg),
                     sum(bool(passing(x["raw"], t)) for x in win), len(win), by))
    return rows


def main():
    for m in sys.argv[1:] or ["cohere-nano", "small", "base", "moonshine-small"]:
        f = ROOT / "data" / "speech" / f"calib_{m}.json"
        if not f.exists():
            print(m, "no calibration file")
            continue
        d = json.loads(f.read_text())
        d["negwin"] = [w for w in d.get("negwin", []) if w["id"] not in HEARD_VOICE]
        allseg = [s for g in ("neg", "negwin") for x in d.get(g, []) for s in x["raw"]]
        texty = [s for s in allseg if judge(s, min_conf=0)[1] != "empty"]
        sp = sum(p["stats"]["audio_s"] for p in d.get("pos", [])) or 1
        print(f"== {m}: unguarded, {len(texty)} of {len(allseg)} model outputs on non-voice audio contain text; "
              f"on read speech {sum(p['stats']['wall_s'] for p in d.get('pos', [])) / sp:.3f} s wall and "
              f"{sum(p['stats']['cpu_s'] for p in d.get('pos', [])) / sp:.3f} s CPU per s of audio; load {d.get('load_s')} s")
        for half, label in ((0, "calibration"), (1, "held-out")):
            print(f"  {label}: threshold | non-voice files with text | noise windows with text | per SNR: clips with text, WER")
            for t, nf, n, nw, w, by in table(d, half):
                print(f"  {t:.2f} | {nf}/{n} | {nw}/{w} | " + "  ".join(
                    f"{k:.0f}dB {b[1]}/{b[0]} {b[2] / b[0]:.2f}" for k, b in sorted(by.items(), reverse=True)))


if __name__ == "__main__":
    main()
