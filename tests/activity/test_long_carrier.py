"""A transmission that stays up must not become its own noise reference (found in review, 23 Dec 2026)."""
import numpy as np
from comms.activity import ActivityDetector, regime_for_mode


def fm(rng, sr, *parts):
    return np.concatenate([rng.normal(0, s, int(t * sr)).astype(np.float32) for t, s in parts])


def run(x, sr=16000, mode="fm"):
    d, out = ActivityDetector(sr, mode), []
    for i in range(0, len(x), sr):
        out += d.feed(x[i:i + sr])
    return out + d.flush()


def test_nine_minute_carrier_is_one_segment():
    x = fm(np.random.default_rng(1), 16000, (30, 0.1), (540, 0.01), (30, 0.1))
    s, = run(x)
    assert abs(s["start"] - 30) < 1 and abs(s["end"] - 570) < 2


def test_volume_drop_is_learned_after_half_an_hour():
    x = fm(np.random.default_rng(2), 16000, (30, 0.1), (2000, 0.01))
    s = run(x)
    assert len(s) == 1 and s[0]["end"] < 1950


def test_nan_and_mode_names():
    x = fm(np.random.default_rng(3), 16000, (30, 0.1), (8, 0.01), (30, 0.1))
    x[5000:5010] = np.nan
    assert len(run(x)) == 1
    assert regime_for_mode("  ") == "auto" and regime_for_mode("NFM") == "fm" and regime_for_mode("DUV") == "fm"
