"""One live stream: PCM chunks in -> activity segments -> interpreted events (docs/comms-format.md, live=true).

Split in two so the heavy part never blocks the audio:
  segments(pcm)  fast, called for every chunk as it arrives (activity detector, streaming Morse decoder)
  early(seg)     instant: the event without text, for subscribers that asked for ?early=1
  process(seg)   slow (speech model), called from a queue in a worker thread

On CW/SSB streams Morse is decoded continuously by comms.morse.MorseStream and not per detected piece:
the detector may call a keyed tone "carrier", and cutting a transmission into pieces splits letters (both
measured: a keyed SOS was lost that way, docs/live.md).
"""
from __future__ import annotations
import re, time, datetime as dt
import numpy as np
from dataclasses import dataclass
from .segmenter import make_segmenter, make_morse_stream, SR
from .interpreters import Interpreter


def iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


MORSE_SURE = 0.75        # same limit as comms/pipeline.py
META_KEYS = ("sat", "norad", "sat_name", "station", "station_name", "freq", "mode", "source", "receiver")


def clean_meta(meta: dict) -> dict:
    """Keep the known keys only, with the types of the contract. The feeder may be somebody else's node:
    its strings end up on the public page, so they are bounded, and `source` must be a web link or plain text."""
    out = {}
    for k in META_KEYS:
        v = meta.get(k)
        if k in ("norad", "freq", "station"):
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e13    # also refuses NaN
            out[k] = int(v) if ok else None
        else:
            out[k] = "".join(c for c in v if c.isprintable())[:200] if isinstance(v, str) else None
    src = out["source"] or ""
    if re.match(r"\s*[a-z][a-z0-9+.-]*:", src, re.I) and not re.match(r"https?://", src, re.I):
        out["source"] = None                      # javascript:, data:, file: ...
    return out


@dataclass
class Seg:
    start: float               # stream time, seconds
    end: float
    pcm: np.ndarray            # audio for the interpreters, may include context around the segment
    snr: float
    trigger: str
    kind: str | None = None
    off: float = 0.0           # where `start` lies inside pcm, seconds
    closed_at: float = 0.0     # wall time the detector finished it
    morse: dict | None = None  # already decoded by the streaming Morse decoder


class StreamPipeline:
    def __init__(self, meta: dict, stream_id: str, interp=None, clock=time.time, segmenter=None, morse=None):
        self.meta = clean_meta(meta)
        self.sid, self.clock = stream_id, clock
        self.interp = interp or Interpreter()
        mode = str(self.meta["mode"] or "").upper()
        self.hint = "fm-voice" if mode in ("FM", "FMN") else "fm" if mode in ("AFSK", "FSK") else \
            "ssb" if mode in ("CW", "SSB", "USB", "LSB") else "auto"
        hint = "fm" if self.hint.startswith("fm") else self.hint     # what comms.activity understands
        if segmenter is None:
            segmenter, self.seg_backend = make_segmenter(mode=hint)
            if self.hint == "ssb":
                morse = make_morse_stream()
        else:
            self.seg_backend = "given"
        self.seg, self.morse = segmenter, morse
        self.decoded: list[tuple] = []      # (start, end) of recent Morse text
        self.t0 = None                      # wall time of stream time 0
        self.n = 0                          # samples seen

    def segments(self, pcm: np.ndarray) -> list[Seg]:
        now = self.clock()
        # A chunk arrives at the earliest when its last sample has been recorded. The first chunks may have waited
        # in the socket while the stream was being set up, so the smallest value of the first 30 s counts.
        self.n += len(pcm)
        if self.t0 is None or self.n < 30 * SR:
            self.t0 = min(self.t0 or now, now - self.n / SR)
        texts = self.morse.feed(pcm.astype(np.float32) / 32768) if self.morse else []
        return self._merge(texts, self.seg.feed(pcm))

    def flush_segments(self) -> list[Seg]:
        texts = self.morse.flush() if self.morse else []
        return self._merge(texts, self.seg.flush())

    def _merge(self, texts, found) -> list[Seg]:
        now = self.clock()
        out = []
        for m in texts:
            self.decoded = self.decoded[-20:] + [(m["start"], m["end"])]
            out.append(Seg(float(m["start"]), float(m["end"]), np.zeros(0, np.int16), float(m.get("snr_db", 0.0)),
                           "morse-stream", "morse", closed_at=now, morse=m))
        for s in found:
            g = Seg(*s, closed_at=now)
            if self.morse and g.kind in ("morse", "carrier") and self._is_decoded(g):
                continue                    # the same signal arrives, or has arrived, as Morse text
            out.append(g)
        return out

    def _is_decoded(self, g: Seg) -> bool:
        spans = list(self.decoded)
        p = self.morse.partial()
        if p and p.get("conf", 0) >= 0.5:
            spans.append((p["start"], p["end"]))
        return any(a < g.end and b > g.start for a, b in spans)

    def _event(self, g: Seg, kind) -> dict:
        m, t0 = self.meta, self.t0 or self.clock()
        return {
            "id": f"live-{self.sid}-{'m' if g.morse else ''}{round(g.start * 10)}", "time": iso(t0 + g.start),
            "duration_s": round(g.end - g.start, 1),
            "kind": kind, "sat": m["sat"], "norad": m["norad"], "sat_name": m["sat_name"],
            "station": m["station"], "station_name": m["station_name"], "freq": m["freq"], "mode": m["mode"],
            "text": "", "lang": "", "conf": 0.0, "callsigns": [], "help": False, "help_terms": [],
            "snr_db": round(g.snr, 1), "live": True, "source": m["source"] or "",
            # extra fields, not in the contract (the page may ignore them):
            "stream": self.sid, "stream_start_s": round(g.start, 1), "trigger": g.trigger,
            "detect_s": round(g.closed_at - (t0 + g.end), 2),  # end of the signal -> detector finished it
        }

    def early(self, g: Seg) -> dict | None:
        """The detection before interpretation; the final event follows with the same id."""
        return {**self._event(g, g.kind), "pending": True} if g.kind else None

    def process(self, g: Seg) -> dict | None:
        t_int = self.clock()
        if g.morse:
            r = {"kind": "morse", "text": g.morse["text"], "lang": "", "conf": g.morse["conf"],
                 "used": {"activity": self.seg_backend, "morse": "real"}}
        elif self.morse and g.kind in ("morse", "carrier", "data"):
            # nothing to add: Morse is decoded on the side, and these kinds carry no speech
            r = {"kind": g.kind, "text": "", "lang": "", "conf": 0.0,
                 "used": {"activity": self.seg_backend, "morse": "real (no text)"}}
        else:
            r = self.interp.interpret(g.pcm, kind=g.kind, hint=self.hint, core=(g.off, g.off + g.end - g.start))
            if g.kind:
                r["used"]["activity"] = self.seg_backend
        kind, text = r["kind"], r["text"]
        if kind == "none":
            return None
        # Speech is never sure (nonsense scores up to 0.85, docs/pipeline.md); Morse is below the decoder's own limit.
        uncertain = bool(text) and (kind == "voice" or r["conf"] < MORSE_SURE)
        if text and any(r["used"].get(k) == "real" for k in ("speech", "morse")):
            # letters guessed from noise often look like a callsign, so none are taken from unsure Morse
            cs, cs_src = ([], "skipped (unsure)") if kind == "morse" and uncertain else self.interp.callsigns(text, kind == "voice")
            ds, ds_src = self.interp.distress(text, kind)
            if kind == "voice":
                cs = []                                             # as in comms/pipeline.py: a wrong one points at a real person
        else:
            cs, cs_src, ds, ds_src = [], "n/a", {"flag": False, "terms": []}, "n/a"
        now = self.clock()
        return {**self._event(g, kind),
                "text": text if kind in ("voice", "morse", "packet") else "", "lang": r["lang"], "conf": r["conf"],
                **({"uncertain": True} if uncertain else {}), "callsigns": cs, "help": bool(ds["flag"]), "help_terms": ds["terms"],
                "delay_s": round(now - ((self.t0 or now) + g.end), 2),  # end of the heard signal -> event ready
                "interpret_s": round(now - t_int, 2),                   # of which: interpreters
                "interpreters": {**r["used"], "callsigns": cs_src, "distress": ds_src}}
