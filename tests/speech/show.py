"""Print what each model wrote on the voice recordings (and text it invented on the others).

    .venvs/speech/bin/python tests/speech/show.py cohere-nano small   # reads data/speech/calib_<model>.json
"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from comms.speech import MIN_CONF, judge  # noqa: E402

for m in sys.argv[1:] or ["cohere-nano"]:
    d = json.loads((ROOT / "data" / "speech" / f"calib_{m}.json").read_text())
    for g in ("voice", "neg", "negwin"):
        for x in d.get(g, []):
            segs = [(s, *judge(s, min_conf=MIN_CONF[m])) for s in x["raw"]]
            segs = [z for z in segs if z[2] != "empty"]
            print(f"{m} {g} {x['id']} {x['sat']}: {x['stats']['regions']} regions, {len(segs)} with text")
            for s, conf, why in segs:
                print(f"    {s['start']:6.1f}-{s['end']:6.1f} {conf:.2f} {'KEPT' if why is None else why:14s} {s['text'][:240]}")
