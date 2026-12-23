"""Adapter between the live pipeline and the interpreters under comms/ (contract: docs/comms-format.md).

For each module (activity, speech, morse, callsigns, distress) one of three backends is used:

  real  comms/<module>.py exists: a persistent worker (server/worker.py) runs it with the module's own
        python, so models stay loaded between segments. Python is taken from env AOSLOS_PY_<MODULE>,
        else .venvs/<module>/bin/python if that exists, else env AOSLOS_COMMS_PYTHON, else this python.
  stub  the module is missing (or AOSLOS_FORCE_STUB=1): a crude built-in stand-in. Speech and Morse
        stubs return NO text; the event then says interpreters.speech = "missing".
  error the real module failed on this segment; the error is put in interpreters.<module>.

Every event carries "interpreters": {"activity": "real"|"stub", "speech": ..., ...} so nobody
mistakes a stub for a result.
"""
from __future__ import annotations
import itertools, json, os, re, subprocess, sys, tempfile, threading
from pathlib import Path
import numpy as np
import soundfile as sf
from .segmenter import classify_simple, SR

ROOT = Path(__file__).resolve().parent.parent
# where the `comms` package is looked for (tests point this at a fake package)
COMMS_ROOT = Path(os.environ.get("AOSLOS_COMMS_ROOT", ROOT))
TIMEOUT = float(os.environ.get("AOSLOS_INTERP_TIMEOUT", "120"))


# model name passed to comms.speech; empty = that module's own default
SPEECH_MODEL = os.environ.get("AOSLOS_SPEECH_MODEL", "")
# Morse text on a stream where Morse is not expected (FM), or against the detector's opinion, is shown only
# above this confidence: on an ISS voice downlink the decoder turned speech into letters at 0.68 (docs/live.md)
MORSE_STRICT = 0.80


def warm_up():
    """Load the speech model before the first transmission needs it (called when a stream connects)."""
    if available("speech"):
        try:                                      # a second of silence: loads whichever model is the default
            with tempfile.TemporaryDirectory(prefix="aoslos-warm-") as d:
                wav = os.path.join(d, "silence.wav")
                sf.write(wav, np.zeros(SR, np.int16), SR, subtype="PCM_16")
                Interpreter()._file("speech", wav)
        except Exception:
            pass                                  # the first real request will report the problem


def force_stub() -> bool:
    return os.environ.get("AOSLOS_FORCE_STUB") == "1"


def available(module: str) -> bool:
    if force_stub():
        return False
    return (COMMS_ROOT / "comms" / f"{module}.py").exists() or (COMMS_ROOT / "comms" / module / "__init__.py").exists()


def python_for(module: str) -> str:
    env = os.environ.get(f"AOSLOS_PY_{module.upper()}")
    if env:
        return env
    v = ROOT / ".venvs" / module / "bin" / "python"
    if v.exists():
        return str(v)
    return os.environ.get("AOSLOS_COMMS_PYTHON", sys.executable)


class Worker:
    """One long-lived `python -m server.worker` per module."""

    def __init__(self, module: str):
        self.module, self.proc, self.lock, self.ids = module, None, threading.Lock(), itertools.count(1)

    def _start(self):
        self.proc = subprocess.Popen(
            [python_for(self.module), "-u", "-m", "server.worker"], cwd=COMMS_ROOT, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, "PYTHONPATH": os.pathsep.join(dict.fromkeys([str(COMMS_ROOT), str(ROOT)]))})

    def request(self, **req):
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            req = {"id": next(self.ids), "module": self.module, **req}
            self.proc.stdin.write(json.dumps(req) + "\n"); self.proc.stdin.flush()
            box = {}
            t = threading.Thread(target=lambda: box.setdefault("line", self.proc.stdout.readline()), daemon=True)
            t.start(); t.join(TIMEOUT)
            if "line" not in box or not box["line"]:
                self.close()
                raise RuntimeError(f"comms.{self.module}: no answer within {TIMEOUT:.0f} s")
            res = json.loads(box["line"])
            if not res.get("ok"):
                raise RuntimeError(res.get("error", "unknown error"))
            return res["result"]

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        self.proc = None


_WORKERS: dict[str, Worker] = {}


def worker(module: str) -> Worker:
    if module not in _WORKERS:
        _WORKERS[module] = Worker(module)
    return _WORKERS[module]


def shutdown():
    for w in _WORKERS.values():
        w.close()


# ---- stubs ---------------------------------------------------------------------------------
_CS = re.compile(r"\b(?:[A-Z]{1,2}\d{1,2}[A-Z]{1,4}|\d[A-Z]\d[A-Z]{1,3})\b")
_DISTRESS = re.compile(r"\b(mayday|pan[- ]?pan|sos|emergency|help)\b", re.I)


def stub_callsigns(text):
    return sorted(set(_CS.findall(text.upper())))


def stub_distress(text, kind):
    t = [x.lower() for x in _DISTRESS.findall(text)]
    return {"flag": bool(t), "terms": sorted(set(t))}


# ---- the interpreter used by the pipeline -------------------------------------------------
class Interpreter:
    """interpret(pcm) -> {kind, text, lang, conf, used}; callsigns(text); distress(text, kind)."""

    def _file(self, module, wav):
        kw = {"model": SPEECH_MODEL} if module == "speech" and SPEECH_MODEL else {}
        return worker(module).request(path=wav, kwargs=kw)

    def callsigns(self, text, spelled=True):
        if available("callsigns"):
            try:
                return list(worker("callsigns").request(call="extract", args=[text, spelled])), "real"
            except Exception as e:
                return stub_callsigns(text), f"stub (real failed: {str(e)[:120]})"
        return stub_callsigns(text), "stub"

    def distress(self, text, kind):
        if available("distress"):
            try:
                r = worker("distress").request(call="scan", args=[text, kind])
                return {"flag": bool(r.get("flag")), "terms": list(r.get("terms", []))}, "real"
            except Exception as e:
                return stub_distress(text, kind), f"stub (real failed: {str(e)[:120]})"
        return stub_distress(text, kind), "stub"

    def _run_text(self, module, wav, used, core=None):
        """-> (text, lang, conf) or None when the module is missing or failed. core = (start, end) of the
        segment inside the file: text from the context around it belongs to the neighbour segment."""
        if not available(module):
            used[module] = "missing"
            return None
        try:
            segs = self._file(module, wav).get("segments", [])
            if core:
                segs = [s for s in segs if s.get("start") is None or s.get("end") is None
                        or core[0] - 0.3 <= (s["start"] + s["end"]) / 2 <= core[1] + 0.3]
        except Exception as e:
            used[module] = f"error: {str(e)[:160]}"
            return None
        used[module] = "real"
        text = " ".join(str(s.get("text", "")).strip() for s in segs).strip()
        lang = next((s.get("lang") for s in segs if s.get("lang")), "") or ""
        confs = [float(s["conf"]) for s in segs if s.get("conf") is not None]
        return text, lang, float(np.mean(confs)) if confs else 0.0

    def interpret(self, pcm: np.ndarray, sr=SR, kind=None, hint="auto", core=None) -> dict:
        """kind given = the streaming detector already classified the segment; else ask comms.activity.
        hint = "fm-voice" (FM voice channel) | "fm" (other FM: AFSK, FSK) | "ssb" | "auto", from the stream's mode.

        Voice and Morse are easy to confuse on noisy audio (measured: comms.activity called read speech
        in real FM noise "morse", docs/live.md), so for those two kinds BOTH interpreters may run:
        on an FM stream speech first, else the one matching the kind first; the second runs only
        if the first heard nothing. The speech interpreter drops text it is not sure of, so trying it
        does not add guesses. The kind is then set by the interpreter that produced text."""
        used = {}
        with tempfile.TemporaryDirectory(prefix="aoslos-seg-") as d:
            wav = os.path.join(d, "seg.wav")
            sf.write(wav, pcm, sr, subtype="PCM_16")
            if kind is None and available("activity"):
                try:
                    segs = self._file("activity", wav).get("segments", [])
                    used["activity"] = "real"
                    if segs:
                        kind = max(segs, key=lambda s: s["end"] - s["start"])["kind"]
                    else:
                        kind = "none"            # the real detector found nothing in it
                except Exception as e:
                    used["activity"] = f"error: {str(e)[:160]}"
            if kind is None:
                kind = classify_simple(pcm)
                used.setdefault("activity", "stub")
            text, lang, conf = "", "", 0.0
            # on an FM voice channel the detector's "data" is tried as speech too (measured: read speech
            # in real FM noise was called "data" or "morse" by comms.activity on 23 Dec, docs/live.md)
            try_kinds = ("voice", "morse", "data") if hint == "fm-voice" else ("voice", "morse")
            if kind in try_kinds:
                order = ["speech", "morse"] if (hint.startswith("fm") or kind == "voice") else ["morse", "speech"]
                for k, module in enumerate(order):
                    if k and not all(available(m) for m in order):
                        break                     # no second opinion from a stub
                    r = self._run_text(module, wav, used, core)
                    if r and r[0] and module == "morse" and r[2] < MORSE_STRICT and (hint.startswith("fm") or kind != "morse"):
                        used["morse"] = f"real (rejected, conf {r[2]:.2f} < {MORSE_STRICT:.2f})"
                        continue
                    if r and r[0]:
                        text, lang, conf = r
                        new = "voice" if module == "speech" else "morse"
                        if new != kind:
                            used["kind_changed"] = f"{kind}->{new} ({module} heard it)"
                            kind = new
                        break
        return {"kind": kind, "text": text, "lang": lang if kind == "voice" else "", "conf": round(conf, 2), "used": used}
