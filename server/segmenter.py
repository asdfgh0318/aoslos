"""Incremental activity detector: 16 kHz mono int16 PCM in, closed segments out.

It only decides WHEN something is going on, so the heavy interpreters run on segments and not on
silence. What kind of signal it is gets decided by comms.activity when present, else by classify_simple().

Two triggers, because receivers deliver two kinds of audio (checked on the fixtures, docs/live.md):

* "rise": SSB/CW receivers output quiet filtered noise, and a signal RAISES the level.
* "quieting": an FM demodulator with no squelch outputs loud white noise, and a signal LOWERS the
  noise above the voice band (ISS FM fixture 15701964: the 4-7.5 kHz band drops 20-28 dB while the
  repeater is heard, the total level hardly moves, so a level-rise detector alone sees nothing).

Each 100 ms frame gives total level and 4-7.5 kHz level. A frame is active when the level is
`on_db` above the floor, or the high band is `quiet_db` below its reference. Hysteresis and a
hangover close a segment; long activity is cut every `max_s` seconds so text arrives while a
long transmission is still going on.
"""
from __future__ import annotations
import numpy as np
from collections import deque

SR = 16000
FRAME = SR // 10  # 100 ms
_F = np.fft.rfftfreq(FRAME, 1 / SR)
_HF = (_F > 4000) & (_F < 7500)
_LB = (_F > 150) & (_F < 3800)
_WIN = np.hanning(FRAME).astype(np.float32)


def classify_simple(x: np.ndarray) -> str:
    """Crude fallback: a narrow strong spectral peak = carrier/morse, otherwise voice."""
    if len(x) < 2048:
        return "carrier"
    w = x.astype(np.float32) * np.hanning(len(x))
    s = np.abs(np.fft.rfft(w)) ** 2
    s[: int(len(x) * 150 / SR)] = 0          # ignore < 150 Hz (CTCSS, hum)
    i = int(np.argmax(s))
    bw = max(1, int(len(x) * 60 / SR))        # energy within +-60 Hz of the peak
    peak = s[max(0, i - bw): i + bw].sum() / (s.sum() + 1e-9)
    if peak > 0.35:
        env = np.abs(x[: len(x) // 800 * 800].astype(np.float32)).reshape(-1, 800).mean(1)
        return "morse" if env.std() / (env.mean() + 1e-9) > 0.5 else "carrier"
    return "voice"


def frame_features(fr: np.ndarray) -> tuple[float, float]:
    """(voice-band 150-3800 Hz level, high-band 4-7.5 kHz level) in dB."""
    f = fr.astype(np.float32) / 32768.0
    s = np.abs(np.fft.rfft(f * _WIN)) ** 2
    return 10 * np.log10(float(s[_LB].sum()) + 1e-10), 10 * np.log10(float(s[_HF].sum()) + 1e-10)


def _pct(h, q):
    return float(np.percentile(np.fromiter(h, float), q)) if h else -100.0


class Segmenter:
    def __init__(self, on_db=6.0, off_db=3.0, quiet_db=6.0, quiet_off_db=4.0, hang_s=1.5, max_s=12.0,
                 min_s=0.5, floor_win_s=20, ref_win_s=120, warm_s=3.0):
        self.on_db, self.off_db, self.quiet_db, self.quiet_off_db = on_db, off_db, quiet_db, quiet_off_db
        self.hang, self.max_s, self.min_s, self.warm = int(hang_s * 10), max_s, min_s, int(warm_s * 10)
        self.buf = np.zeros(0, np.int16)
        self.t = 0.0                                   # stream time of buf[0], seconds
        # minimum statistics: low percentile of ALL recent frames, so a level step (receiver AGC,
        # filter settling) is followed within floor_win_s instead of freezing the floor forever
        self.lb_hist = deque(maxlen=int(floor_win_s * 10))
        self.hfl_hist = deque(maxlen=int(floor_win_s * 10))
        self.hf_hist = deque(maxlen=int(ref_win_s * 10))   # long window: FM noise reference (p90)
        self.active = False
        self.start = 0.0
        self.quiet = 0
        self.seg_pcm: list[np.ndarray] = []
        self.seg_rise: list[float] = []
        self.seg_drop: list[float] = []
        self.trigger = ""

    def _rise_drop(self, lb, hf):
        lb_rise = lb - _pct(self.lb_hist, 10)
        hf_rise = hf - _pct(self.hfl_hist, 10)
        # a real signal raises the voice band much more than the band above it; FM noise coming back
        # after a transmission, or a broadband crash, raises both and is not counted. If the high
        # band holds almost nothing compared with the voice band (filtered SSB/CW audio), the
        # high-band rise is only key clicks or leakage and does not matter.
        narrow = lb_rise - hf_rise > 6.0 or hf < lb - 15.0
        rise = lb_rise if narrow else 0.0
        drop = _pct(self.hf_hist, 90) - hf
        return rise, drop

    def feed(self, pcm: np.ndarray):
        """Returns a list of (start_s, end_s, pcm, snr_db, trigger) for segments closed by this chunk."""
        out = []
        self.buf = np.concatenate([self.buf, pcm.astype(np.int16, copy=False)])
        while len(self.buf) >= FRAME:
            fr, self.buf = self.buf[:FRAME], self.buf[FRAME:]
            f_t = self.t
            self.t = round(self.t + 0.1, 3)
            lb, hf = frame_features(fr)
            warm = len(self.hf_hist) < self.warm       # warm-up: learn floors and reference first
            if not warm:
                rise, drop = self._rise_drop(lb, hf)
            self.lb_hist.append(lb); self.hfl_hist.append(hf); self.hf_hist.append(hf)
            if warm:
                continue
            if not self.active:
                if rise > self.on_db or drop > self.quiet_db:
                    self.active, self.start, self.quiet = True, f_t, 0
                    self.trigger = "rise" if rise > self.on_db else "quieting"
                    self.seg_pcm, self.seg_rise, self.seg_drop = [fr], [rise], [drop]
            else:
                self.seg_pcm.append(fr); self.seg_rise.append(rise); self.seg_drop.append(drop)
                on = rise > self.off_db or drop > self.quiet_off_db
                self.quiet = 0 if on else self.quiet + 1
                if self.quiet >= self.hang:
                    out.append(self._close(trim=True))
                elif self.t - self.start >= self.max_s - 1e-6:
                    out.append(self._close(trim=False, cont=True))
        return [o for o in out if o]

    def flush(self):
        return [o for o in [self._close(trim=True)] if o] if self.active else []

    def _close(self, trim: bool, cont=False):
        n = len(self.seg_pcm) - (self.quiet if trim and self.quiet < len(self.seg_pcm) else 0)
        start, trig = self.start, self.trigger
        pcm = np.concatenate(self.seg_pcm[:n]) if n > 0 else np.zeros(0, np.int16)
        r, d = np.array(self.seg_rise[:n]), np.array(self.seg_drop[:n])
        self.seg_pcm, self.seg_rise, self.seg_drop, self.quiet = [], [], [], 0
        if cont:                                        # long activity: next piece starts now
            self.start = self.t
        else:
            self.active = False
        end = round(start + len(pcm) / SR, 3)
        if n <= 0 or end - start < self.min_s:
            return None
        if np.mean((r > self.off_db) | (d > self.quiet_off_db)) < 0.25:
            return None                                 # mostly hangover / stray frames: not an event
        snr = float(np.percentile(d, 75)) if trig == "quieting" else float(np.percentile(r, 75))
        return (start, end, pcm, snr, trig)


class CommsActivitySegmenter:
    """Same interface as Segmenter, but timing and kind come from the real streaming detector
    comms.activity.ActivityDetector (imported in-process: it needs only numpy). The segment audio is
    cut from a ring buffer kept here. A transmission longer than max_s is cut into pieces using
    detector.current(), so text arrives while a long transmission is still going on.
    Returns (start_s, end_s, pcm, snr_db, trigger, kind, offset of start_s inside pcm)."""

    def __init__(self, detector, max_s=12.0, keep_s=180.0, pre_s=2.0, post_s=1.0):
        # pre_s/post_s: audio around the segment handed to the interpreters as context. comms.speech
        # needs it: its FM "carrier gate" finds speech by comparing with the noise around it, and on a
        # segment cut exactly to the quieted part it finds nothing (measured, docs/live.md).
        self.det, self.max_s, self.pre, self.post = detector, max_s, pre_s, post_s
        self.keep = int(keep_s * SR)
        self.ring = np.zeros(0, np.int16)
        self.ring_t0 = 0                 # sample index of ring[0]
        self.n = 0                       # samples seen
        self.cut_until = 0.0             # stream time already emitted as pieces of an open segment

    def _pcm(self, a, b):
        a, b = a - self.pre, b + self.post
        i, j = max(0, int(a * SR) - self.ring_t0), max(0, int(b * SR) - self.ring_t0)
        return self.ring[i:j].copy(), (i + self.ring_t0) / SR      # audio, stream time of its first sample

    def _seg(self, a, b, s, suffix=""):
        pcm, t = self._pcm(a, b)
        return (a, b, pcm, float(s.get("snr_db", 0.0)), (s.get("detector") or "comms.activity") + suffix, s["kind"],
                max(0.0, a - t))

    def _out(self, segs):
        out = []
        for s in segs:
            a = max(float(s["start"]), self.cut_until)
            b = float(s["end"])
            self.cut_until = 0.0 if not s.get("open") else self.cut_until
            if b - a >= 0.5:
                out.append(self._seg(a, b, s))
        return out

    def feed(self, pcm):
        pcm = pcm.astype(np.int16, copy=False)
        self.ring = np.concatenate([self.ring, pcm])
        self.n += len(pcm)
        if len(self.ring) > self.keep:
            drop = len(self.ring) - self.keep
            self.ring, self.ring_t0 = self.ring[drop:], self.ring_t0 + drop
        closed = self.det.feed(pcm.astype(np.float32) / 32768.0)
        out = self._out(closed)
        cur = self.det.current()
        if cur:
            a = max(float(cur["start"]), self.cut_until)
            b = float(cur["end"])
            if b - a >= self.max_s:
                out.append(self._seg(a, b, cur, ",open"))
                self.cut_until = b
        return out

    def flush(self):
        return self._out(self.det.flush())


def make_morse_stream(max_buffer_s=30.0):
    """comms.morse.MorseStream (needs numpy and scipy only), or None when missing. A sender that never pauses
    is cut at a word gap after max_buffer_s, so text is at most about that late."""
    from . import interpreters as I
    if not I.available("morse"):
        return None
    try:
        import importlib, sys
        if str(I.COMMS_ROOT) not in sys.path:
            sys.path.insert(0, str(I.COMMS_ROOT))
        return importlib.import_module("comms.morse").MorseStream(SR, max_buffer_s=max_buffer_s)
    except Exception:
        return None


def make_segmenter(prefer_real=True, mode="auto"):
    """The real comms.activity streaming detector when it imports, else the built-in Segmenter."""
    from . import interpreters as I
    if prefer_real and I.available("activity"):
        try:
            import importlib, sys
            if str(I.COMMS_ROOT) not in sys.path:
                sys.path.insert(0, str(I.COMMS_ROOT))
            mod = importlib.import_module("comms.activity")
            return CommsActivitySegmenter(mod.ActivityDetector(SR, mode=mode)), "real"
        except Exception as e:
            return Segmenter(), f"stub (comms.activity failed to load: {str(e)[:120]})"
    return Segmenter(), "stub"
