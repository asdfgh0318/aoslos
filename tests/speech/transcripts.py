"""Transcribe every fixture and every extra voice recording with one model, at the final settings.

    .venvs/speech/bin/python tests/speech/transcripts.py [model]

Writes data/speech/transcripts_<model>.txt (git-ignored: full callsigns) with kept and dropped text.
"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
from comms import speech  # noqa: E402
import calibrate  # noqa: E402

m = sys.argv[1] if len(sys.argv) > 1 else "cohere-nano"
speech.get_model(m)
neg, voice = calibrate.fixtures()
out, tot = [], [0.0, 0.0, 0.0]
for r in voice + neg:
    d = speech.transcribe(str(ROOT / r["file"]), model=m, keep_dropped=True)
    st = d["stats"]
    tot = [tot[0] + st["audio_s"], tot[1] + st["wall_s"], tot[2] + st["cpu_s"]]
    out.append(f"{r['id']} {r['mode']} {r['sat']} | {r['tx']} | {r['station']} | {st['audio_s']} s, "
               f"{st['regions']} regions ({st['region_s']} s), rtf {st['rtf']}")
    for s in d["segments"]:
        out.append(f"    KEPT    {s['start']:6.1f}-{s['end']:6.1f} {s['conf']:.2f} {s['text']}")
    for s in d["dropped"]:
        if s["why"] != "empty":
            out.append(f"    dropped {s['start']:6.1f}-{s['end']:6.1f} {s['conf']:.2f} {s['why']}: {s['text'][:200]}")
    print(out[-1], flush=True)
out.append(f"total: {tot[0]:.0f} s audio, {tot[1]:.0f} s wall, {tot[2]:.0f} s CPU")
(ROOT / "data" / "speech" / f"transcripts_{m}.txt").write_text("\n".join(out) + "\n")
