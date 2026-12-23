"""Activity detector on synthetic audio and on real SatNOGS fixtures.
Run: .venvs/live/bin/python -m pytest -q tests/live"""
import sys
from pathlib import Path
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
from server.segmenter import Segmenter, classify_simple  # noqa: E402
import synth  # noqa: E402

AUDIO = ROOT / "data/fixtures/audio"


def run(pcm, chunk=8000, **kw):
    s, out = Segmenter(**kw), []
    for i in range(0, len(pcm), chunk):
        out += s.feed(pcm[i:i + chunk])
    return out + s.flush()


def test_silence_gives_nothing():
    assert run(synth.to_pcm(synth.ssb_noise(30))) == []
    assert run(synth.to_pcm(synth.fm_noise(30))) == []


def test_morse_on_ssb_noise_rises():
    x = np.concatenate([np.zeros(8 * 16000), synth.morse("SOS DE SP5XYZ"), np.zeros(4 * 16000)])
    x = x + synth.ssb_noise(len(x) / 16000, seed=3)
    segs = run(synth.to_pcm(x))
    assert segs, "keyed tone not detected"
    assert all(s[4] == "rise" for s in segs)
    start, end = segs[0][0], segs[-1][1]
    assert 7.5 <= start <= 8.5, start
    whole = np.concatenate([s[2] for s in segs])
    assert classify_simple(whole) == "morse"


def test_fm_quieting_detected():
    x = synth.fm_quieting(10, 6, 6)
    segs = run(synth.to_pcm(x))
    assert len(segs) == 1, [(s[0], s[1]) for s in segs]
    st, en, pcm, snr, trig = segs[0]
    assert trig == "quieting"
    assert abs(st - 10) < 0.3 and abs(en - 16) < 0.5, (st, en)
    assert snr > 10
    assert classify_simple(pcm) == "voice"


def test_long_activity_is_cut_into_pieces():
    x = synth.fm_quieting(5, 30, 3)
    segs = run(synth.to_pcm(x), max_s=12)
    assert len(segs) == 3, [(s[0], s[1]) for s in segs]
    assert all(s[1] - s[0] <= 12.01 for s in segs)
    assert abs(segs[1][0] - segs[0][1]) < 0.11          # contiguous


def test_chunk_size_does_not_matter():
    x = synth.to_pcm(synth.fm_quieting(8, 5, 4))
    a = [(round(s[0], 1), round(s[1], 1)) for s in run(x, chunk=8000)]
    b = [(round(s[0], 1), round(s[1], 1)) for s in run(x, chunk=777)]
    assert a == b


@pytest.mark.skipif(not (AUDIO / "FM_15701964.ogg").exists(), reason="fixtures not downloaded")
def test_real_iss_fm_pass_has_activity_and_noise_only_recording_has_none():
    from server.feed import load16k
    iss = run(load16k(str(AUDIO / "FM_15701964.ogg")))     # ISS voice repeater, strong quieting
    assert len(iss) >= 5 and all(s[4] == "quieting" for s in iss)
    so50 = run(load16k(str(AUDIO / "FM_15714697.ogg")))    # SO-50, PE0SAT-21: no quieting at all
    assert so50 == []
