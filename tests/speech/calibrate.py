"""Run one speech model over the fixtures and over synthetic positives; save every raw segment.

    .venvs/speech/bin/python tests/speech/calibrate.py --model small [--clips 24] [--only neg,voice,pos]

Writes data/speech/calib_<model>.json (git-ignored). tests/speech/sweep.py reads it and sets the guard.

* neg   : recordings of NON-voice transmitters (CW beacons, AFSK packets, FM telemetry). Any text
          that survives the guard here is invented text = a false positive.
* voice : recordings of voice transmitters (SO-50, ISS repeater, OBJECT AY). No ground truth; read by
          a person in docs/speech.md.
* negwin: 20 s windows cut from every fixture except those with heard voice (HEARD_VOICE),
          transcribed WHOLE (no carrier gate, no VAD): the case of a live segment that the activity
          detector cut out wrongly. Tests the guard alone.
* pos   : LibriSpeech read speech (CC BY 4.0, 73-clip HF test sample) put into a synthetic FM pass:
          2 s open-squelch noise | speech band-limited to 300-3000 Hz over noise quieted by 20 dB,
          at a given voice-band SNR | 2 s noise. Noise is real, cut from a noise-only SO-50 recording.
"""
from __future__ import annotations
import argparse, io, json, sys, time
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from comms import speech  # noqa: E402

FIX = ROOT / "data" / "fixtures"
LIBRI = ROOT / "data" / "speech" / "librispeech_dummy" / "clean" / "validation-00000-of-00001.parquet"
NOISE_FILE = FIX / "audio" / "FM_15714689.ogg"       # SO-50 pass, noise only (no quieting at all)
# Recordings with people talking, or of the same SO-50 pass as one (15714275 = 15714267, 15713401 =
# 15713396, other stations): not usable as negatives. sweep.py filters by this list too, because the
# benchmark was run when only the first two were known; docs/speech.md shows what that changed.
HEARD_VOICE = (15701964, 15699821, 15713407, 15713396, 15713401, 15714267, 15714275)
VOICE_TX = ("Voice", "Repeater", "Transceiver")


def fixtures():
    idx = json.loads((FIX / "index.json").read_text())
    neg, voice = [], []
    for r in idx:
        if r["mode"] == "FM" and any(k in r["tx"] for k in VOICE_TX):
            voice.append(r)
        else:
            neg.append(r)
    # more recordings of voice transmitters, listed in observations_FM.json, downloaded to data/speech/audio
    for o in json.loads((FIX / "observations_FM.json").read_text()):
        f = ROOT / "data" / "speech" / "audio" / f"FM_{o['id']}.ogg"
        if f.exists():
            voice.append({"id": o["id"], "sat": {27607: "SAUDISAT 1C"}.get(o["norad_cat_id"], f"NORAD {o['norad_cat_id']}"),
                          "tx": o["transmitter_description"], "mode": "FM", "station": o["station_name"],
                          "file": str(f.relative_to(ROOT))})
    return neg, voice


def libri(n):
    import pyarrow.parquet as pq, av
    rows = pq.read_table(LIBRI).to_pylist()
    rows = sorted(rows, key=lambda r: r["id"])[:: max(1, len(rows) // n)][:n]
    out = []
    for r in rows:
        c = av.open(io.BytesIO(r["audio"]["bytes"]))
        a = np.concatenate([f.to_ndarray().reshape(-1) for f in c.decode(audio=0)]).astype(np.float32)
        if a.dtype != np.float32 or np.abs(a).max() > 2:
            a = a / 32768.0
        out.append((r["id"], r["text"], a))
    return out


def band_power(x, lo=300, hi=3000):
    P = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(len(x), 1 / speech.SR)
    return P[(f > lo) & (f < hi)].sum() / len(x)


def synth_pass(clean, noise, snr_db, rng, quiet_db=20.0):
    sp = speech.bandpass(clean, 300, 3000)
    L, pre = len(sp), 2 * speech.SR
    off = rng.integers(0, len(noise) - (L + 2 * pre))
    nz = noise[off: off + L + 2 * pre].copy()
    g = 10 ** (-quiet_db / 20)
    nz[pre: pre + L] *= g
    k = np.sqrt(band_power(nz[pre: pre + L]) * 10 ** (snr_db / 10) / max(band_power(sp), 1e-12))
    nz[pre: pre + L] += k * sp
    return (nz / np.abs(nz).max() * 0.9).astype(np.float32)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="small")
    p.add_argument("--clips", type=int, default=24)
    p.add_argument("--snrs", default="20,10,5,0")
    p.add_argument("--only", default="neg,voice,negwin,pos")
    a = p.parse_args()
    only = set(a.only.split(","))
    out_path = ROOT / "data" / "speech" / f"calib_{a.model}.json"
    res = json.loads(out_path.read_text()) if out_path.exists() else {}
    res["model"] = a.model
    neg, voice = fixtures()
    t0 = time.time()
    speech.get_model(a.model)
    res["load_s"] = round(time.time() - t0, 1)
    for group, items in (("neg", neg), ("voice", voice)):
        if group not in only:
            continue
        res[group] = []
        for r in items:
            t = time.time()
            d = speech.transcribe(str(ROOT / r["file"]), model=a.model, debug=True, min_conf=0.0)
            res[group].append({"id": r["id"], "sat": r["sat"], "tx": r["tx"], "mode": r["mode"],
                               "station": r["station"], "stats": d["stats"], "regions": d["regions"],
                               "raw": d["raw"]})
            print(group, r["id"], r["sat"], d["stats"], f"{time.time() - t:.1f}s", flush=True)
            out_path.write_text(json.dumps(res, ensure_ascii=False, indent=0))
    if "negwin" in only:
        rng = np.random.default_rng(11)
        res["negwin"] = []
        for r in neg + voice:
            if r["id"] in HEARD_VOICE:
                continue
            a_ = speech.load_audio(str(ROOT / r["file"]))
            for k in range(2):
                o = int(rng.integers(0, len(a_) - 20 * speech.SR))
                d = speech.transcribe(None, audio=a_[o: o + 20 * speech.SR], model=a.model, debug=True,
                                      min_conf=0.0, segment="whole")
                res["negwin"].append({"id": r["id"], "sat": r["sat"], "mode": r["mode"], "k": k, "offset_s": o / speech.SR,
                                      "stats": d["stats"], "raw": d["raw"]})
                print("negwin", r["id"], r["mode"], "|", " ".join(s["text"] for s in d["raw"])[:90], flush=True)
            out_path.write_text(json.dumps(res, ensure_ascii=False, indent=0))
    if "pos" in only:
        noise = speech.load_audio(str(NOISE_FILE))
        rng = np.random.default_rng(7)
        res["pos"] = []
        for cid, ref, clean in libri(a.clips):
            for snr in map(float, a.snrs.split(",")):
                x = synth_pass(clean, noise, snr, rng)
                t = time.time()
                d = speech.transcribe(None, audio=x, model=a.model, debug=True, min_conf=0.0)
                res["pos"].append({"id": cid, "snr_db": snr, "ref": ref, "speech_s": round(len(clean) / speech.SR, 2),
                                   "stats": d["stats"], "regions": d["regions"], "raw": d["raw"],
                                   "wall_s": round(time.time() - t, 2)})
                print("pos", cid, snr, d["stats"]["regions"], "|", " ".join(s["text"] for s in d["raw"])[:90], flush=True)
            out_path.write_text(json.dumps(res, ensure_ascii=False, indent=0))
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=0))
    print("wrote", out_path)


if __name__ == "__main__":
    main()
