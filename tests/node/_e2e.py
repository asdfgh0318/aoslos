"""The whole chain on a made-up pass: read speech -> FM signal with Doppler -> agent -> live server -> text.
   .venvs/speech/bin/python tests/node/_e2e.py make /tmp/x 15        # writes /tmp/x.iq (carrier-to-noise 15 dB) and /tmp/x.json
   then: aoslos_node.py replay /tmp/x.iq --norad 27607 --t0 <t0 from x.json>, with the server running"""
import io, json, sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "node"), str(Path(__file__).parent)]
from _synth import signal


def main(out, snr):
    import av, pyarrow.parquet as pq
    import aoslos_node as N
    rows = {r["id"]: r for r in pq.read_table(ROOT / "data/speech/librispeech_dummy/clean/validation-00000-of-00001.parquet").to_pylist()}
    audio, on, texts, t = [np.zeros(16000 * 20)], [], [], 20.0
    for i in ("1272-128104-0000", "1272-128104-0003", "1272-128104-0007"):
        c = av.open(io.BytesIO(rows[i]["audio"]["bytes"]))
        a = np.concatenate([f.to_ndarray().reshape(-1) for f in c.decode(audio=0)]).astype(np.float32)
        a = a / np.abs(a).max()
        on.append((t - 0.3, t + len(a) / 16000 + 0.3)); texts.append(rows[i]["text"])
        audio += [a, np.zeros(16000 * 6)]
        t += len(a) / 16000 + 6
    snap = json.loads((ROOT / "web/data/snapshot.json").read_text())
    tle = next(s["tle"] for s in snap["satellites"] if s.get("norad") == 27607)
    cfg = {**N.DEFAULTS, "lat": 52.23, "lon": 21.01, "alt": 110, "satellites": [27607]}
    from datetime import datetime, timezone
    base = datetime.fromisoformat(snap["generated"]).timestamp()
    q = max(N.next_passes({27607: tle}, cfg, base), key=lambda q: q["max"])
    x = np.concatenate(audio)
    top = max(np.arange(q["start"], q["end"], 5), key=q["pass"].elevation)
    t0 = round(top - len(x) / 32000)
    signal(x, 16000, N.RTL_RATE, -N.RTL_OFFSET, lambda t: q["pass"].doppler(t, q["freq"]), t0, on, snr).tofile(out + ".iq")
    Path(out + ".json").write_text(json.dumps({"t0": datetime.fromtimestamp(t0, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "max_elevation": q["max"],
        "doppler_hz": [round(q["pass"].doppler(t0 + s, q["freq"])) for s in (0, len(x) / 16000)], "on": on, "texts": texts}, indent=1))


if __name__ == "__main__":
    main(sys.argv[2], float(sys.argv[3]))
