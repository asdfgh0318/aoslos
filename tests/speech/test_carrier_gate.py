"""The noise reference of the carrier gate (found in review, 23 Dec 2026). No speech model needed."""
import numpy as np
from comms import speech as S


def fm(*parts):
    rng = np.random.default_rng(1)
    return np.concatenate([rng.normal(0, s, int(t * S.SR)).astype(np.float32) for t, s in parts])


def test_live_carrier_of_five_minutes_stays_a_carrier():
    x, g, got = fm((30, 0.2), (300, 0.02), (30, 0.2)), S.CarrierGate(), []
    for i in range(0, len(x), 2 * S.SR):
        hf, flat, _ = S._frame_bands(x[i:i + 2 * S.SR])
        g.update(hf, flat)
        got.append(g.carrier(hf))
    got = np.concatenate(got)
    assert got[310:3290].mean() > 0.99 and got[:290].mean() < 0.01 and got[3310:].mean() < 0.01


def test_file_ending_in_a_long_carrier_keeps_the_early_over():
    regs, is_fm = S.find_regions(fm((60, 0.2), (10, 0.02), (60, 0.2), (130, 0.02)))
    assert is_fm and len(regs) == 2 and abs(regs[0][0] - 60) < 0.5 and abs(regs[0][1] - 70) < 0.5


def test_empty_audio_needs_no_model():
    assert S.transcribe(None, audio=np.zeros(0, np.float32))["segments"] == []
