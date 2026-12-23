"""Tests of comms.activity:  .venvs/activity/bin/python -m pytest tests/activity -q

Synthetic receiver audio (synth.py) with known truth; the last tests use the real recordings under
data/ (git-ignored) and are skipped where those are missing.
"""
import json
import pathlib
import pickle
import subprocess
import sys

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import synth as S  # noqa: E402
from comms.activity import KINDS, ActivityDetector, detect, regime_for_mode  # noqa: E402

SR = S.SR
AUDIO = ROOT / "data/fixtures/audio"


def run(x, mode="auto", chunk=1.0, sr=SR):
    d = ActivityDetector(sr, mode)
    out = []
    n = int(chunk * sr)
    for i in range(0, len(x), n):
        out += d.feed(x[i:i + n])
    return out + d.flush()


def tone(dur, f0=800.0, slope=0.0, sr=SR):
    t = np.arange(int(dur * sr)) / sr
    return np.sin(2 * np.pi * (f0 * t + slope * t * t / 2))


def morse(text="CQ DE SP5XYZ", wpm=18, f=800.0):
    k = S.morse_keying(text, wpm)
    return 0.7 * k * tone(len(k) / SR + 1, f)[: len(k)]


def fm(sig, cnr, total=45.0, at=20.0, seed=2):
    return S.fm_channel(S.place(total, [(at, sig)]), cnr, seed=seed,
                        present=S.mask(total, [(at, at + len(sig) / SR)]))


def only(segs, kind, start, end, tol=1.0):
    assert [s["kind"] for s in segs] == [kind], segs
    assert abs(segs[0]["start"] - start) <= tol and abs(segs[0]["end"] - end) <= tol, segs


@pytest.mark.parametrize("seed", range(3))
def test_noise_gives_nothing(seed):
    z = np.zeros(int(120 * SR))
    assert run(S.fm_channel(z, 0, present=z, seed=seed)) == []
    assert run(S.ssb_channel(z, 0, seed=seed)) == []


@pytest.mark.parametrize("cnr", [10, 20])
@pytest.mark.parametrize("kind,sig", [
    ("carrier", np.zeros(8 * SR)), ("voice", 0.9 * S.vowelish(8.0)),
    ("data", 0.7 * S.afsk(8.0)), ("morse", morse())])
def test_fm_kinds(kind, sig, cnr):
    only(run(fm(sig, cnr)), kind, 20, 20 + len(sig) / SR)


def test_fm_short_packet():
    only(run(fm(0.7 * S.afsk(0.6), 15)), "data", 20, 20.6, tol=0.5)


@pytest.mark.parametrize("snr", [-5, 0, 10])
@pytest.mark.parametrize("wpm", [12, 18, 28])
def test_ssb_morse(wpm, snr):
    m = morse("CQ CQ DE SP5XYZ SP5XYZ", wpm)
    segs = run(S.ssb_channel(S.place(50, [(12, m)]), snr))
    assert {s["kind"] for s in segs} == {"morse"}, segs
    assert abs(segs[0]["start"] - 12) < 1.5 and abs(segs[-1]["end"] - 12 - len(m) / SR) < 2.5, segs
    assert abs(segs[0]["tone_hz"] - 800) < 60


def test_ssb_drifting_carrier():
    only(run(S.ssb_channel(S.place(50, [(12, tone(25, 1000, 40))]), 0)), "carrier", 12, 37)


def test_morse_under_a_drifting_carrier():
    m = morse()
    x = S.ssb_channel(S.place(60, [(5, 0.7 * tone(50, 1500, 20)), (25, m)]), 3)
    segs = run(x)
    mo = [s for s in segs if s["kind"] == "morse"]
    assert len(mo) == 1, segs
    assert abs(mo[0]["start"] - 25) < 1.5 and abs(mo[0]["end"] - 25 - len(m) / SR) < 2.0, segs
    assert {s["kind"] for s in segs} == {"morse", "carrier"}


def test_ssb_voice():
    only(run(S.ssb_channel(S.place(50, [(15, S.vowelish(15.0))]), 10)), "voice", 15, 30, tol=1.5)


def test_ssb_gain_steps_are_not_activity():
    g = np.zeros(60 * SR)
    g[20 * SR:30 * SR] = 6
    g[45 * SR:] = -8
    assert run(S.ssb_channel(np.zeros(60 * SR), 0, gain_db=g)) == []


def test_squelched_receiver():
    x = fm(0.9 * S.vowelish(8.0), 20) * S.mask(45, [(20, 28)]).astype(np.float32)
    only(run(x), "voice", 20, 28)


def test_long_transmission_is_not_forgotten():
    segs = run(fm(0.9 * S.vowelish(120.0), 15, total=160))
    assert sum(s["end"] - s["start"] for s in segs) > 115, segs
    assert {s["kind"] for s in segs} == {"voice"}


def test_chunk_size_does_not_matter():
    x = fm(0.9 * S.vowelish(8.0), 15)
    assert run(x, chunk=1.0) == run(x, chunk=2.0) == run(x, chunk=0.137)


def test_16_khz():
    from scipy.signal import resample_poly
    x = resample_poly(fm(0.9 * S.vowelish(8.0), 15), 1, 3).astype(np.float32)
    only(run(x, sr=16000), "voice", 20, 28)


def test_bounded_memory():
    """The pickled detector does not grow between minute 5 and minute 25 of audio."""
    x = fm(0.9 * S.vowelish(8.0), 15, total=60)
    d, sizes = ActivityDetector(SR), []
    for minute in range(25):
        for i in range(0, len(x), SR):
            d.feed(x[i:i + SR])
        sizes.append(len(pickle.dumps(d.__dict__)))
    assert sizes[-1] <= sizes[4] * 1.02, sizes


def test_open_segment_is_reported_live():
    x = fm(0.9 * S.vowelish(10.0), 15)
    d, first = ActivityDetector(SR), None
    for i in range(0, len(x), SR):
        d.feed(x[i:i + SR])
        c = d.current()
        if c and c["kind"] == "voice" and first is None:
            first = i / SR + 1
    assert first is not None and first <= 24, first      # voice from 20 s; provisional kind within 4 s


def test_regime_for_mode():
    assert [regime_for_mode(m) for m in ("CW", "FM", "AFSK", "USB", None, "???")] == \
        ["ssb", "fm", "fm", "ssb", "auto", "auto"]


def test_cli_contract(tmp_path):
    import soundfile as sf
    f = tmp_path / "a.wav"
    sf.write(f, fm(0.7 * S.afsk(2.0), 15), SR)
    r = subprocess.run([sys.executable, "-m", "comms.activity", str(f)], cwd=ROOT, capture_output=True, text=True)
    segs = json.loads(r.stdout)["segments"]
    assert segs and all(s["kind"] in KINDS and isinstance(s["snr_db"], float) for s in segs)
    raw = (fm(0.7 * S.afsk(2.0), 15) * 32767).clip(-32768, 32767).astype("<i2").tobytes()
    r = subprocess.run([sys.executable, "-m", "comms.activity", "-", "--sr", str(SR)], cwd=ROOT,
                       input=raw, capture_output=True)
    ev = [json.loads(line) for line in r.stdout.splitlines()]
    assert ev[0]["event"] == "open" and ev[-1]["event"] == "segment" and ev[-1]["kind"] == "data"


# --- real recordings ------------------------------------------------------------------------------
real = pytest.mark.skipif(not AUDIO.exists(), reason="fixture recordings not on this machine")


def segs_of(name):
    return detect(str(AUDIO / name))["segments"]


@real
def test_real_afsk_bursts():
    s = segs_of("AFSK_15702542.ogg")
    assert [round(x["start"], -1) for x in s] == [10, 70, 130, 190, 310] and {x["kind"] for x in s} == {"data"}


@real
def test_real_beacon():
    s = segs_of("CW_15714351.ogg")
    assert {x["kind"] for x in s} == {"morse"} and len(s) >= 9
    assert all(700 < x["tone_hz"] < 900 for x in s)


@real
def test_real_iss_voice():
    s = segs_of("FM_15701964.ogg")
    v = [x for x in s if x["kind"] == "voice"]
    assert any(x["start"] <= 14.5 and x["end"] >= 19.5 for x in v), s


@real
@pytest.mark.parametrize("f", ["FM_15714735.ogg", "FM_15701319.ogg"])
def test_real_empty_passes(f):
    assert segs_of(f) == []
