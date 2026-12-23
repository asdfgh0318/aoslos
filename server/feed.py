"""Feed audio into the live server as if it were live.

  python -m server.feed FILE|- [--speed 1] [--start S] [--max-s S] [--meta JSON|--fixture ID]
                        [--url ws://127.0.0.1:8766/ingest] [--token T]

FILE is anything libsndfile reads (ogg, wav, flac), resampled to 16 kHz mono; '-' reads raw int16 LE
16 kHz mono from stdin and passes each 0.5 s on as soon as it arrives (the source sets the pace, e.g.
`rtl_fm ... | sox ... | python -m server.feed -`; --start, --max-s and --speed do not apply). Files are
sent in 0.5 s chunks paced at real time (--speed 4 = four times faster, for tests only). --fixture ID fills the meta from
data/fixtures/index.json. Prints the server's closing summary as JSON.
"""
from __future__ import annotations
import argparse, asyncio, json, os, sys, time
from math import gcd
from pathlib import Path
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
import websockets

SR = 16000
ROOT = Path(__file__).resolve().parent.parent


def load16k(path, start=0.0, max_s=0.0):
    info = sf.info(path)
    a = int(start * info.samplerate)
    b = a + int(max_s * info.samplerate) if max_s else -1
    x, sr = sf.read(path, start=a, stop=None if b < 0 else b, dtype="float32", always_2d=True)
    x = x.mean(1)
    if sr != SR:
        g = gcd(sr, SR)
        x = resample_poly(x, SR // g, sr // g)
    return (np.clip(x, -1, 1) * 32767).astype("<i2")


def fixture_meta(fid: int) -> tuple[str, dict]:
    for x in json.loads((ROOT / "data/fixtures/index.json").read_text()):
        if x["id"] == fid:
            obs = next((o for o in json.loads((ROOT / f"data/fixtures/observations_{x['mode']}.json").read_text())
                        if o["id"] == fid), {})
            return str(ROOT / x["file"]), {
                "sat": obs.get("sat_id"), "station": obs.get("ground_station"),
                "norad": x["norad"], "sat_name": x["sat"], "station_name": x["station"], "freq": x["freq"],
                "mode": x["mode"], "source": f"https://network.satnogs.org/observations/{fid}/"}
    raise SystemExit(f"fixture {fid} not in data/fixtures/index.json")


async def run(a):
    meta = json.loads(a.meta)
    path = a.file
    if a.fixture:
        path, fm = fixture_meta(a.fixture)
        meta = {**fm, **meta}
    pcm = None if path == "-" else load16k(path, a.start, a.max_s)
    hdr = {"Authorization": f"Bearer {a.token}"} if a.token else None     # header, not URL: URLs get logged
    async with websockets.connect(a.url, max_size=None, additional_headers=hdr) as ws:
        await ws.send(json.dumps(meta))
        n = SR // 2
        t0 = time.time()
        while pcm is None:
            b = await asyncio.to_thread(sys.stdin.buffer.read, n * 2)
            if not b:
                break
            await ws.send(b)
        for i in range(0, 0 if pcm is None else len(pcm), n):
            wait = t0 + min(i + n, len(pcm)) / SR / a.speed - time.time()
            if wait > 0:                  # a live source can only send a chunk once its last sample exists
                await asyncio.sleep(wait)
            await ws.send(pcm[i:i + n].tobytes())
        await ws.send("end")
        try:
            summary = await asyncio.wait_for(ws.recv(), a.wait)
        except Exception:
            summary = json.dumps({"done": False})
    print(summary)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("file", nargs="?", default="")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--start", type=float, default=0.0)
    p.add_argument("--max-s", type=float, default=0.0)
    p.add_argument("--meta", default="{}")
    p.add_argument("--fixture", type=int, default=0)
    p.add_argument("--url", default="ws://127.0.0.1:8766/ingest")
    p.add_argument("--token", default=os.environ.get("AOSLOS_INGEST_TOKEN"), help="default: env AOSLOS_INGEST_TOKEN")
    p.add_argument("--wait", type=float, default=300, help="seconds to wait for the last events after 'end'")
    asyncio.run(run(p.parse_args(argv)))


if __name__ == "__main__":
    main()
