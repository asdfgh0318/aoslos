"""End-to-end demo: start the live server, subscribe to /events, replay a real SatNOGS recording into
/ingest at real time, and measure how late each event arrives at the subscriber.

  .venvs/live/bin/python tests/live/e2e_replay.py --fixture 15701964 --start 80 --max-s 60 [--speed 1] [--stub]

Delay = arrival time at the WebSocket subscriber - (wall time the feeder sent sample 0 + end of the
segment in stream time). Feeder and subscriber run on the same machine, so one clock.
"first" = the ?early=1 detection message, "final" = the event with text. Load average is printed because the
speech model competes with whatever else runs on the machine. Writes the events to data/live/e2e_<fixture>.json (git-ignored) and prints a table.
"""
from __future__ import annotations
import argparse, asyncio, json, os, socket, subprocess, sys, time
from pathlib import Path
import websockets

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from server import feed  # noqa: E402

PY = str(ROOT / ".venvs/live/bin/python")


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


async def wait_up(port, timeout=20):
    t = time.time()
    while time.time() - t < timeout:
        try:
            r, w = await asyncio.open_connection("127.0.0.1", port); w.close(); return
        except OSError:
            await asyncio.sleep(0.2)
    raise RuntimeError("server did not start")


async def main(a):
    port = a.port or free_port()
    env = {**os.environ, "AOSLOS_INGEST_OPEN": "1"}
    if a.stub:
        env["AOSLOS_FORCE_STUB"] = "1"
    srv = subprocess.Popen([PY, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1", "--port", str(port),
                            "--log-level", "warning"], cwd=ROOT, env=env)
    got = []
    try:
        await wait_up(port)
        async with websockets.connect(f"ws://127.0.0.1:{port}/events?early=1") as sub:
            async def listen():
                async for m in sub:
                    got.append((time.time(), json.loads(m)))
            lt = asyncio.create_task(listen())
            t_send0 = time.time()
            src = [a.file, "--meta", json.dumps({"mode": a.mode, "sat_name": "demo (synthetic mix)",
                                                    "source": "tests/live/make_demo.py"})] if a.file \
                else ["", "--fixture", str(a.fixture)]
            args = src + ["--start", str(a.start), "--max-s", str(a.max_s), "--speed", str(a.speed),
                          "--url", f"ws://127.0.0.1:{port}/ingest", "--wait", "600"]
            await asyncio.to_thread(feed.main, args)
            t_done = time.time()
            await asyncio.sleep(1.0)
            lt.cancel()
        status = json.loads(subprocess.run(["curl", "-s", f"http://127.0.0.1:{port}/api/status"],
                                           capture_output=True, text=True).stdout or "{}")
        recent = json.loads(subprocess.run(["curl", "-s", f"http://127.0.0.1:{port}/api/events?limit=5"],
                                           capture_output=True, text=True).stdout or "{}")
    finally:
        srv.terminate(); srv.wait(10)

    first = {e["id"]: t for t, e in got if e.get("pending")}      # detection, before interpretation
    withdrawn = [e["id"] for _, e in got if e.get("withdrawn")]
    got = [(t, e) for t, e in got if not e.get("pending") and not e.get("withdrawn")]
    rows = []
    print(f"load average {os.getloadavg()[0]:.1f} on {os.cpu_count()} cores, speech model {os.environ.get('AOSLOS_SPEECH_MODEL') or 'module default'}")
    print(f"{a.file or 'fixture ' + str(a.fixture)}  clip {a.start}-{a.start + a.max_s} s  speed {a.speed}  "
          f"feed took {t_done - t_send0:.1f} s  interpreters {status.get('interpreters')}")
    print(f"{'seg (s)':>13} {'kind':7} {'trig':8} {'snr':>5} {'first':>6} {'final':>6} {'interp':>6}  {'interpreters':40} text")
    for t_arr, e in got:
        end = e["stream_start_s"] + e["duration_s"]
        delay = t_arr - (t_send0 + end / a.speed)
        e["_measured_delay_s"] = round(delay, 2)
        e["_measured_first_s"] = round(first[e["id"]] - (t_send0 + end / a.speed), 2) if e["id"] in first else None
        rows.append(e)
        used = ",".join(f"{k}={v[:12]}" for k, v in e["interpreters"].items())
        print(f"{e['stream_start_s']:6.1f}-{end:6.1f} {e['kind']:7} {e['trigger']:8} {e['snr_db']:5.1f} "
              f"{e['_measured_first_s'] if e['_measured_first_s'] is not None else -1:6.2f} {delay:6.2f} {e['interpret_s']:6.2f}  {used[:40]:40} {e['text'][:90]!r}"
              f"{'  HELP ' + str(e['help_terms']) if e['help'] else ''}{'  ' + str(e['callsigns']) if e['callsigns'] else ''}")
    if rows:
        d = sorted(r["_measured_delay_s"] for r in rows)
        f1 = sorted(r["_measured_first_s"] for r in rows if r["_measured_first_s"] is not None)
        if f1:
            print(f"detection message: min {f1[0]:.2f}  median {f1[len(f1) // 2]:.2f}  max {f1[-1]:.2f} s after the signal ended")
        print(f"final events {len(rows)} (withdrawn {len(withdrawn)})  delay min {d[0]:.2f}  median {d[len(d) // 2]:.2f}  max {d[-1]:.2f} s")
    else:
        print("NO EVENTS ARRIVED")
    print(f"/api/events returned {len(recent.get('events', []))} recent events")
    out = ROOT / "data/live"; out.mkdir(parents=True, exist_ok=True)
    name = Path(a.file).stem if a.file else str(a.fixture)
    f = out / f"e2e_{name}{'_stub' if a.stub else ''}.json"
    f.write_text(json.dumps({"fixture": a.file or a.fixture, "start": a.start, "max_s": a.max_s, "speed": a.speed,
                             "status": status, "events": rows}, indent=1))
    print("wrote", f.relative_to(ROOT))
    return 0 if rows else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--fixture", type=int, default=15701964)
    p.add_argument("--file", default="", help="replay this file instead of a fixture (e.g. data/live/demo_voice.wav)")
    p.add_argument("--mode", default="FM", help="mode in the meta when --file is used (FM, CW, ...)")
    p.add_argument("--start", type=float, default=80)
    p.add_argument("--max-s", type=float, default=60)
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--stub", action="store_true")
    sys.exit(asyncio.run(main(p.parse_args())))
