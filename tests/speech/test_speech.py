"""Tests for comms/speech.py.

    .venvs/speech/bin/python -m pytest tests/speech -q                 # everything (loads the model)
    .venvs/speech/bin/python -m pytest tests/speech -q -m "not model"  # logic only, seconds

Tests that need git-ignored data (fixtures, LibriSpeech sample) are skipped when it is missing.
"""
import json, os, subprocess, sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
from comms import speech as S  # noqa: E402
import calibrate as C          # noqa: E402

AUDIO = ROOT / "data" / "fixtures" / "audio"
SR = S.SR
model = pytest.mark.model


def need(p):
    if not Path(p).exists():
        pytest.skip(f"missing {p}")
    return str(p)


def seg(text="hello from the satellite", wp=0.95, no_speech=0.0, cr=1.0, dur=3.0, region=3.0):
    return {"text": text, "wp": wp, "no_speech": no_speech, "cr": cr, "start": 0.0, "end": dur, "region_s": region}


class Fake:
    """Backend that returns one confident segment covering the piece it is given."""
    name, min_conf = "fake", 0.7

    def __init__(self):
        self.pieces = []

    def run(self, a, lang=None):
        self.pieces.append(len(a) / SR)
        return [{**seg("over", dur=len(a) / SR), "lang": "en", "lang_p": 1.0, "logprob": 0.0}]


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setitem(S._LOADED, "small", f)
    return f


def fm(parts, quiet_db=20, seed=0):
    """[(seconds, carrier?)] -> open-squelch noise, quieted while there is a carrier."""
    rng = np.random.default_rng(seed)
    return np.concatenate([rng.normal(0, 0.2, int(s * SR)) * (10 ** (-quiet_db / 20) if c else 1.0)
                           for s, c in parts]).astype(np.float32)


# ---- guard

@pytest.mark.parametrize("s,why", [
    (seg(), None),
    (seg("Thanks for watching!"), "noise-phrase"),
    (seg("Thank you."), "noise-phrase"),
    (seg("Sous-titres réalisés par la communauté d'Amara.org"), "noise-phrase"),
    (seg(""), "empty"), (seg("..."), "empty"),
    (seg(no_speech=0.9), "no-speech"),
    (seg(cr=12.0), "repetitive"),
    (seg(wp=0.3), "low-confidence"),
    (seg(region=0.6), "too-short"),
    (seg("a" * 200, dur=2.0), "too-fast"),
])
def test_guard(s, why):
    assert S.judge(s, min_conf=0.7)[1] == why


def test_thanks_inside_a_real_sentence_is_kept():
    assert S.judge(seg("Thank you for the contact, five nine"), min_conf=0.7)[1] is None


# ---- carrier gate

def test_gate_finds_the_over():
    regs, noise = S.find_regions(fm([(5, 0), (4, 1), (5, 0)]))
    assert noise and len(regs) == 1
    assert abs(regs[0][0] - 5) < 0.5 and abs(regs[0][1] - 9) < 0.5


def test_gate_finds_an_over_longer_than_the_noise():
    # regression: with a 75th-percentile reference a long over hid itself
    regs, _ = S.find_regions(fm([(2, 0), (15, 1), (2, 0)]))
    assert len(regs) == 1 and regs[0][1] - regs[0][0] > 14


def test_gate_silent_on_plain_noise():
    assert S.find_regions(fm([(60, 0)])) == ([], True)


# ---- streaming logic, no model

def feed_all(st, a, chunk):
    out = []
    for i in range(0, len(a), int(chunk * SR)):
        out += st.feed(a[i:i + int(chunk * SR)])
    return out + st.flush()


@pytest.mark.parametrize("chunk", [0.5, 2.0, 3.0, 5.0])
def test_stream_same_overs_for_any_chunk_size(fake, chunk):
    a = fm([(5, 0), (4, 1), (4, 0), (3, 1), (5, 0)])
    out = feed_all(S.Streamer(model="small"), a, chunk)
    assert len(out) == 2
    assert abs(out[0]["start"] - 5) < 0.5 and abs(out[0]["end"] - 9) < 0.5
    assert abs(out[1]["start"] - 13) < 0.5 and abs(out[1]["end"] - 16) < 0.5


def test_stream_cuts_a_long_over(fake):
    out = feed_all(S.Streamer(model="small", max_utt=8.0), fm([(5, 0), (30, 1), (5, 0)]), 2.0)
    assert len(out) >= 4 and max(fake.pieces) <= 8.5
    assert sum(fake.pieces) == pytest.approx(30, abs=2)


def test_stream_noise_keeps_no_backlog(fake):
    st = S.Streamer(model="small")
    assert feed_all(st, fm([(60, 0)]), 3.0) == []
    assert len(st.buf) / SR < 5 and not fake.pieces


# ---- real model and real audio

@model
@pytest.mark.parametrize("name", ["FM_15714689", "FM_15701494", "FM_15707916", "CW_15714968", "AFSK_15702542", "AFSK_15703807"])
def test_no_text_on_recordings_without_voice(name):
    assert S.transcribe(need(AUDIO / f"{name}.ogg"))["segments"] == []


@model
def test_iss_contact_read_and_nothing_else():
    r = S.transcribe(need(AUDIO / "FM_15701964.ogg"))
    assert len(r["segments"]) == 1
    s = r["segments"][0]
    assert 13 < s["start"] < 17 and 18 < s["end"] < 22
    t = s["text"].lower()
    assert "victor kilo 2" in t and "listening on the iss" in t


@model
def test_read_speech_in_satellite_noise():
    import sweep
    need(C.LIBRI); need(C.NOISE_FILE)
    noise, rng = S.load_audio(str(C.NOISE_FILE)), np.random.default_rng(99)
    wers = []
    for _, ref, clean in C.libri(8):
        d = S.transcribe(None, audio=C.synth_pass(clean, noise, 10, rng))
        wers.append(sweep.wer(ref, " ".join(s["text"] for s in d["segments"])))
    assert np.mean(wers) < 0.35, wers


@model
def test_cli_contract():
    p = subprocess.run([sys.executable, "-m", "comms.speech", need(AUDIO / "FM_15701964.ogg"), "--start", "10", "--end", "30"],
                       cwd=ROOT, capture_output=True, text=True, check=True)
    r = json.loads(p.stdout)                     # exactly one JSON object
    assert r["model"] and len(r["segments"]) == 1
    s = r["segments"][0]
    assert {"start", "end", "text", "lang", "conf"} <= set(s) and 0 <= s["conf"] <= 1
    assert 13 < s["start"] < 17                  # seconds from the start of the recording, not of the cut
