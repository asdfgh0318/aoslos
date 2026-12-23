"""Persistent interpreter worker: keeps one comms module loaded (e.g. the speech model) between segments.

Started by server/interpreters.py with the module's own python (its venv), so the live server's venv
does not need faster-whisper and friends. Protocol, one JSON object per line:

  stdin : {"id": 1, "module": "speech", "path": "/tmp/seg.wav"}
          {"id": 2, "module": "callsigns", "call": "extract", "args": ["CQ DE SP5XYZ"]}
  stdout: {"id": 1, "ok": true, "result": {...}}  or  {"id": 1, "ok": false, "error": "..."}

For file interpreters the function is looked up by the names in FUNCS (the contract in
docs/comms-format.md says each module exposes its CLI result as a function, without fixing the name).
If none exists the worker runs the module's CLI in-process (runpy, argv = [module, path]) and parses
what it printed, so the contract's CLI is always enough.
"""
from __future__ import annotations
import contextlib, importlib, io, json, runpy, sys, traceback

FUNCS = {
    "activity": ("detect", "analyze", "segments", "activity", "run", "process"),
    "speech": ("transcribe", "run", "process"),
    "morse": ("decode", "decode_file", "run", "process"),
    "packets": ("parse", "decode", "run"),
}


def _find(mod, names):
    for n in names:
        f = getattr(mod, n, None)
        if callable(f):
            return f
    return None


def handle(req: dict):
    name = req["module"]
    if "call" in req:                       # plain function, e.g. callsigns.extract(text)
        mod = importlib.import_module(f"comms.{name}")
        return getattr(mod, req["call"])(*req.get("args", []))
    path = req["path"]
    mod = importlib.import_module(f"comms.{name}")
    f = _find(mod, FUNCS.get(name, ("run",)))
    if f is not None:
        try:
            r = f(path, **req.get("kwargs", {}))
            if isinstance(r, dict):
                return r
        except TypeError:
            pass                              # different signature: fall back to the CLI
    out = io.StringIO()
    argv = sys.argv
    try:
        sys.argv = [f"comms.{name}", path]
        with contextlib.redirect_stdout(out):
            try:
                runpy.run_module(f"comms.{name}", run_name="__main__", alter_sys=False)
            except SystemExit as e:
                if e.code not in (0, None):
                    raise RuntimeError(f"comms.{name} exited {e.code}")
    finally:
        sys.argv = argv
    text = out.getvalue().strip()
    return json.loads(text[text.index("{"):]) if "{" in text else {}


def main():
    real_stdout = sys.stdout
    sys.stdout = sys.stderr                   # stray prints from modules must not break the protocol
    for line in sys.stdin:
        if not line.strip():
            continue
        req = json.loads(line)
        try:
            res = {"id": req.get("id"), "ok": True, "result": handle(req)}
        except Exception as e:
            res = {"id": req.get("id"), "ok": False, "error": f"{type(e).__name__}: {e}",
                   "trace": traceback.format_exc()[-800:]}
        real_stdout.write(json.dumps(res) + "\n")
        real_stdout.flush()


if __name__ == "__main__":
    main()
