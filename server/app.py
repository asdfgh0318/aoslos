"""Aoslos live server.  Run:  .venvs/live/bin/uvicorn server.app:app --host 127.0.0.1 --port 8766

  WS   /events        comms events pushed as they happen (JSON text, one event per message, format of
                      docs/comms-format.md with live=true). On connect the last 20 are replayed, oldest first.
                      ?early=1 also sends each detection at once, before it is interpreted: {..., "text":"",
                      "pending":true}; the final event follows with the SAME id (or {"id","withdrawn":true}),
                      so only a client that replaces events by id should ask for it.
  GET  /api/events    recent events {"generated":..., "events":[...newest first]}  ?limit=&kind=&help=1
                      (same shape as web/data/comms.json, so the page can use either)
  GET  /api/status    streams, queue backlog, subscriber count, which interpreters are real or stub
  WS   /ingest        audio in: first message = text JSON meta {sat,norad,sat_name,station,station_name,
                      freq,mode,source}, then binary int16 LE 16 kHz mono chunks, then text "end".

Ingest is refused unless env AOSLOS_INGEST_TOKEN is set and sent as the header "Authorization: Bearer ..."
(or ?token=..., which ends up in access logs, so prefer the header), or the client is on localhost and AOSLOS_INGEST_OPEN=1 (tests, local replay). Binds to 127.0.0.1 by default; put a reverse
proxy with TLS in front for anything else. Events are kept in memory only (last 500); set
AOSLOS_EVENTS_LOG=path to also append them to a JSON-lines file (keep it under data/, git-ignored).
"""
from __future__ import annotations
import asyncio, hmac, json, os, time, uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query
from fastapi.middleware.cors import CORSMiddleware
from .pipeline import StreamPipeline, iso
from . import interpreters as I

RECENT: deque = deque(maxlen=500)
SUBS: set[WebSocket] = set()
EARLY: set[WebSocket] = set()           # the subset that asked for ?early=1
STREAMS: dict[str, dict] = {}
MAX_STREAMS = int(os.environ.get("AOSLOS_MAX_STREAMS", "8"))
IDLE_S = float(os.environ.get("AOSLOS_IDLE_S", "60"))
SETTING_UP = 0                          # streams accepted but not yet in STREAMS
MAX_CHUNK = 1 << 20
MAX_SUBS = int(os.environ.get("AOSLOS_MAX_SUBS", "500"))
# segments waiting for the interpreters, per stream; beyond this the OLDEST is dropped and counted, so a
# machine that is too slow stays near live instead of falling further and further behind
MAX_BACKLOG = int(os.environ.get("AOSLOS_MAX_BACKLOG", "10"))
POOL = ThreadPoolExecutor(max_workers=int(os.environ.get("AOSLOS_INTERP_THREADS", "2")), thread_name_prefix="interp")
FAST = ThreadPoolExecutor(max_workers=4, thread_name_prefix="detect")    # detectors; never waits for a model
LOG = os.environ.get("AOSLOS_EVENTS_LOG")
STARTED = time.time()


@asynccontextmanager
async def lifespan(app):
    yield
    I.shutdown()
    POOL.shutdown(wait=False, cancel_futures=True)
    FAST.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title="aoslos live", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:8765", "http://localhost:8765"],
                   allow_methods=["GET"])


async def publish(ev: dict):
    ev["published"] = iso(time.time())
    RECENT.appendleft(ev)
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(ev) + "\n")
    await broadcast(ev, SUBS)


async def broadcast(ev: dict, to: set):
    msg = json.dumps(ev)

    async def send(ws):
        try:
            await asyncio.wait_for(ws.send_text(msg), 5)      # a stuck client must not delay the others
        except Exception:
            SUBS.discard(ws)
            EARLY.discard(ws)
    await asyncio.gather(*(send(ws) for ws in list(to)))


@app.websocket("/events")
async def events(ws: WebSocket, early: bool = False):
    if len(SUBS) >= MAX_SUBS:
        await ws.close(code=1013)
        return
    await ws.accept()
    replay = list(RECENT)[:20][::-1]
    SUBS.add(ws)                      # before the replay is sent, so nothing published meanwhile is missed
    if early:
        EARLY.add(ws)
    try:
        for ev in replay:
            await ws.send_text(json.dumps({**ev, "replayed": True}))
        while True:
            await ws.receive_text()   # client messages are ignored; this only notices the disconnect
    except WebSocketDisconnect:
        pass
    finally:
        SUBS.discard(ws)
        EARLY.discard(ws)


@app.get("/api/events")
def api_events(limit: int = Query(50, ge=1, le=500), kind: str | None = None, help: bool = False):
    ev = [e for e in RECENT if (not kind or e["kind"] == kind) and (not help or e["help"])][:limit]
    return {"generated": iso(time.time()), "events": ev}


@app.get("/api/status")
def status():
    return {
        "uptime_s": round(time.time() - STARTED),
        "streams": {k: {key: v[key] for key in ("meta", "bytes", "segments", "events", "backlog", "dropped", "errors", "last_error")}
                    for k, v in STREAMS.items()},
        "subscribers": len(SUBS), "recent": len(RECENT),
        "interpreters": {m: ("real" if I.available(m) else "stub") for m in
                         ("activity", "speech", "morse", "callsigns", "distress")},
    }


def _allowed(ws: WebSocket, token: str | None) -> bool:
    if ws.headers.get("origin"):       # browsers always send Origin; a web page must never feed audio in
        return False
    want = os.environ.get("AOSLOS_INGEST_TOKEN")
    if want:
        auth = ws.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        return hmac.compare_digest((token or "").encode(), want.encode())
    return os.environ.get("AOSLOS_INGEST_OPEN") == "1" and bool(ws.client) and ws.client.host in ("127.0.0.1", "::1")


async def _consume(pipe: StreamPipeline, q: asyncio.Queue, st: dict):
    loop = asyncio.get_running_loop()
    while True:
        seg = await q.get()
        try:
            if seg is None:
                return
            ev = await loop.run_in_executor(POOL, pipe.process, seg)
            if ev:
                st["events"] += 1
                await publish(ev)
            else:
                await withdraw(pipe, seg)
        except Exception as e:             # one bad segment must not end the stream
            st["errors"] += 1
            st["last_error"] = str(e)[:200]
            await withdraw(pipe, seg)
        finally:
            st["backlog"] = q.qsize()
            q.task_done()


async def announce(pipe: StreamPipeline, seg):
    e = pipe.early(seg) if EARLY else None
    if e:
        await broadcast(e, EARLY)


async def withdraw(pipe: StreamPipeline, seg):
    e = pipe.early(seg) if EARLY else None
    if e:
        await broadcast({"id": e["id"], "withdrawn": True}, EARLY)


@app.websocket("/ingest")
async def ingest(ws: WebSocket, token: str | None = None):
    global SETTING_UP
    if not _allowed(ws, token) or len(STREAMS) + SETTING_UP >= MAX_STREAMS:
        await ws.close(code=1008)
        return
    SETTING_UP += 1                   # counts at once, not only when the detectors have loaded
    try:
        ready = await _set_up(ws)
    finally:
        SETTING_UP -= 1
    if ready:
        await _run_stream(ws, *ready)


async def _set_up(ws: WebSocket):
    await ws.accept()
    sid = uuid.uuid4().hex[:8]
    try:
        meta = json.loads(await asyncio.wait_for(ws.receive_text(), 10))
        if not isinstance(meta, dict):
            raise ValueError
    except Exception:
        await ws.close(code=1003)
        return None
    pipe = await asyncio.get_running_loop().run_in_executor(FAST, StreamPipeline, meta, sid)   # imports the detectors: up to seconds
    STREAMS[sid] = {"meta": pipe.meta, "bytes": 0, "segments": 0, "events": 0, "backlog": 0,
                    "dropped": 0, "errors": 0, "last_error": ""}
    return sid, pipe, STREAMS[sid]


async def _run_stream(ws: WebSocket, sid: str, pipe: StreamPipeline, st: dict):
    loop = asyncio.get_running_loop()
    odd = b""                         # a message may end in the middle of a sample
    q: asyncio.Queue = asyncio.Queue()
    if pipe.hint in ("fm-voice", "ssb", "auto"):
        POOL.submit(I.warm_up)
    task = asyncio.create_task(_consume(pipe, q, st))
    try:
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive(), IDLE_S)
            except asyncio.TimeoutError:      # a feeder that went away without saying so must not keep its slot
                break
            if msg.get("type") == "websocket.disconnect":
                break
            data = msg.get("bytes")
            if data is None:
                if msg.get("text") == "end":
                    break
                continue
            if len(data) > MAX_CHUNK:
                await ws.close(code=1009)
                break
            st["bytes"] += len(data)
            data = odd + data
            cut = len(data) // 2 * 2
            odd = data[cut:]
            pcm = np.frombuffer(data[:cut], dtype="<i2")
            for seg in await loop.run_in_executor(FAST, pipe.segments, pcm):   # heavy work goes to the queue
                st["segments"] += 1
                if q.qsize() >= MAX_BACKLOG:
                    await withdraw(pipe, q.get_nowait())
                    st["dropped"] += 1
                q.put_nowait(seg)
                await announce(pipe, seg)
            st["backlog"] = q.qsize()
        for seg in await loop.run_in_executor(FAST, pipe.flush_segments):
            st["segments"] += 1
            q.put_nowait(seg)
            await announce(pipe, seg)
        q.put_nowait(None)
        await task
        try:
            await ws.send_text(json.dumps({"done": True, "stream": sid, "segments": st["segments"], "events": st["events"],
                                           "dropped": st["dropped"], "errors": st["errors"]}))
        except Exception:
            pass
    finally:
        if not task.done():
            q.put_nowait(None)
        STREAMS.pop(sid, None)
