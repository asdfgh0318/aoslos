"""Synthetic test audio, 16 kHz int16. Made here, never transmitted."""
import numpy as np

SR = 16000
MORSE = {"S": "...", "O": "---", "D": "-..", "E": ".", "P": ".--.", "5": ".....", "X": "-..-", "Y": "-.--",
         "Z": "--..", "C": "-.-.", "Q": "--.-"}


def morse(text, wpm=18, tone=700, amp=0.3, sr=SR):
    dot = 1.2 / wpm
    out = []
    for w, word in enumerate(text.split()):
        if w:
            out.append(np.zeros(int(sr * dot * 7)))
        for c, ch in enumerate(word):
            if c:
                out.append(np.zeros(int(sr * dot * 3)))
            for k, sym in enumerate(MORSE[ch]):
                if k:
                    out.append(np.zeros(int(sr * dot)))
                n = int(sr * dot * (1 if sym == "." else 3))
                t = np.arange(n) / sr
                # 5 ms raised-cosine edges, as transmitters do; hard edges click over the whole audio band
                r = min(int(sr * 0.005), n // 2)
                env = np.ones(n)
                env[:r] = 0.5 - 0.5 * np.cos(np.pi * np.arange(r) / r)
                env[n - r:] = env[:r][::-1]
                out.append(amp * env * np.sin(2 * np.pi * tone * t))
    return np.concatenate(out)


def ssb_noise(seconds, level=0.01, seed=0):
    """Quiet band-limited (300-2700 Hz) noise, like an SSB/CW receiver output."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    x = rng.normal(0, 1, n)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    X[(f < 300) | (f > 2700)] = 0
    x = np.fft.irfft(X, n)
    # plus a floor 40 dB lower over the whole band: no real receiver output is exactly silent outside its filter
    return level * x / (x.std() + 1e-12) + rng.normal(0, level * 0.01, n)


def fm_noise(seconds, level=0.3, seed=0):
    """Loud white noise, like an unsquelched FM demodulator with no signal."""
    return np.random.default_rng(seed).normal(0, level, int(seconds * SR))


def voice_like(seconds, seed=1):
    """Syllable-modulated harmonic signal in the voice band (no real words)."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    f0 = 140 + 30 * np.sin(2 * np.pi * 0.7 * t)
    ph = 2 * np.pi * np.cumsum(f0) / SR
    x = sum(np.sin(k * ph) / k for k in range(1, 15))
    env = 0.5 + 0.5 * np.sin(2 * np.pi * 4 * t + rng.uniform(0, 6))
    return 0.2 * x * env / np.abs(x).max()


def fm_quieting(noise_s, signal_s, after_s, seed=0):
    """FM noise, then a station keys up: noise drops 20 dB and voice appears, then noise again."""
    a = fm_noise(noise_s, seed=seed)
    b = fm_noise(signal_s, level=0.03, seed=seed + 1) + voice_like(signal_s)
    c = fm_noise(after_s, seed=seed + 2)
    return np.concatenate([a, b, c])


def to_pcm(x):
    return (np.clip(x, -1, 1) * 32767).astype("<i2")
