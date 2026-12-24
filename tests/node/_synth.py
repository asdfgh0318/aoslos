"""An FM repeater pass as the antenna would get it: noise, then a carrier with speech or a tone, moving with the Doppler shift."""
import numpy as np


def signal(audio, sr_audio, rate, offset, doppler, t0, on, snr_db, seed=1, dev=3000.0):
    """audio at sr_audio; on = [(start, end)] seconds with a carrier; doppler(t) -> Hz."""
    n = int(len(audio) / sr_audio * rate)
    t = np.arange(n) / rate
    a = np.interp(t, np.arange(len(audio)) / sr_audio, audio)
    grid = np.arange(0, t[-1] + 1, 0.25)
    shift = np.interp(t, grid, [doppler(t0 + g) for g in grid])
    x = np.exp(1j * 2 * np.pi * np.cumsum(offset + shift + dev * a) / rate)
    gate = np.zeros(n)
    for s, e in on:
        gate[int(s * rate): int(e * rate)] = 1
    rng = np.random.default_rng(seed)
    sigma = np.sqrt(10 ** (-snr_db / 10) * rate / 16000 / 2)          # snr in 16 kHz
    return (x * gate + sigma * (rng.normal(size=n) + 1j * rng.normal(size=n))).astype(np.complex64)
