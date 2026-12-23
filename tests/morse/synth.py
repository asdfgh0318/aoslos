"""Synthetic Morse for the decoder tests: keyed tone with soft edges, drift and white noise.

SNR is given in a 2500 Hz noise bandwidth (the usual convention for CW reports), so 0 dB here is
about +13 dB in the decoder's 120 Hz bandwidth.
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from comms.morse import keying  # noqa: E402


def morse_audio(text, wpm, fs=48000, f0=700.0, drift_hz_s=0.0, doppler_hz=0.0, snr_db=10.0,
                lead_s=1.0, tail_s=1.0, jitter=0.0, rise_ms=5.0, seed=0, farnsworth_wpm=None,
                max_rate_hz_s=None):
    """Return (samples, key-down intervals in seconds).

    drift_hz_s: linear drift; doppler_hz: extra S-curve like a satellite pass (tanh shape),
    total swing doppler_hz over the whole signal. jitter: relative std of element lengths.
    max_rate_hz_s: shrink doppler_hz so that the steepest drift stays under this.
    farnsworth_wpm: if given, character and word gaps are stretched to this slower speed.
    """
    rng = np.random.default_rng(seed)
    dit = 1.2 / wpm
    gap_unit = dit
    if farnsworth_wpm:
        # ARRL Farnsworth: extra time goes into char and word gaps
        ta = (60 * wpm - 37.2 * farnsworth_wpm) / (wpm * farnsworth_wpm)
        gap_unit = ta / 19 * 1  # length of one "unit" of char/word gap
    t = lead_s
    marks = []
    for down, units in keying(text):
        if down:
            d = units * dit * (1 + jitter * rng.standard_normal())
            marks.append((t, t + max(d, 0.3 * dit)))
            t += max(d, 0.3 * dit)
        else:
            if units == 1:
                d = dit
            else:
                d = units * (gap_unit if farnsworth_wpm else dit)
            t += max(d * (1 + jitter * rng.standard_normal()), 0.3 * dit)
    total = t + tail_s
    n = int(total * fs)
    tt = np.arange(n) / fs
    # keying envelope with raised-cosine edges
    key = np.zeros(n)
    r = max(1, int(rise_ms / 1000 * fs))
    ramp = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, r))
    for a, b in marks:
        i0, i1 = int(a * fs), int(b * fs)
        key[i0:i1] = 1.0
        k = min(r, (i1 - i0) // 2)
        if k > 0:
            key[i0:i0 + k] *= ramp[:k] if k == r else np.linspace(0, 1, k)
            key[i1 - k:i1] *= (ramp[:k] if k == r else np.linspace(0, 1, k))[::-1]
    f = f0 + drift_hz_s * (tt - total / 2)
    if doppler_hz and max_rate_hz_s:  # steepest slope of the S-curve is 3 * swing / total
        doppler_hz = min(doppler_hz, max_rate_hz_s * total / 3)
    if doppler_hz:
        f = f - 0.5 * doppler_hz * np.tanh((tt - total / 2) / (total / 6))
    phase = 2 * np.pi * np.cumsum(f) / fs
    amp = 1.0
    tone = amp * key * np.sin(phase)
    # noise power in 2500 Hz: sigma^2 * 2500 / (fs/2) ; tone power amp^2/2
    sigma2 = (amp ** 2 / 2) / (10 ** (snr_db / 10)) * (fs / 2) / 2500
    noise = rng.standard_normal(n) * np.sqrt(sigma2)
    x = tone + noise
    x = x / (np.max(np.abs(x)) + 1e-9) * 0.8
    return x.astype(np.float32), marks


def char_error_rate(ref, hyp):
    """Levenshtein distance / len(ref), on the text with spaces collapsed."""
    a = ' '.join(ref.upper().split())
    b = ' '.join(hyp.upper().split())
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / max(1, len(a))
