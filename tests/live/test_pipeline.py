"""Pipeline -> event shape (docs/comms-format.md), stubs, and the worker adapter against a fake comms package."""
import json, os, subprocess, sys, textwrap
from pathlib import Path
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import synth  # noqa: E402
from server.segmenter import Segmenter  # noqa: E402

CONTRACT_KEYS = {"id", "time", "duration_s", "kind", "sat", "norad", "sat_name", "station", "station_name", "freq",
                 "mode", "text", "lang", "conf", "callsigns", "help", "help_terms", "snr_db", "live", "source"}


class FakeInterp:
    """Stands in for the real interpreters: says what a person would have heard."""
    def __init__(self, kind="voice", text="mayday mayday this is SP5XYZ", used="real"):
        self.kind, self.text, self.used = kind, text, used

    def interpret(self, pcm, kind=None, hint="auto", core=None):
        return {"kind": self.kind, "text": self.text, "lang": "en", "conf": 0.7,
                "used": {"activity": "real", "speech": self.used}}

    def callsigns(self, text, spelled=True):
        from server.interpreters import stub_callsigns
        return stub_callsigns(text), "stub"

    def distress(self, text, kind):
        from server.interpreters import stub_distress
        return stub_distress(text, kind), "stub"


def run_pipe(pipe, pcm, chunk=8000):
    evs = []
    for i in range(0, len(pcm), chunk):
        evs += [pipe.process(s) for s in pipe.segments(pcm[i:i + chunk])]
    evs += [pipe.process(s) for s in pipe.flush_segments()]
    return [e for e in evs if e]


META = {"sat": "abc", "norad": 27607, "sat_name": "SAUDISAT 1C", "station": 4460, "station_name": "test",
        "freq": 436795000, "mode": "FM", "source": "test", "evil": "<script>"}


def test_event_has_contract_fields_and_flags_help():
    from server.pipeline import StreamPipeline
    clock = iter(np.arange(1_700_000_000, 1_800_000_000, 0.5)).__next__
    p = StreamPipeline(META, "t1", interp=FakeInterp(), clock=clock, segmenter=Segmenter())
    evs = run_pipe(p, synth.to_pcm(synth.fm_quieting(6, 5, 4)))
    assert len(evs) == 1
    e = evs[0]
    assert CONTRACT_KEYS <= set(e), CONTRACT_KEYS - set(e)
    assert e["live"] is True and e["kind"] == "voice" and e["norad"] == 27607
    assert e["help"] is True and e["help_terms"] == ["mayday"]
    assert e["callsigns"] == []                              # none from speech
    assert "evil" not in json.dumps(e)                       # unknown meta keys are dropped
    assert e["time"].endswith("Z") and 4 < e["duration_s"] < 6
    json.dumps(e)


def test_meta_from_a_strange_node_is_cleaned():
    from server.pipeline import clean_meta
    m = clean_meta({"source": "javascript:alert(1)", "norad": "25544", "freq": float("nan"), "station": True,
                    "sat_name": "A" * 9999 + "\n", "mode": {"x": 1}, "other": 1})
    assert m["source"] is None and m["norad"] is None and m["freq"] is None and m["station"] is None
    assert len(m["sat_name"]) == 200 and m["mode"] is None and "other" not in m
    assert clean_meta({"source": "https://example.org/1"})["source"] == "https://example.org/1"
    assert clean_meta({"source": "file, tests/live"})["source"] == "file, tests/live"


def test_no_text_no_callsign_scan():
    from server.pipeline import StreamPipeline
    p = StreamPipeline(META, "t2", interp=FakeInterp(text="SP5XYZ", used="missing"), segmenter=Segmenter())
    e = run_pipe(p, synth.to_pcm(synth.fm_quieting(6, 3, 4)))[0]
    assert e["callsigns"] == [] and e["interpreters"]["callsigns"] == "n/a"


def test_kind_none_from_real_activity_is_dropped():
    from server.pipeline import StreamPipeline
    p = StreamPipeline(META, "t3", interp=FakeInterp(kind="none", text=""), segmenter=Segmenter())
    assert run_pipe(p, synth.to_pcm(synth.fm_quieting(6, 3, 4))) == []


def test_stub_interpreter_says_it_is_a_stub(monkeypatch):
    monkeypatch.setenv("AOSLOS_FORCE_STUB", "1")
    from server.interpreters import Interpreter
    m = synth.morse("SOS DE SP5XYZ")
    r = Interpreter().interpret(synth.to_pcm(m + synth.ssb_noise(len(m) / 16000)[:len(m)]))
    assert r["used"]["activity"] == "stub"
    assert r["text"] == ""
    assert r["kind"] in ("morse", "carrier", "voice")


FAKE = {
    "__init__.py": "",
    # function form
    "speech.py": """
        def transcribe(path, start=None, end=None):
            import os
            return {"model": "fake", "segments": [{"start": 0, "end": 1, "text": "CQ CQ de SP5XYZ mayday", "lang": "en", "conf": 0.8}]}
    """,
    # CLI-only form (no known function name): the worker must fall back to running the CLI
    "morse.py": """
        import sys, json
        if __name__ == "__main__":
            print("noise on stdout before the JSON")
            print(json.dumps({"segments": [{"start": 0, "end": 2, "text": "SOS DE SP5XYZ", "wpm": 18, "conf": 0.9, "tone_hz": 700}]}))
    """,
    "activity.py": """
        def detect(path):
            return {"segments": [{"start": 0, "end": 1, "kind": KIND, "snr_db": 10}]}
        KIND = "voice"
    """,
    "callsigns.py": """
        def extract(text, spelled=True):
            return ["SP5XYZ"] if "SP5XYZ" in text else []
    """,
    "distress.py": """
        def scan(text, kind):
            t = [w for w in ("mayday", "sos") if w in text.lower()]
            return {"flag": bool(t), "terms": t}
    """,
}


@pytest.fixture
def fake_comms(tmp_path, monkeypatch):
    d = tmp_path / "comms"
    d.mkdir()
    for k, v in FAKE.items():
        (d / k).write_text(textwrap.dedent(v))
    monkeypatch.setenv("AOSLOS_COMMS_ROOT", str(tmp_path))
    for m in ("activity", "speech", "morse", "callsigns", "distress"):
        monkeypatch.setenv(f"AOSLOS_PY_{m.upper()}", sys.executable)
    import importlib, server.interpreters as I
    importlib.reload(I)
    yield I
    I.shutdown()
    monkeypatch.delenv("AOSLOS_COMMS_ROOT")
    importlib.reload(I)


def test_worker_real_backends(fake_comms):
    I = fake_comms
    it = I.Interpreter()
    pcm = synth.to_pcm(synth.voice_like(2))
    r = it.interpret(pcm)
    assert r["used"] == {"activity": "real", "speech": "real"}, r
    assert r["kind"] == "voice" and "SP5XYZ" in r["text"] and r["conf"] == 0.8
    assert it.callsigns(r["text"]) == (["SP5XYZ"], "real")
    assert it.distress(r["text"], "voice") == ({"flag": True, "terms": ["mayday"]}, "real")
    # second call reuses the same worker process (model stays loaded)
    pid = I._WORKERS["speech"].proc.pid
    it.interpret(pcm)
    assert I._WORKERS["speech"].proc.pid == pid


def test_worker_cli_fallback(fake_comms, tmp_path):
    I = fake_comms
    (tmp_path / "comms" / "activity.py").write_text("def detect(path):\n    return {'segments':[{'start':0,'end':1,'kind':'morse','snr_db':9}]}\n")
    I.shutdown()
    r = I.Interpreter().interpret(synth.to_pcm(synth.morse("SOS")))
    assert r["used"] == {"activity": "real", "morse": "real"}, r
    assert r["text"] == "SOS DE SP5XYZ"


def test_worker_error_is_reported_not_raised(fake_comms, tmp_path):
    I = fake_comms
    (tmp_path / "comms" / "speech.py").write_text("def transcribe(path):\n    raise ValueError('model broke')\n")
    I.shutdown()
    r = I.Interpreter().interpret(synth.to_pcm(synth.voice_like(2)))
    assert r["used"]["speech"].startswith("error:") and "model broke" in r["used"]["speech"]
    # the second opinion (fake Morse module always "hears" SOS) is used and the kind follows it
    assert r["text"] == "SOS DE SP5XYZ" and r["kind"] == "morse" and "kind_changed" in r["used"]


def test_morse_on_fm_stream_tries_speech_first(fake_comms, tmp_path):
    I = fake_comms
    (tmp_path / "comms" / "activity.py").write_text("def detect(path):\n    return {'segments':[{'start':0,'end':1,'kind':'morse','snr_db':9}]}\n")
    I.shutdown()
    r = I.Interpreter().interpret(synth.to_pcm(synth.voice_like(2)), hint="fm")
    assert r["kind"] == "voice" and "SP5XYZ" in r["text"], r
    assert r["used"]["kind_changed"].startswith("morse->voice")
    assert "morse" not in r["used"]                    # speech heard it, Morse was not needed


@pytest.mark.skipif(not (ROOT / "comms/activity.py").exists(), reason="comms.activity not written yet")
def test_real_streaming_detector_drives_the_pipeline():
    """With comms.activity present the pipeline takes timing and kind from it (no second activity pass)."""
    from server.pipeline import StreamPipeline
    p = StreamPipeline({**META, "mode": "FM"}, "t4", interp=FakeInterp(kind="ignored"))
    assert p.seg_backend == "real"
    evs = run_pipe(p, synth.to_pcm(synth.fm_quieting(15, 5, 5)))
    assert evs, "real detector found nothing in a 20 dB quieting"
    assert all(e["interpreters"]["activity"] == "real" for e in evs)
    st = min(e["stream_start_s"] for e in evs)
    assert 14 <= st <= 16, st


@pytest.mark.skipif(not (ROOT / "comms/activity.py").exists(), reason="comms.activity not written yet")
def test_real_detector_long_transmission_is_cut_while_open():
    from server.segmenter import make_segmenter
    seg, backend = make_segmenter(mode="fm")
    assert backend == "real"
    x = synth.to_pcm(synth.fm_quieting(10, 40, 5))
    out = []
    for i in range(0, len(x), 8000):
        out += [(round(s[0], 1), round(s[1], 1), s[4]) for s in seg.feed(x[i:i + 8000])]
    out += [(round(s[0], 1), round(s[1], 1), s[4]) for s in seg.flush()]
    assert len(out) >= 3, out                      # pieces of <= ~12 s while it is still on the air
    assert any(t.endswith(",open") for *_, t in out), out
    for (a1, b1, _), (a2, b2, _) in zip(out, out[1:]):
        assert a2 >= b1 - 0.01, out                  # no audio is interpreted twice


# ---- continuous Morse on CW/SSB streams ------------------------------------------------------
needs_morse = pytest.mark.skipif(not (ROOT / "comms/morse.py").exists(), reason="comms.morse not written yet")


class NoSpeech(FakeInterp):
    def interpret(self, pcm, kind=None, hint="auto", core=None):
        return {"kind": kind or "voice", "text": "", "lang": "", "conf": 0.0, "used": {"speech": "real"}}


def _cw(with_carrier):
    m = synth.morse("SOS SOS DE SP5XYZ", amp=0.1)
    x = np.concatenate([np.zeros(8 * 16000), m, np.zeros(10 * 16000)])
    x = x + synth.ssb_noise(len(x) / 16000, seed=3)
    if with_carrier:                                  # a steady birdie 600 Hz away from the keyed tone
        x = x + 0.01 * np.sin(2 * np.pi * 1300 * np.arange(len(x)) / 16000)
    return synth.to_pcm(x)


@needs_morse
@pytest.mark.parametrize("carrier", [False, True])
def test_keyed_sos_is_read_whole_and_flagged(carrier):
    """Regression: the SOS was cut into 12 s pieces and called "carrier", so it never reached the decoder."""
    from server.pipeline import StreamPipeline
    p = StreamPipeline({**META, "mode": "CW"}, "cw", interp=NoSpeech())
    assert p.morse is not None
    evs = run_pipe(p, _cw(carrier))
    texts = [e for e in evs if e["text"]]
    # one event, or several cut at word gaps (a long buffer is split there): no letter may be lost
    assert "SOS SOS DE SP5XYZ" in " ".join(e["text"] for e in texts), [(e["kind"], e["text"]) for e in evs]
    assert texts[0]["help"] is True and sum((e["callsigns"] for e in texts), []) == ["SP5XYZ"]
    a, b = texts[0]["stream_start_s"], texts[-1]["stream_start_s"] + texts[-1]["duration_s"]
    assert not [e for e in evs if e["kind"] == "morse" and not e["text"]
                and e["stream_start_s"] < b and e["stream_start_s"] + e["duration_s"] > a], "same signal reported twice"
    assert len({e["id"] for e in evs}) == len(evs)


def test_weak_morse_on_fm_is_not_shown(fake_comms, tmp_path):
    """Regression: speech on an ISS downlink came out as Morse letters at confidence 0.68."""
    I = fake_comms
    (tmp_path / "comms" / "speech.py").write_text("def transcribe(path):\n    return {'segments': []}\n")
    (tmp_path / "comms" / "morse.py").write_text(
        "def decode(path):\n    return {'segments':[{'start':0,'end':1,'text':'** J N S E EU','conf':0.68}]}\n")
    I.shutdown()
    r = I.Interpreter().interpret(synth.to_pcm(synth.voice_like(2)), kind="voice", hint="fm-voice")
    assert r["text"] == "" and r["kind"] == "voice" and "rejected" in r["used"]["morse"]


def test_text_from_the_context_audio_is_left_to_the_neighbour(fake_comms, tmp_path):
    I = fake_comms
    (tmp_path / "comms" / "speech.py").write_text(
        "def transcribe(path, model='x'):\n    return {'segments': [{'start':0,'end':1.5,'text':'before','conf':0.9},"
        "{'start':2.1,'end':5,'text':'mine','conf':0.9}]}\n")
    I.shutdown()
    r = I.Interpreter().interpret(synth.to_pcm(synth.voice_like(6)), kind="voice", hint="fm-voice", core=(2.0, 6.0))
    assert r["text"] == "mine"


def test_event_time_survives_a_slow_start():
    """Regression: 3 s of audio waited in the socket while the detectors were loading; event times were 3 s late."""
    from server.pipeline import StreamPipeline
    now = [1000.0]
    p = StreamPipeline(META, "t0", interp=FakeInterp(), clock=lambda: now[0], segmenter=Segmenter())
    x = synth.to_pcm(synth.fm_quieting(6, 3, 4))
    for i in range(0, len(x), 8000):
        now[0] = max(1003.0, 1000.0 + (i + 8000) / 16000)     # recording began at 1000, reading began at 1003
        p.segments(x[i:i + 8000])
    assert abs(p.t0 - 1000.0) < 0.01, p.t0
