"""Run the detector on all fixture recordings and cross-check with decoded-frame evidence.

    .venvs/activity/bin/python tests/activity/eval_fixtures.py [--segments] [--auto]

By default the regime comes from the transmitter mode in the catalogue; --auto detects it from audio.
Frame times are the timestamps in the SatNOGS demoddata file names, i.e. when the station's decoder
wrote the frame. That is evidence that something was received at about that time, not a ground truth:
the clock offset is unknown (a few seconds) and frames missed by the decoder are not listed.
"""
import datetime as dt
import json
import pathlib
import re
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from comms.activity import detect, regime_for_mode  # noqa: E402

TOL = 5.0  # s


def frame_times():
    out = {}
    for m in ("CW", "FM", "AFSK"):
        obs = json.loads((ROOT / f"data/fixtures/observations_{m}.json").read_text())
        for o in obs:
            t0 = dt.datetime.fromisoformat(o["start"].replace("Z", "+00:00")).replace(tzinfo=None)
            ts = []
            for d in o.get("demoddata") or []:
                r = re.search(r"_(\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d)", d["payload_demod"])
                if r:
                    ts.append((dt.datetime.strptime(r[1], "%Y-%m-%dT%H-%M-%S") - t0).total_seconds())
            out[o["id"]] = sorted(ts)
    return out


def run(auto=False):
    ft = frame_times()
    rows = []
    for x in json.loads((ROOT / "data/fixtures/index.json").read_text()):
        t = time.time()
        r = detect(str(ROOT / x["file"]), "auto" if auto else regime_for_mode(x["mode"]))
        segs = r["segments"]
        times = ft.get(x["id"], [])
        kinds = {}
        for s in segs:
            k = kinds.setdefault(s["kind"], [0, 0.0])
            k[0] += 1
            k[1] += s["end"] - s["start"]
        hit = sum(any(s["start"] - TOL <= f <= s["end"] + TOL for s in segs) for f in times)
        cover = sum(min(s["end"] + TOL, r["duration_s"]) - max(s["start"] - TOL, 0) for s in segs) / r["duration_s"]
        rows.append({"x": x, "r": r, "kinds": kinds, "frames": times, "hit": hit, "cover": min(cover, 1.0),
                     "cpu": (time.time() - t) / r["duration_s"]})
    return rows


if __name__ == "__main__":
    for w in run("--auto" in sys.argv):
        x, r = w["x"], w["r"]
        k = "  ".join(f"{a} {n}x/{s:.0f}s" for a, (n, s) in sorted(w["kinds"].items())) or "(nothing)"
        print(f"{x['mode']:4} {x['id']} {x['sat'][:15]:15} {r['regime']:3} {r['duration_s']:4.0f}s  "
              f"frames near a segment {w['hit']}/{len(w['frames'])} (chance {w['cover']:.2f})  rt {w['cpu']:.3f}  {k}")
        if "--segments" in sys.argv:
            print("      frame times:", [round(f) for f in w["frames"]])
            for s in r["segments"]:
                print("     ", s)
