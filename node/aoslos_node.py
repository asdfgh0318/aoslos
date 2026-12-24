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
import http.client
import ipaddress
import json
import math
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import tomllib
import urllib.parse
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
    """Audio to the Aoslos server. Late audio has no use here: the oldest is dropped when the network is slow, and what is
    older than MAX_AGE is thrown away. After close() nothing is retried, so a dead server cannot hold up the next pass."""
    MAX_AGE = 20.0

    def __init__(self, cfg: dict, meta: dict):
        self.cfg, self.meta, self.q, self.dropped = cfg, meta, queue.Queue(maxsize=40), 0
        self.summary, self.ending, self.connected = None, threading.Event(), threading.Event()
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def send(self, pcm: np.ndarray):
        while len(pcm):
            try:
                return self.q.put_nowait((time.monotonic(), pcm.tobytes()))
            except queue.Full:
                try:
                    self.q.get_nowait()
                    self.dropped += 1
                except queue.Empty:
                    pass

    def close(self, wait: float = 60):
        self.ending.set()
        self.t.join(wait if self.connected.is_set() else min(wait, 5))

    def _run(self):
        from websockets.sync.client import connect
        headers = {"Authorization": f"Bearer {self.cfg['token']}"} if self.cfg["token"] else None
        delay = 2
        while not self.ending.is_set():
            try:
                with connect(self.cfg["server"], additional_headers=headers, open_timeout=10, close_timeout=3) as ws:
                    ws.send(json.dumps(self.meta))
                    self.connected.set()
                    delay = 2
                    while True:
                        try:
                            t, b = self.q.get(timeout=0.5)
                        except queue.Empty:
                            if self.ending.is_set():
                                break
                            continue
                        if time.monotonic() - t <= self.MAX_AGE:
                            ws.send(b)
                    ws.send("end")
                    self.summary = json.loads(ws.recv(timeout=50))
            except Exception as e:
                self.connected.clear()
                if not self.ending.is_set():
                    print(f"server: {type(e).__name__}: {e}; again in {delay} s", file=sys.stderr)
                    self.ending.wait(delay)
                    delay = min(delay * 2, 60)


def meta_for(norad: int, cfg: dict, sat_id: str = "") -> dict:
    name, freq = REPEATERS[norad]
    return {"sat": sat_id, "norad": norad, "sat_name": name, "station": cfg["station"], "station_name": cfg["station_name"],
            "freq": freq, "mode": "FM", "source": ""}


# ------------------------------------------------------------------ listening

class Tuning:
    """Finds and follows the tuning error of a cheap dongle: tens of parts per million, 10 kHz and more at 437 MHz, while the
    channel filter tolerates 3 to 4 kHz. Looks for the strongest 12 kHz of the band near where the signal should be."""
    SEARCH, FINE, WIDTH, FFT = 28_000, 5_000, 12_000, 2048

    def __init__(self, rate: int):
        self.rate, self.err, self.locked, self.cand, self.seen = rate, 0.0, False, None, []

    def update(self, iq: np.ndarray, expected: float):
        n = len(iq) // self.FFT
        if n < 4:
            return
        p = (np.abs(np.fft.fft(iq[:n * self.FFT].reshape(n, -1) * np.hanning(self.FFT), axis=1)) ** 2).mean(0)
        df = self.rate / self.FFT
        at = lambda f: p[np.round(np.asarray(f) / df).astype(int) % self.FFT]
        w = np.arange(-self.WIDTH / 2, self.WIDTH / 2, df)
        reach = self.FINE if self.locked else self.SEARCH
        steps = np.arange(-reach, reach + 1, 500.0)
        power = np.array([at(expected + self.err * self.locked + d + w).sum() for d in steps])
        # the floor from the whole band: an empty 12 kHz
        floor = np.median([at(f + w).sum() for f in np.arange(-0.4 * self.rate, 0.4 * self.rate, self.WIDTH)])
        if power.max() < 1.6 * floor:                               # nothing on the air: keep the last value
            self.cand = None
            return
        d = steps[int(power.argmax())]
        for _ in range(3):                                          # centre of gravity of what is above the floor
            f = expected + self.err * self.locked + d + w
            q = np.maximum(at(f) - floor / len(w), 0)
            d += float((q * w).sum() / max(q.sum(), 1e-30))
        if self.locked:
            self.err += 0.3 * float(np.clip(d, -2000, 2000))
        elif self.cand is not None and abs(self.cand - d) < 1500:   # twice at the same place: not a click
            self.err, self.locked = float(d), True
        self.cand = d
        if self.locked:
            self.seen.append(self.err)


def track(read, rate: int, offset: float, q: dict, up: Uplink, t0: float, stop=lambda t: False, clock=None, tune: Tuning | None = None) -> float:
    """read(n) -> n complex samples or fewer at the end. Follows the Doppler shift in blocks of 0.1 s. Returns seconds heard."""
    rx, n, k, out, half = Receiver(rate), rate // 10, 0, [], []
    shift = lambda t: offset + q["pass"].doppler(t, q["freq"])
    fix = lambda: tune.err if tune else 0.0
    f0 = shift(t0)
    while not stop(t0 + k / 10):
        iq = read(n)
        if not len(iq):
            break
        f1 = shift(t0 + (k + 1) / 10)
        out.append(rx(iq, f0 + fix(), f1 + fix()))
        half.append(iq)
        f0, k = f1, k + 1
        if len(out) == 5:
            up.send(np.concatenate(out))
            if tune:
                tune.update(np.concatenate(half), f0)
            out, half = [], []
            if clock and k % 50 == 0 and abs(late := clock() - t0 - k / 10) > 1.5:      # samples were lost on the way
                t0 += late
                f0 = shift(t0 + k / 10)
    if out:
        up.send(np.concatenate(out))
    return k / 10


class Dongle:
    """rtl_sdr as a stream of samples that cannot hang: reading has a time limit, and its complaints are kept."""

    def __init__(self, cfg: dict, centre: float, samples: int = 0):
        cmd = ["rtl_sdr", "-f", str(int(centre)), "-s", str(RTL_RATE), "-p", str(cfg["ppm"]), "-d", str(cfg["device"]),
               *(["-g", str(cfg["gain"])] if cfg["gain"] else []), *(["-n", str(samples)] if samples else []), "-"]
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.q, self.said, self.rest = queue.Queue(maxsize=200), [], b""
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self._listen, daemon=True).start()

    def _pump(self):
        while b := self.p.stdout.read1(65536):
            try:
                self.q.put(b, timeout=30)
            except queue.Full:
                return
        self.q.put(b"")

    def _listen(self):
        for line in self.p.stderr:
            self.said = (self.said + [line.decode("utf-8", "replace").strip()])[-12:]

    def read(self, n: int, timeout: float = 4) -> np.ndarray:
        while len(self.rest) < 2 * n:
            try:
                b = self.q.get(timeout=timeout)
            except queue.Empty:
                raise RuntimeError("the receiver stopped delivering samples. " + self.why()) from None
            if not b:
                break
            self.rest += b
        raw, self.rest = self.rest[:2 * n], self.rest[2 * n:]
        return rtl_iq(raw[:len(raw) // 2 * 2])

    def why(self) -> str:
        t = "\n".join(self.said)
        if "usb_claim_interface error -6" in t:
            return "Another program or the TV driver holds the receiver: stop it, or run  sudo modprobe -r dvb_usb_rtl28xxu"
        if "usb_open error -3" in t or "Permission" in t:
            return "No permission for the USB device: install the rtl-sdr udev rules and plug it in again"
        if "No supported devices" in t:
            return "No receiver is plugged in"
        return "rtl_sdr said: " + (self.said[-1] if self.said else "nothing")

    def close(self):
        self.p.terminate()
        try:
            self.p.wait(3)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def listen_rtl(q: dict, cfg: dict, sat_id: str) -> None:
    pause = Path(cfg["pause_file"]).expanduser()
    d, tune, up = Dongle(cfg, q["freq"] + RTL_OFFSET), Tuning(RTL_RATE), None
    try:
        if not len(d.read(RTL_RATE // 10, 10)):                   # the dongle needs up to a second to start
            raise RuntimeError(d.why())
        up = Uplink(cfg, meta_for(q["norad"], cfg, sat_id))
        heard = track(d.read, RTL_RATE, -RTL_OFFSET, q, up, time.time(), lambda t: time.time() > q["end"] or pause.exists(), time.time, tune)
        print(f"{q['name']}: listened {heard:.0f} s, {up.dropped} blocks dropped", flush=True)
        if len(tune.seen) >= 6:
            e = float(np.median(tune.seen))
            print(f"tuning error about {e:+.0f} Hz ({e / q['freq'] * 1e6:+.1f} ppm), corrected. Above 20 ppm, change ppm in node.toml to {cfg['ppm'] - round(e / q['freq'] * 1e6)}", flush=True)
        else:
            print("no signal found on the frequency", flush=True)
    finally:
        d.close()
        if up:
            up.close()
            print("server:", json.dumps(up.summary) if up.summary else "no answer", flush=True)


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
            "station_name": "Aoslos test station", "server": "ws://127.0.0.1:8766/ingest", "pause_file": "~/.config/aoslos/node.pause", "satnogs_hooks": False,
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
    if not safe_server(cfg["server"]):
        sys.exit("the server address must be wss:// (or ws:// to a computer in your own network, by its number)")
    if not isinstance(cfg["ppm"], int):
        sys.exit("ppm must be a whole number")
    if cfg["token"] and path.stat().st_mode & 0o077:
        print(f"warning: other users of this computer can read the token; run  chmod 600 {path}", file=sys.stderr)
    return cfg


def safe_server(url: str) -> bool:
    u = urllib.parse.urlsplit(url)
    if u.scheme == "wss":
        return bool(u.hostname)
    try:
        return u.scheme == "ws" and (u.hostname == "localhost" or ipaddress.ip_address(u.hostname or "").is_private)
    except ValueError:
        return False


def satnogs_here() -> bool:
    """Is satnogs-client running on this computer?"""
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if b"satnogs" in f.read_bytes() and int(f.parent.name) != os.getpid():
                return True
        except OSError:
            pass
    return False


def clock_ok() -> bool | None:
    """None when the system does not say."""
    try:
        r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], capture_output=True, text=True, timeout=10).stdout.strip()
        return {"yes": True, "no": False}.get(r)
    except (OSError, subprocess.TimeoutExpired):
        return None


def orbit_age_days(tle) -> float:
    s = Satrec.twoline2rv(*tle)
    return (time.time() / 86400 + 2440587.5) - (s.jdsatepoch + s.jdsatepochF)


def orbits(cfg: dict) -> tuple[dict, dict]:
    """TLE and SatNOGS id per NORAD number, from the public Aoslos snapshot; the last copy is used offline."""
    cache = CONFIG.parent / "node-orbits.json"
    if not cache.exists() or time.time() - cache.stat().st_mtime > 6 * 3600:
        try:
            src = cfg["orbits"]
            raw = Path(src).read_text() if "://" not in src else urllib.request.urlopen(src, timeout=60).read().decode()
            sats = [{"norad": s["norad"], "id": s["id"], "tle": s["tle"]} for s in json.loads(raw)["satellites"] if s.get("norad") in REPEATERS and s.get("tle")]
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            tmp.write_text(json.dumps(sats))
            tmp.replace(cache)
        except (OSError, ValueError, KeyError, http.client.HTTPException) as e:
            print(f"orbits not refreshed: {e}", file=sys.stderr)
    try:
        sats = json.loads(cache.read_text()) if cache.exists() else []
    except ValueError:
        cache.unlink()
        sats = []
    fresh = []
    for s in sats:                                   # an old orbit puts the satellite in the wrong place
        age, limit = orbit_age_days(s["tle"]), 7 if s["norad"] == 25544 else 30
        if age > limit / 2:
            print(f"{REPEATERS[s['norad']][0]}: orbit data {age:.0f} days old" + (", not used" if age > limit else ""), file=sys.stderr)
        if age <= limit:
            fresh.append(s)
    sats = fresh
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
        if ok:                                       # really record two seconds
            d = Dongle(cfg, REPEATERS[cfg["satellites"][0]][1] + RTL_OFFSET, 2 * RTL_RATE)
            try:
                got = sum(len(d.read(RTL_RATE // 10, 10)) for _ in range(20))
                ok = got >= 1.8 * RTL_RATE
                print("receiver:", "works" if ok else d.why())
            except RuntimeError as e:
                ok = False
                print("receiver:", e)
            d.close()
        print("clock:", {True: "synchronised", False: "NOT synchronised: passes will be missed", None: "unknown, check it yourself"}[clock_ok()])
        if satnogs_here():
            print("satnogs-client runs here:", "hooks declared" if cfg["satnogs_hooks"] else "`run` will refuse until the hooks are installed, see docs/node-agent.md")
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
    if satnogs_here() and not cfg["satnogs_hooks"]:
        sys.exit("satnogs-client runs on this computer and must always get the receiver. Install node/satnogs-pre.sh and node/satnogs-post.sh "
                 "(docs/node-agent.md), then set satnogs_hooks = true in the settings")
    while clock_ok() is False:
        print("waiting for the clock to be set", flush=True)
        time.sleep(20)
    while True:
        try:
            one_round(cfg)
        except Exception as e:                       # nothing that goes wrong in one pass may end the agent
            print(f"{type(e).__name__}: {e}", file=sys.stderr, flush=True)
            time.sleep(60)


ANNOUNCED = None


def one_round(cfg: dict) -> None:
    """Sleeps at most 20 s at a time: the clock may be corrected, or the computer woken from sleep, at any moment."""
    global ANNOUNCED
    tles, ids = orbits(cfg)
    todo = [q for q in next_passes(tles, cfg, time.time() - 600, 25) if q["end"] > time.time() + 30]
    if not todo:
        time.sleep(600)
        return
    q = todo[0]
    wait = q["start"] - time.time()
    if wait > 0:
        if ANNOUNCED != (q["norad"], round(q["start"], -2)):
            ANNOUNCED = (q["norad"], round(q["start"], -2))
            print(f"next: {q['name']} {hhmm(q['start'])}, up to {q['max']:.0f}°", flush=True)
        time.sleep(min(wait, 20))
        return
    if Path(cfg["pause_file"]).expanduser().exists():        # SatNOGS has the receiver, or the owner paused us
        time.sleep(5)
        return
    listen_rtl(q, cfg, ids.get(q["norad"], ""))


for _n, (_name, _f) in REPEATERS.items():
    assert not FORBIDDEN[0] - 1e6 <= _f <= FORBIDDEN[1] + 1e6, _name


if __name__ == "__main__":
    sys.exit(main())
