"""How often does the land match accept a wrong place? Slides each real picture along other parts of the orbit.

Run: .venvs/images/bin/python tests/images/false_matches.py"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from interp import images as im  # noqa: E402

for o in im.load_records(im.EVIDENCE):
    p = im.cached(o, im.choose(o)[0][0])
    if not p or im.quality(im.read_png(p))[1]:
        continue
    a = im.read_png(p)
    ok, tle, s, e = im.valid_mask(a), (o["tle1"], o["tle2"]), im.unix(o["start"]), im.unix(o["end"])
    true = im.fit_land(tle, (s, e), a, ok)
    wrong = [im.fit_land(tle, (s + d, e + d), a, ok, accept=False) for d in (1200, 2400, 3000, 3600, 4800, 6000, 7200, 8400, 9600, 10800, 12000)]
    wrong = [w for w in wrong if w]
    print(o["id"], "right place:", true and (true["score"], true["coast"]), "| accepted elsewhere:",
          sum(im.accept(w) for w in wrong), "of", len(wrong), "| score, coast there:", sorted([(w["score"], w["coast"]) for w in wrong], reverse=True)[:5], flush=True)
