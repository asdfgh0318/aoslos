#!/usr/bin/env python3
"""Aoslos node agent: live audio of satellite voice repeaters from a volunteer's station.

    aoslos_node.py passes                      the next passes this station would listen to
    aoslos_node.py check                       is the receiver there, does the server answer
    aoslos_node.py run                         wait for passes, tune an RTL-SDR, correct Doppler, send the audio
    aoslos_node.py udp --norad 27607           listen along with satnogs-client (its Doppler-corrected I/Q on UDP_DUMP_PORT)
    aoslos_node.py replay FILE.iq --norad N --t0 2026-12-24T12:00:00Z      a recorded pass, for tests

Settings: ~/.config/aoslos/node.toml (see node/node.example.toml). They are read on the station only; the server cannot
change them or ask for anything. The agent opens one connection outwards and has no listening port except the local UDP one.
It receives only: a fixed list of amateur-service repeaters, and never 406 MHz.
Needs Python 3.11, numpy, sgp4, websockets; for `run` also the rtl-sdr tools. Design: docs/node-agent.md.
"""
from __future__ import annotations

import argparse
import json
import math
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import tomllib
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sgp4.api import Satrec, jday

CONFIG = Path.home() / ".config" / "aoslos" / "node.toml"
C = 299_792.458                       # km/s
AUDIO = 16000
IF_RATE = 48000                       # complex rate at the discriminator, the same as satnogs-client's UDP stream
RTL_RATE = 240_000
RTL_OFFSET = 60_000                   # the dongle is tuned this far above the signal, away from its own spike at 0 Hz
# Amateur-service FM voice repeaters. Nothing outside this list is ever tuned.
REPEATERS = {
    27607: ("SO-50", 436_795_000), 25544: ("ISS", 437_800_000), 40931: ("LAPAN-A2 (IO-86)", 435_880_000),
    43678: ("Diwata-2 (PO-101)", 145_900_000), 61781: ("ASRTU-1 (AO-123)", 435_400_000),
}
FORBIDDEN = (406_000_000, 406_100_000)


# ------------------------------------------------------------------ orbit

def julian(t: float):
    d = datetime.fromtimestamp(t, timezone.utc)
    return jday(d.year, d.month, d.day, d.hour, d.minute, d.second + d.microsecond / 1e6)


def gmst(jd: float) -> float:
    d = jd - 2451545.0
    return math.radians((280.46061837 + 360.98564736629 * d) % 360)


class Pass:
    """Geometry between one station and one satellite."""

    def __init__(self, tle, lat: float, lon: float, alt_m: float):
        self.sat = Satrec.twoline2rv(*tle)
        la, lo, a, f = math.radians(lat), math.radians(lon), 6378.137, 1 / 298.257223563
        e2 = f * (2 - f)
        n = a / math.sqrt(1 - e2 * math.sin(la) ** 2)
        h = alt_m / 1000
        self.here = np.array([(n + h) * math.cos(la) * math.cos(lo), (n + h) * math.cos(la) * math.sin(lo), (n * (1 - e2) + h) * math.sin(la)])
        self.up = np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])

    def vector(self, t: float) -> np.ndarray:
        """Station to satellite, km, Earth-fixed."""
        jd, fr = julian(t)
        err, r, _ = self.sat.sgp4(jd, fr)
        if err:
            raise ValueError(f"orbit cannot be computed (SGP4 error {err})")
        g = gmst(jd + fr)
        x, y, z = r
        return np.array([x * math.cos(g) + y * math.sin(g), -x * math.sin(g) + y * math.cos(g), z]) - self.here

    def elevation(self, t: float) -> float:
        v = self.vector(t)
        return math.degrees(math.asin(float(v @ self.up) / float(np.linalg.norm(v))))

    def doppler(self, t: float, freq: float) -> float:
        """Hz to add to the transmitted frequency to get the received one."""
        rate = float(np.linalg.norm(self.vector(t + 0.5)) - np.linalg.norm(self.vector(t - 0.5)))   # km/s
        return -freq * rate / C


def next_passes(tles: dict, cfg: dict, start: float, hours: float = 24) -> list[dict]:
    out = []
    for norad in cfg["satellites"]:
        if norad not in tles:
            continue
        name, freq = REPEATERS[norad]
        p = Pass(tles[norad], cfg["lat"], cfg["lon"], cfg["alt"])
        cur = None
        for k in range(int(hours * 120) + 1):
            t = start + 30 * k
            try:
                el = p.elevation(t)
            except ValueError:
                break
            if el >= cfg["min_elevation"]:
                cur = cur or {"norad": norad, "name": name, "freq": freq, "start": t, "max": el, "pass": p}
                cur["end"], cur["max"] = t + 30, max(cur["max"], el)
            elif cur:
                out.append(cur)
                cur = None
        if cur:
            out.append(cur)
    return sorted((q for q in out if allowed_hour(q["start"], cfg)), key=lambda q: q["start"])


def allowed_hour(t: float, cfg: dict) -> bool:
    a, b = cfg["hours"]                          # local time; [22, 7] goes over midnight
    h = datetime.fromtimestamp(t).hour
    return a <= h < b if a < b else (h >= a or h < b) if a > b else True


# ------------------------------------------------------------------ radio

def lowpass(cut: float, rate: float, taps: int) -> np.ndarray:
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * cut / rate * n) * np.hamming(taps)
    return (h / h.sum()).astype(np.float32)


class Decimator:
    """FIR low-pass and decimation of a stream, with the same output however the stream is cut."""

    def __init__(self, cut: float, rate: float, factor: int, taps: int):
        self.h, self.m, self.buf = lowpass(cut, rate, taps), factor, None

    def __call__(self, x: np.ndarray) -> np.ndarray:
        if self.buf is None:
            self.buf = np.zeros(len(self.h) - 1, x.dtype)
        x = np.concatenate([self.buf, x])
        n = max(0, (len(x) - len(self.h)) // self.m + 1)
        if not n:
            self.buf = x
            return x[:0]
        win = np.lib.stride_tricks.sliding_window_view(x, len(self.h))[::self.m][:n]
        self.buf = x[n * self.m:]
        return win @ self.h


class Receiver:
    """Complex samples of an FM channel -> 16 kHz audio, no squelch (the detector needs the noise)."""

    def __init__(self, rate: int):
        if rate % IF_RATE:
            raise ValueError(f"sample rate must be a multiple of {IF_RATE}")
        self.rate, self.phase, self.last = rate, 0.0, 0j
        self.channel = Decimator(8000, rate, rate // IF_RATE, 32 * (rate // IF_RATE) + 1)
        self.audio = Decimator(7600, IF_RATE, IF_RATE // AUDIO, 97)

    def __call__(self, iq: np.ndarray, f0: float = 0.0, f1: float = 0.0) -> np.ndarray:
        """f0, f1: where the signal sits in the band at the start and end of the block, Hz."""
        n = len(iq)
        iq = np.where(np.abs(iq) < 1e6, iq, 0)            # a damaged packet must not poison the filters (also catches NaN)
        if not n:
            return np.zeros(0, np.int16)
        f = f0 + (f1 - f0) * np.arange(n) / n
        ph = self.phase + 2 * np.pi * np.cumsum(f) / self.rate
        self.phase = float(ph[-1] % (2 * np.pi))
        x = self.channel((iq * np.exp(-1j * ph)).astype(np.complex64))
        if not len(x):
            return np.zeros(0, np.int16)
        d = np.angle(x * np.conj(np.concatenate([[self.last], x[:-1]]))) / np.pi      # 1 = 24 kHz deviation
        self.last = x[-1]
        a = self.audio(d.astype(np.float32))
        return (np.clip(a * 1.5, -1, 1) * 32767).astype("<i2")


def rtl_iq(raw: bytes) -> np.ndarray:
    u = np.frombuffer(raw, np.uint8).astype(np.float32) - 127.5
    return (u[0::2] + 1j * u[1::2]).astype(np.complex64) / 127.5


# ------------------------------------------------------------------ connection

class Uplink:
    """Audio to the Aoslos server. A slow network drops the oldest audio: late audio has no use here."""

    def __init__(self, cfg: dict, meta: dict):
        self.cfg, self.meta, self.q, self.dropped = cfg, meta, queue.Queue(maxsize=40), 0
        self.summary = None
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def send(self, pcm: np.ndarray):
        if not len(pcm):
            return
        while True:
            try:
                return self.q.put_nowait(pcm.tobytes())
            except queue.Full:
                try:
                    self.q.get_nowait()
                    self.dropped += 1
                except queue.Empty:
                    pass

    def close(self, wait: float = 60):
        self.q.put(None)
        self.t.join(wait)

    def _run(self):
        from websockets.sync.client import connect
        headers = {"Authorization": f"Bearer {self.cfg['token']}"} if self.cfg["token"] else None
        delay = 2
        while True:
            try:
                with connect(self.cfg["server"], additional_headers=headers, open_timeout=15) as ws:
                    ws.send(json.dumps(self.meta))
                    delay = 2
                    while (b := self.q.get()) is not None:
                        ws.send(b)
                    ws.send("end")
                    self.summary = json.loads(ws.recv(timeout=50))
                    return
            except Exception as e:
                print(f"server: {type(e).__name__}: {e}; again in {delay} s", file=sys.stderr)
                time.sleep(delay)
                delay = min(delay * 2, 300)
                if not threading.main_thread().is_alive():
                    return


def meta_for(norad: int, cfg: dict, sat_id: str = "") -> dict:
    name, freq = REPEATERS[norad]
    return {"sat": sat_id, "norad": norad, "sat_name": name, "station": cfg["station"], "station_name": cfg["station_name"],
            "freq": freq, "mode": "FM", "source": ""}


# ------------------------------------------------------------------ listening

def track(read, rate: int, offset: float, q: dict, up: Uplink, t0: float, stop=lambda t: False) -> float:
    """read(n) -> n complex samples or fewer at the end. Follows the Doppler shift in blocks of 0.1 s. Returns seconds heard."""
    rx, n, k, out = Receiver(rate), rate // 10, 0, []
    shift = lambda t: offset + q["pass"].doppler(t, q["freq"])
    f0 = shift(t0)
    while not stop(t0 + k / 10):
        iq = read(n)
        if not len(iq):
            break
        f1 = shift(t0 + (k + 1) / 10)
        out.append(rx(iq, f0, f1))
        f0, k = f1, k + 1
        if len(out) == 5:
            up.send(np.concatenate(out))
            out = []
    if out:
        up.send(np.concatenate(out))
    return k / 10


def listen_rtl(q: dict, cfg: dict, sat_id: str) -> None:
    centre = q["freq"] + RTL_OFFSET
    cmd = ["rtl_sdr", "-f", str(centre), "-s", str(RTL_RATE), "-p", str(cfg["ppm"]), "-d", str(cfg["device"]),
           *(["-g", str(cfg["gain"])] if cfg["gain"] else []), "-"]
    up = Uplink(cfg, meta_for(q["norad"], cfg, sat_id))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    pause = Path(cfg["pause_file"]).expanduser()
    try:
        first = p.stdout.read(2)                                  # the dongle needs up to a second to start
        t0 = time.time()
        if not first:
            raise RuntimeError("rtl_sdr gave no samples: is the dongle plugged in and free?")
        heard = track(lambda n: rtl_iq(p.stdout.read(2 * n)), RTL_RATE, -RTL_OFFSET, q, up, t0, lambda t: t > q["end"] or pause.exists())
        print(f"{q['name']}: listened {heard:.0f} s, {up.dropped} blocks dropped")
    finally:
        p.terminate()
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
        up.close()
        print("server:", json.dumps(up.summary))


def listen_udp(norad: int, cfg: dict, port: int, sat_id: str = "", idle: float = 20, max_s: float = 0) -> dict | None:
    """satnogs-client sends complex float32 at 48 kHz, already corrected for Doppler. Ends after `idle` seconds of nothing."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", port))
    s.settimeout(idle)
    rx, up, out, left, n = Receiver(IF_RATE), None, [], b"", 0
    try:
        while not max_s or n < max_s * IF_RATE:
            try:
                raw = left + s.recv(65536)
            except TimeoutError:
                break
            cut = len(raw) // 8 * 8
            left, iq = raw[cut:], np.frombuffer(raw[:cut], np.complex64)
            up = up or Uplink(cfg, meta_for(norad, cfg, sat_id))
            out.append(rx(iq))
            n += len(iq)
            if sum(map(len, out)) >= AUDIO // 2:
                up.send(np.concatenate(out))
                out = []
    finally:
        s.close()
    if up:
        if out:
            up.send(np.concatenate(out))
        up.close()
    return up.summary if up else None


# ------------------------------------------------------------------ settings and commands

DEFAULTS = {"alt": 0, "min_elevation": 10, "satellites": list(REPEATERS), "hours": [0, 0], "ppm": 0, "gain": 0, "device": 0, "token": "", "station": None,
            "station_name": "Aoslos test station", "server": "ws://127.0.0.1:8766/ingest", "pause_file": "~/.config/aoslos/node.pause",
            "orbits": "https://asdfgh0318.github.io/aoslos/data/snapshot.json"}


def settings(path: Path) -> dict:
    if not path.exists():
        sys.exit(f"{path} is missing: copy node/node.example.toml there and fill in the position")
    cfg = {**DEFAULTS, **tomllib.loads(path.read_text())}
    if unknown := set(cfg) - set(DEFAULTS) - {"lat", "lon"}:
        sys.exit(f"unknown settings: {', '.join(sorted(unknown))}")
    if not (isinstance(cfg.get("lat"), (int, float)) and isinstance(cfg.get("lon"), (int, float)) and abs(cfg["lat"]) <= 90 and abs(cfg["lon"]) <= 180):
        sys.exit("lat and lon are needed, in degrees")
    if bad := [n for n in cfg["satellites"] if n not in REPEATERS]:
        sys.exit(f"not on the list of repeaters: {bad}. Known: " + ", ".join(f"{k} {v[0]}" for k, v in REPEATERS.items()))
    if not cfg["server"].startswith(("wss://", "ws://127.0.0.1", "ws://localhost", "ws://192.168.", "ws://10.")):
        sys.exit("the server address must be wss:// (or a computer in your own network)")
    return cfg


def orbits(cfg: dict) -> tuple[dict, dict]:
    """TLE and SatNOGS id per NORAD number, from the public Aoslos snapshot; the last copy is used offline."""
    cache = CONFIG.parent / "node-orbits.json"
    if not cache.exists() or time.time() - cache.stat().st_mtime > 6 * 3600:
        try:
            src = cfg["orbits"]
            raw = Path(src).read_text() if "://" not in src else urllib.request.urlopen(src, timeout=60).read().decode()
            sats = [{"norad": s["norad"], "id": s["id"], "tle": s["tle"]} for s in json.loads(raw)["satellites"] if s.get("norad") in REPEATERS and s.get("tle")]
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(sats))
        except (OSError, ValueError, KeyError) as e:
            print(f"orbits not refreshed: {e}", file=sys.stderr)
    sats = json.loads(cache.read_text()) if cache.exists() else []
    return {s["norad"]: s["tle"] for s in sats}, {s["norad"]: s["id"] for s in sats}


def hhmm(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%d.%m %H:%M")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="aoslos_node", description=__doc__.split("\n")[0])
    ap.add_argument("--config", type=Path, default=CONFIG)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("passes", "check", "run"):
        sub.add_parser(c)
    u = sub.add_parser("udp")
    u.add_argument("--norad", type=int, required=True, choices=list(REPEATERS))
    u.add_argument("--port", type=int, default=57356)
    r = sub.add_parser("replay")
    r.add_argument("file", type=Path, help="complex float32 samples")
    r.add_argument("--norad", type=int, required=True, choices=list(REPEATERS))
    r.add_argument("--t0", required=True, help="UTC time of the first sample")
    r.add_argument("--rate", type=int, default=RTL_RATE)
    r.add_argument("--offset", type=float, default=-RTL_OFFSET, help="where the undisturbed carrier sits, Hz")
    a = ap.parse_args(argv)
    cfg = settings(a.config)
    tles, ids = orbits(cfg)
    if a.cmd == "udp":
        print(json.dumps(listen_udp(a.norad, cfg, a.port, ids.get(a.norad, ""))))
        return 0
    if not tles:
        sys.exit("no orbit data yet: connect to the internet once")
    if a.cmd == "replay":
        name, freq = REPEATERS[a.norad]
        x, pos = np.fromfile(a.file, np.complex64), [0]

        def read(n):
            pos[0] += n
            time.sleep(n / a.rate)
            return x[pos[0] - n: pos[0]]
        up = Uplink(cfg, meta_for(a.norad, cfg, ids[a.norad]))
        t0 = datetime.fromisoformat(a.t0).timestamp()
        track(read, a.rate, a.offset, {"freq": freq, "pass": Pass(tles[a.norad], cfg["lat"], cfg["lon"], cfg["alt"])}, up, t0)
        up.close()
        print(json.dumps(up.summary))
        return 0
    if a.cmd == "check":
        ok = shutil.which("rtl_sdr") is not None
        print("rtl-sdr tools:", "found" if ok else "missing (Debian, Ubuntu: apt install rtl-sdr)")
        if ok:
            t = subprocess.run(["rtl_test", "-t"], capture_output=True, text=True, timeout=20)
            print("receiver:", next((x for x in (t.stderr + t.stdout).splitlines() if "Found" in x or "No supported" in x), "no answer"))
        up = Uplink(cfg, meta_for(cfg["satellites"][0], cfg))
        up.close(20)
        print("server:", "answers" if up.summary else "no answer", cfg["server"])
        print("next pass:", *(f"{q['name']} {hhmm(q['start'])}, up to {q['max']:.0f}°" for q in next_passes(tles, cfg, time.time())[:1]))
        return 0 if ok and up.summary else 1
    if a.cmd == "passes":
        for q in next_passes(tles, cfg, time.time()):
            print(f"{hhmm(q['start'])}-{hhmm(q['end'])[-5:]}  {q['max']:3.0f}°  {q['name']}  {q['freq'] / 1e6:.3f} MHz")
        return 0
    if not shutil.which("rtl_sdr"):
        sys.exit("rtl_sdr is missing (Debian, Ubuntu: apt install rtl-sdr)")
    while True:
        tles, ids = orbits(cfg)
        todo = [q for q in next_passes(tles, cfg, time.time() - 600, 25) if q["end"] > time.time() + 30]
        if not todo:
            time.sleep(3600)
            continue
        q = todo[0]
        wait = q["start"] - time.time()
        if wait > 0:
            print(f"next: {q['name']} {hhmm(q['start'])}, up to {q['max']:.0f}°", flush=True)
            time.sleep(min(wait, 3600))
            continue
        if Path(cfg["pause_file"]).expanduser().exists():        # SatNOGS has the receiver, or the owner paused us
            time.sleep(10)
            continue
        try:
            listen_rtl(q, cfg, ids.get(q["norad"], ""))
        except (RuntimeError, OSError) as e:
            print(e, file=sys.stderr)
            time.sleep(60)


for _n, (_name, _f) in REPEATERS.items():
    assert not FORBIDDEN[0] - 1e6 <= _f <= FORBIDDEN[1] + 1e6, _name


if __name__ == "__main__":
    sys.exit(main())
