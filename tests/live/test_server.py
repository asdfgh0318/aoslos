"""The running server over real sockets: access rules, events to several subscribers, stdin feed, backlog.
Stub interpreters only (AOSLOS_FORCE_STUB=1), so no model is needed."""
import asyncio, json, os, socket, subprocess, sys, time, urllib.request
from pathlib import Path
import numpy as np
import pytest
import websockets

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import synth  # noqa: E402


def start(**env):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    base = {k: v for k, v in os.environ.items() if not k.startswith("AOSLOS_")}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1", "--port", str(port),
                          "--log-level", "warning"], cwd=ROOT, env={**base, "AOSLOS_FORCE_STUB": "1", **env})
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            return p, port
        except OSError:
            time.sleep(0.1)
    p.kill()
    raise RuntimeError("server did not start")


@pytest.fixture
def server(request):
    p, port = start(**getattr(request, "param", {"AOSLOS_INGEST_OPEN": "1"}))
    yield port
    p.terminate(); p.wait(10)


def get(port, path):
    return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5).read())


async def refused(url, **kw):
    try:
        async with websockets.connect(url, **kw) as ws:
            await ws.send("{}")
            await asyncio.wait_for(ws.recv(), 2)
    except (websockets.exceptions.InvalidStatus, websockets.exceptions.ConnectionClosed):
        return True
    except asyncio.TimeoutError:
        return False
    return False


@pytest.mark.parametrize("server", [{}], indirect=True)
def test_ingest_closed_by_default(server):
    assert asyncio.run(refused(f"ws://127.0.0.1:{server}/ingest"))


@pytest.mark.parametrize("server", [{"AOSLOS_INGEST_TOKEN": "abc", "AOSLOS_INGEST_OPEN": "1"}], indirect=True)
def test_token(server):
    u = f"ws://127.0.0.1:{server}/ingest"
    assert asyncio.run(refused(u))
    assert asyncio.run(refused(u + "?token=wrong"))
    assert not asyncio.run(refused(u + "?token=abc"))
    assert not asyncio.run(refused(u, additional_headers={"Authorization": "Bearer abc"}))
    assert asyncio.run(refused(u, additional_headers={"Authorization": "Bearer nope"}))


def test_web_page_cannot_feed_audio(server):
    u = f"ws://127.0.0.1:{server}/ingest"
    assert asyncio.run(refused(u, origin="http://evil.example"))
    assert not asyncio.run(refused(u))


async def push(port, pcm, meta):
    async with websockets.connect(f"ws://127.0.0.1:{port}/ingest") as ws:
        await ws.send(json.dumps(meta))
        for i in range(0, len(pcm), 8000):
            await ws.send(pcm[i:i + 8000].tobytes())
        await ws.send("end")
        return json.loads(await asyncio.wait_for(ws.recv(), 30))


def test_events_reach_all_subscribers_and_http(server):
    async def go():
        u = f"ws://127.0.0.1:{server}/events"
        async with websockets.connect(u) as a, websockets.connect(u) as b:
            await asyncio.sleep(0.2)
            s = await push(server, synth.to_pcm(synth.fm_quieting(8, 5, 4)), {"mode": "FM", "sat_name": "X"})
            ea, eb = [json.loads(await asyncio.wait_for(w.recv(), 5)) for w in (a, b)]
        async with websockets.connect(u) as late:
            return s, ea, eb, json.loads(await asyncio.wait_for(late.recv(), 5))
    s, ea, eb, el = asyncio.run(go())
    assert s["done"] and s["events"] == 1 and s["dropped"] == 0 and s["errors"] == 0
    assert ea == eb and ea["live"] is True and ea["text"] == "" and ea["interpreters"]["speech"] == "missing"
    assert el["id"] == ea["id"] and el["replayed"] is True
    r = get(server, "/api/events")
    assert [e["id"] for e in r["events"]] == [ea["id"]]
    assert get(server, "/api/events?help=1")["events"] == []
    assert get(server, "/api/status")["streams"] == {}


def test_stdin_is_passed_on_while_it_is_still_open(server):
    """The event must arrive BEFORE stdin ends: a live source never ends."""
    async def go():
        async with websockets.connect(f"ws://127.0.0.1:{server}/events") as sub:
            p = subprocess.Popen([sys.executable, "-m", "server.feed", "-", "--meta", '{"mode":"FM"}', "--url",
                                  f"ws://127.0.0.1:{server}/ingest"], cwd=ROOT, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE)
            try:
                p.stdin.write(synth.to_pcm(synth.fm_quieting(8, 5, 6)).tobytes()); p.stdin.flush()
                ev = json.loads(await asyncio.wait_for(sub.recv(), 15))
                assert p.poll() is None
            finally:
                out, _ = await asyncio.to_thread(p.communicate)
            return ev, json.loads(out)
    ev, summary = asyncio.run(go())
    assert ev["live"] is True and summary["done"] is True


@pytest.mark.parametrize("server", [{"AOSLOS_INGEST_OPEN": "1", "AOSLOS_MAX_BACKLOG": "1"}], indirect=True)
def test_overload_drops_oldest_and_says_so(server):
    x = synth.to_pcm(np.concatenate([synth.fm_noise(6)] + [synth.fm_quieting(0, 3, 3, seed=k) for k in range(12)]))

    async def one_message():
        async with websockets.connect(f"ws://127.0.0.1:{server}/ingest") as ws:
            await ws.send('{"mode":"FM"}')
            for i in range(0, len(x), 400000):      # 25 s of audio per message: several segments at once
                await ws.send(x[i:i + 400000].tobytes())
            await ws.send("end")
            return json.loads(await asyncio.wait_for(ws.recv(), 30))
    s = asyncio.run(one_message())
    assert s["dropped"] > 0 and s["events"] <= s["segments"] - s["dropped"], s


def test_early_subscriber_gets_detection_then_final_with_the_same_id():
    if not (ROOT / "comms/activity.py").exists():
        pytest.skip("comms.activity not written yet")
    # real detector, but python "false" as speech/morse interpreter: the final event has no text, only its order matters
    p, port = start(AOSLOS_INGEST_OPEN="1", AOSLOS_FORCE_STUB="0", AOSLOS_PY_SPEECH="/bin/false", AOSLOS_PY_MORSE="/bin/false")
    try:
        async def go():
            u = f"ws://127.0.0.1:{port}/events"
            async with websockets.connect(u + "?early=1") as early, websockets.connect(u) as plain:
                await asyncio.sleep(0.2)
                s = await push(port, synth.to_pcm(synth.fm_quieting(15, 5, 5)), {"mode": "FM"})
                e = [json.loads(await asyncio.wait_for(early.recv(), 5)) for _ in range(2 * s["segments"])]
                f = [json.loads(await asyncio.wait_for(plain.recv(), 5)) for _ in range(s["segments"])]
            return s, e, f
        s, e, f = asyncio.run(go())
    finally:
        p.terminate(); p.wait(10)
    assert s["segments"] >= 1 and s["errors"] == 0
    assert e[0]["pending"] is True and e[0]["text"] == ""
    assert {x["id"] for x in e if x.get("pending")} == {x["id"] for x in e if not x.get("pending")} == {x["id"] for x in f}
    assert not any(x.get("pending") for x in f)
