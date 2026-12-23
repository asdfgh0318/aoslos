"""Synthetic receiver audio for the activity detector tests.

FM audio is made the way a receiver makes it: a complex baseband signal (FM-modulated carrier plus
band-limited complex noise) goes through a quadrature FM demodulator, so "no signal" is loud noise
and a carrier quiets it, as in the SatNOGS recordings. SSB audio is band-limited noise plus the
signal, as after an SSB/CW demodulator.

The "voice" here is a crude vowel synthesiser (pulse train through formant resonators, syllable
envelope). It is not speech; the real-speech check is the ISS recording in eval_fixtures.py.
"""

import numpy as np
from scipy import signal

SR = 48000
MORSE = {"A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
         "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
         "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
         "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
         "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----."}


def morse_keying(text, wpm, sr=SR):
    """0/1 keying envelope (with 5 ms soft edges) for `text` at `wpm` (PARIS timing)."""
    dit = 1.2 / wpm
    seq = []
    for w, word in enumerate(text.upper().split()):
        if w:
            seq.append((0, 7))
        for c, ch in enumerate(word):
            if c:
                seq.append((0, 3))
            for e, el in enumerate(MORSE[ch]):
                if e:
                    seq.append((0, 1))
                seq.append((1, 1 if el == "." else 3))
    env = np.concatenate([np.full(int(round(n * dit * sr)), v, dtype=float) for v, n in seq])
    k = np.hanning(int(0.005 * sr))
    return np.convolve(env, k / k.sum(), mode="same")


def vowelish(dur, sr=SR, seed=0, f0=120.0, syll_hz=4.0):
    """Pulse train through 3 formant resonators that change every syllable, with pauses."""
    rng = np.random.default_rng(seed)
    n = int(dur * sr)
    t = np.arange(n) / sr
    f = f0 * (1 + 0.15 * np.sin(2 * np.pi * 0.7 * t) + 0.03 * rng.standard_normal() )
    phase = np.cumsum(f / sr)
    pulses = np.diff(np.floor(phase), prepend=0.0)
    out = np.zeros(n)
    syl = int(sr / syll_hz)
    vowels = [(700, 1200, 2600), (300, 2300, 3000), (500, 900, 2400), (400, 2000, 2600), (600, 1700, 2500)]
    for i in range(0, n, syl):
        seg = pulses[i:i + syl]
        fm = vowels[rng.integers(len(vowels))]
        y = np.zeros_like(seg)
        for fc in fm:
            b, a = signal.iirpeak(fc, Q=6, fs=sr)
            y += signal.lfilter(b, a, seg)
        env = np.sin(np.linspace(0, np.pi, len(seg))) ** 2
        if rng.random() < 0.25:      # pauses between words
            env *= 0.0
        out[i:i + syl] = y * env
    # level set as a transmitter's microphone limiter would: rare peaks clipped, so that the RMS is close
    # to that of real speech prepared the same way (calibrate.py)
    return np.clip(out / (np.percentile(np.abs(out), 99.5) + 1e-12), -1, 1)


def afsk(dur, sr=SR, baud=1200, mark=1200, space=2200, seed=1):
    rng = np.random.default_rng(seed)
    nb = int(dur * baud)
    bits = rng.integers(0, 2, nb)
    f = np.repeat(np.where(bits, mark, space), int(sr / baud))
    return np.sin(2 * np.pi * np.cumsum(f) / sr)


def fm_channel(audio, cnr_db, sr=SR, dev=3000.0, bw=16000.0, seed=2, present=None):
    """FM-modulate `audio` (-1..1), add complex noise of bandwidth `bw` at carrier-to-noise ratio
    `cnr_db` where `present` (bool mask) is true, and demodulate. Returns demodulated audio scaled
    so that full deviation is about 0.5."""
    rng = np.random.default_rng(seed)
    n = len(audio)
    phase = 2 * np.pi * dev * np.cumsum(audio) / sr
    carrier = np.exp(1j * phase)
    if present is not None:
        carrier = carrier * present
    noise = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    b = signal.firwin(129, bw / 2, fs=sr)
    noise = signal.lfilter(b, 1.0, noise)
    noise /= np.sqrt(np.mean(np.abs(noise) ** 2))
    x = carrier * 10 ** (cnr_db / 20) + noise
    d = np.angle(x[1:] * np.conj(x[:-1]))
    d = np.concatenate([[0.0], d]) * sr / (2 * np.pi * dev) * 0.5
    return d.astype(np.float32)


def ssb_channel(sig, snr_db_2500, sr=SR, seed=3, gain_db=None):
    """Band-limited (300-3000 Hz) noise plus `sig`; `snr_db_2500` is signal power over noise power
    in 2500 Hz. `gain_db` (array) applies a slowly changing receiver gain to everything. A small
    out-of-band floor (-60 dB) mimics filter leakage."""
    rng = np.random.default_rng(seed)
    n = len(sig)
    sos = signal.butter(6, [300, 3000], btype="band", fs=sr, output="sos")
    noise = signal.sosfilt(sos, rng.standard_normal(n))
    noise /= np.sqrt(np.mean(noise ** 2)) / np.sqrt(2700 / 2500)  # power 1 in 2500 Hz
    ps = np.mean(sig[np.abs(sig) > 0] ** 2) if np.any(sig) else 1.0
    s = sig / np.sqrt(ps) * 10 ** (snr_db_2500 / 20)
    x = 0.05 * (noise + s) + 0.00005 * rng.standard_normal(n)
    if gain_db is not None:
        x = x * 10 ** (gain_db / 20)
    return x.astype(np.float32)


def place(total_s, parts, sr=SR):
    """Build a signal of total_s seconds with (start_s, array) parts added in."""
    y = np.zeros(int(total_s * sr))
    for start, a in parts:
        i = int(start * sr)
        y[i:i + len(a)] += a[: len(y) - i]
    return y


def mask(total_s, spans, sr=SR):
    m = np.zeros(int(total_s * sr))
    for a, b in spans:
        m[int(a * sr):int(b * sr)] = 1.0
    return m
