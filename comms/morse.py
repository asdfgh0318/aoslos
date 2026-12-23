"""Morse (CW) decoder for Aoslos.

Contract (docs/comms-format.md):

    python -m comms.morse FILE.ogg
    -> {"segments":[{"start":s,"end":s,"text":"...","wpm":x,"conf":0..1,"tone_hz":x}]}

Each segment also carries "snr_db" (mark level above the noise floor, dB), which the
comms.json event format has a field for.

How it works, in order:

1. Resample to 8 kHz.
2. Find the tone and track it. A short-time spectrum (32 ms window, 8 ms hop) is taken; for every
   frequency bin and every 1 s window the "keying contrast" is measured: the 90th minus the 20th
   percentile of the level, after taking the maximum over +-2 bins so that a drifting tone still
   counts as one. A keyed tone has a large contrast; noise has a small one, and so does a steady
   or slowly sweeping carrier (a birdie, an unmodulated transmitter), which is what lets the
   tracker ignore them. A Viterbi path through those scores follows the tone as it drifts
   (Doppler), with a small cost per bin moved and a larger cost for a jump to another signal.
3. Mix the tracked tone down to 0 Hz along that path, low-pass (+-60 Hz) and take the power
   envelope at 200 samples a second.
4. Adaptive threshold: a running noise floor and a running mark level are estimated from the
   envelope; the threshold sits half-way between them (in dB), with hysteresis.
5. Timing: the dot length is the one that best explains all mark lengths as 1 or 3 units and all
   gaps as 1, 3 or 7 units (grid search, robust to outliers), corrected for mark/space bias from
   the filter. The envelope is then re-smoothed to suit that speed and thresholded again.
   While decoding, the dot length follows slow speed changes.
6. Decode the symbols with the ITU table. An unknown pattern becomes "*".
7. Confidence = geometric mean of four parts: signal-to-noise, how well the timings fit whole
   units, the share of characters that were valid Morse, and whether the text is more than a
   string of E, I and T (what noise decodes to); lowered for very short decodes. It is a score
   for ranking, not a calibrated probability.

A streaming decoder (`MorseStream`) is fed chunks of audio and returns finished segments as soon
as the transmission pauses, for the live pipeline (see PLAN.md, communications mode).

Only receives and decodes. It never transmits anything.
"""

from __future__ import annotations

import argparse
import json
import math
import sys

import numpy as np
from scipy import signal
from scipy.stats import gamma as gamma_dist
from scipy.ndimage import maximum_filter1d, median_filter, percentile_filter, uniform_filter1d

FS = 8000           # internal sample rate
NFFT = 256          # 32 ms analysis window, 31.25 Hz bins
HOP = 64            # 8 ms hop for the spectrum
ENV_RATE = 200      # envelope samples per second (5 ms)
ENV_DEC = FS // ENV_RATE
BLOCK_FRAMES = 32   # tone-tracking block: 32 frames = 0.256 s
WIN_FRAMES = 125    # keying-contrast window: 1 s
JUMP_HZ = 200.0     # track step between two blocks (0.256 s) that means another signal, not drift
LPF_HZ = 60.0       # half-bandwidth around the tracked tone
SEG_GAP_S = 3.0     # a silence this long ends a segment
MIN_CONF = 0.5      # segments under this confidence are dropped (noise decodes score 0.3-0.45)
MIN_MARKS = 4
SMOOTH_DITS = 0.5   # second-pass envelope smoothing, in dot lengths

CODE = {
    'A': '.-', 'B': '-...', 'C': '-.-.', 'D': '-..', 'E': '.', 'F': '..-.', 'G': '--.',
    'H': '....', 'I': '..', 'J': '.---', 'K': '-.-', 'L': '.-..', 'M': '--', 'N': '-.',
    'O': '---', 'P': '.--.', 'Q': '--.-', 'R': '.-.', 'S': '...', 'T': '-', 'U': '..-',
    'V': '...-', 'W': '.--', 'X': '-..-', 'Y': '-.--', 'Z': '--..',
    '0': '-----', '1': '.----', '2': '..---', '3': '...--', '4': '....-', '5': '.....',
    '6': '-....', '7': '--...', '8': '---..', '9': '----.',
    '.': '.-.-.-', ',': '--..--', '?': '..--..', "'": '.----.', '!': '-.-.--', '/': '-..-.',
    '(': '-.--.', ')': '-.--.-', '&': '.-...', ':': '---...', ';': '-.-.-.', '=': '-...-',
    '+': '.-.-.', '-': '-....-', '_': '..--.-', '"': '.-..-.', '$': '...-..-', '@': '.--.-.',
    # prosigns sent as one character
    '<SK>': '...-.-', '<SOS>': '...---...', '<HH>': '........', '<SN>': '...-.',
}
DECODE = {v: k for k, v in CODE.items()}


# ----------------------------------------------------------------------------------------------
# Helpers shared with the tests

def keying(text: str):
    """Text -> list of (key_down: bool, units: int). Prosigns are written <SK>, <SOS> ..."""
    out = []
    tokens = []
    i = 0
    t = text.upper()
    while i < len(t):
        if t[i] == '<':
            j = t.index('>', i)
            tokens.append(t[i:j + 1])
            i = j + 1
        else:
            tokens.append(t[i])
            i += 1
    word = False
    for tok in tokens:
        if tok == ' ':
            word = True
            continue
        code = CODE[tok]
        if out:
            out.append((False, 7 if word else 3))
        word = False
        for k, s in enumerate(code):
            if k:
                out.append((False, 1))
            out.append((True, 1 if s == '.' else 3))
    return out


def load_audio(path: str):
    """Read an audio file (ogg/wav/flac) to mono float, returns (samples, rate)."""
    import soundfile as sf
    x, fs = sf.read(path, dtype='float32', always_2d=True)
    return x.mean(axis=1), int(fs)


def to_internal_rate(x, fs):
    x = np.asarray(x, dtype=np.float64)
    if fs == FS:
        return x
    g = math.gcd(int(fs), FS)
    return signal.resample_poly(x, FS // g, int(fs) // g)


# ----------------------------------------------------------------------------------------------
# 1-2. Tone tracking

def _spectrum(x):
    n = (len(x) - NFFT) // HOP + 1
    win = np.hanning(NFFT)
    out = np.empty((n, NFFT // 2 + 1))
    view = np.lib.stride_tricks.sliding_window_view(x, NFFT)[::HOP]
    for i in range(0, n, 4096):
        out[i:i + 4096] = np.abs(np.fft.rfft(view[i:i + 4096] * win, axis=1)) ** 2
    return out.T  # (bins, frames)


def track_tone(x, fmin=150.0, fmax=3800.0):
    """Follow the strongest keyed tone. Returns dict(t, f, score) per 0.256 s block, or None."""
    if len(x) < NFFT * 8:
        return None
    P = _spectrum(x)
    df = FS / NFFT
    b0, b1 = int(fmin / df), min(int(fmax / df) + 1, P.shape[0])
    Pb = P[b0:b1]
    L = 10 * np.log10(uniform_filter1d(Pb, 3, axis=1) + 1e-20)
    Lm = maximum_filter1d(L, 5, axis=0)
    nb, nt = Lm.shape
    centers = np.arange(BLOCK_FRAMES // 2, nt, BLOCK_FRAMES)
    if len(centers) == 0:
        centers = np.array([nt // 2])
    hi = np.empty((len(centers), nb))
    lo = np.empty((len(centers), nb))
    half = WIN_FRAMES // 2
    Lp = np.pad(Lm, ((0, 0), (half, half)), mode='symmetric')
    view = np.lib.stride_tricks.sliding_window_view(Lp, 2 * half + 1, axis=1)  # (bins, frames, win)
    for i in range(0, len(centers), 64):
        c = centers[i:i + 64]
        q = np.percentile(view[:, c, ::2], [20, 90], axis=2)  # (2, bins, blocks), every 2nd frame
        lo[i:i + 64], hi[i:i + 64] = q[0].T, q[1].T
    C = hi - lo
    c0 = np.median(C)
    S = np.clip(C - c0 - 2.0, 0, None)
    # The skirt of a strong carrier that drifts slowly also shows contrast. Ignore a bin when a
    # bin within +-3 of it is over 10 dB louder and is itself steady.
    steady = np.where(S <= 0, hi, -np.inf)
    S[maximum_filter1d(steady, 7, axis=1, mode='nearest') > hi + 10.0] = 0.0
    if not np.any(S > 0):
        return None

    # Viterbi: small moves cost lam dB per bin, a jump anywhere costs J.
    lam, J, maxd = 1.5, 12.0, 2
    B = len(centers)
    back = np.zeros((B, nb), dtype=np.int32)
    score = S[0].copy()
    idx = np.arange(nb)
    for b in range(1, B):
        best = score.copy()
        arg = idx.copy()
        for d in range(1, maxd + 1):
            # from f-d to f
            cand = np.full(nb, -np.inf)
            cand[d:] = score[:-d] - lam * d
            m = cand > best
            best[m] = cand[m]
            arg[m] = idx[m] - d
            cand = np.full(nb, -np.inf)
            cand[:-d] = score[d:] - lam * d
            m = cand > best
            best[m] = cand[m]
            arg[m] = idx[m] + d
        jb = score.max() - J
        m = jb > best
        best[m] = jb
        arg[m] = int(score.argmax())
        score = best + S[b]
        score -= score.max()  # keep numbers small
        back[b] = arg
    path = np.empty(B, dtype=np.int32)
    path[-1] = int(score.argmax())
    for b in range(B - 1, 0, -1):
        path[b - 1] = back[b, path[b]]

    # Refine each block's frequency from the frames where the tone is on.
    freqs = np.full(B, np.nan)
    sp = S[np.arange(B), path]
    for b in range(B):
        if sp[b] <= 0:
            continue
        k = path[b]
        a0 = b * BLOCK_FRAMES
        a1 = min(nt, a0 + BLOCK_FRAMES)
        on = Lm[k, a0:a1] > lo[b, k] + 0.5 * C[b, k]
        if on.sum() < 2:
            continue
        k0, k1 = max(0, k - 3), min(nb, k + 4)
        spec = Pb[k0:k1, a0:a1][:, on].sum(axis=1)
        j = int(np.argmax(spec))
        off = 0.0
        if 0 < j < len(spec) - 1:
            y0, y1, y2 = np.log(spec[j - 1:j + 2] + 1e-20)
            den = y0 - 2 * y1 + y2
            if den < 0:
                off = 0.5 * (y0 - y2) / den
        freqs[b] = (b0 + k0 + j + off) * df
    good = ~np.isnan(freqs)
    if not good.any():
        return None
    bi = np.arange(B)
    freqs = np.interp(bi, bi[good], freqs[good])
    if B >= 5:
        freqs = median_filter(freqs, 5, mode='nearest')
    t = (centers * HOP + NFFT / 2) / FS
    return {'t': t, 'f': freqs, 'score': sp}


# ----------------------------------------------------------------------------------------------
# 3. Envelope

def envelope(x, track):
    """Power envelope at ENV_RATE of the tone following track['f'], plus the tone per sample."""
    t = np.arange(len(x)) / FS
    f = np.interp(t, track['t'], track['f'])
    # Where the tracker jumped to another signal, step instead of sweeping across what lies between.
    tb, fb = track['t'], track['f']
    for j in np.flatnonzero(np.abs(np.diff(fb)) > JUMP_HZ):
        i0, i1 = int(tb[j] * FS), int(tb[j + 1] * FS)
        im = (i0 + i1) // 2
        f[i0:im], f[im:i1] = fb[j], fb[j + 1]
    ph = 2 * np.pi * np.cumsum(f) / FS
    bb = x * np.exp(-1j * ph)
    sos = signal.butter(4, LPF_HZ, fs=FS, output='sos')
    bb = signal.sosfiltfilt(sos, bb)
    p = bb.real ** 2 + bb.imag ** 2
    m = len(p) // ENV_DEC
    env = p[:m * ENV_DEC].reshape(m, ENV_DEC).mean(axis=1)
    fenv = f[:m * ENV_DEC].reshape(m, ENV_DEC).mean(axis=1)
    return env, fenv


# ----------------------------------------------------------------------------------------------
# 4. Adaptive threshold

def _noise_k(w):
    """Shape of the gamma law followed by the noise envelope after a w-sample box filter
    (measured: 1.2 at w=1, 2.2 at 3, 5.1 at 8, 11.6 at 19)."""
    return 0.6 * w + 0.4


def _levels(E, smooth):
    """Smoothed dB envelope, running noise mean, running mark level and noise 99.9 % level,
    all in dB per sample."""
    w = max(1, int(round(smooth)))
    D = 10 * np.log10(uniform_filter1d(E, w) + 1e-20)
    blk = ENV_RATE // 2  # 0.5 s
    nbk = max(1, int(math.ceil(len(D) / blk)))
    Dp = np.pad(D, (0, nbk * blk - len(D)), mode='symmetric') if nbk * blk > len(D) else D
    q10, q95 = np.percentile(Dp.reshape(nbk, blk), [10, 95], axis=1)
    # The floor looks 10 s around: a run of long dashes (digits, "0" is five of them) can fill a
    # whole half-second block, so a short window would mistake the marks for the floor.
    floor_b = percentile_filter(q10, 30, size=min(21, nbk), mode='reflect')
    peak_b = maximum_filter1d(q95, 3, mode='nearest')
    k = _noise_k(w)
    # from the 10th percentile of the noise to its mean, and from its mean to its 99.9 %
    to_mean = -10 * math.log10(gamma_dist.ppf(0.10, k) / k)
    to_hi = 10 * math.log10(gamma_dist.ppf(0.999, k) / k)
    xc = (np.arange(nbk) + 0.5) * blk
    xs = np.arange(len(D))
    floor = np.interp(xs, xc, floor_b) + to_mean
    return D, floor, np.interp(xs, xc, peak_b), floor + to_hi


def _binarize(D, floor, peak, noise_hi, act_db, hyst=0.5):
    """Key-down where the envelope is above the threshold, with hysteresis; only where active.

    The threshold is the dB mid-point between the noise mean and the mark level, but at most
    6 dB under the mark level (so strong signals keep their timing) and never under the
    noise's own 99.9 % level (so noise alone rarely keys)."""
    thr = np.maximum(np.maximum(floor + 0.5 * (peak - floor), peak - 6.0), noise_hi + 0.5)
    active = (peak - floor) > act_db
    up = (D > thr + hyst) & active
    down = (D < thr - hyst) | ~active
    state = np.where(up, 1, np.where(down, 0, -1))
    idx = np.where(state >= 0, np.arange(len(state)), 0)
    np.maximum.accumulate(idx, out=idx)
    s = state[idx]
    s = np.where(s < 0, 0, s)  # before the first decision: key up
    return s.astype(np.int8)


def _runs(b):
    """Mark runs as (start, end) sample index pairs, end exclusive."""
    d = np.diff(np.concatenate(([0], b, [0])).astype(np.int8))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def _debounce(marks, min_mark, min_gap):
    out = [m for m in marks if m[1] - m[0] >= min_mark]
    merged = []
    for m in out:
        if merged and m[0] - merged[-1][1] < min_gap:
            merged[-1] = (merged[-1][0], m[1])
        else:
            merged.append(m)
    return merged


# ----------------------------------------------------------------------------------------------
# 5. Timing

def estimate_dit(marks, gaps):
    """Dot length (s) that best explains marks as 1|3 units and gaps as 1|3|7 units."""
    m = np.maximum(np.asarray(marks, dtype=float), 1e-3)
    g = np.maximum(np.asarray(gaps, dtype=float), 1e-3)
    cands = np.exp(np.linspace(math.log(0.020), math.log(0.35), 300))
    cap = 0.7
    cm = np.minimum(np.abs(np.log(m[:, None] / cands)), np.abs(np.log(m[:, None] / (3 * cands))))
    cost = np.minimum(cm, cap).sum(axis=0)
    if len(g):
        u = g[:, None] / cands
        cg = np.minimum.reduce([np.abs(np.log(u)), np.abs(np.log(u / 3)), np.abs(np.log(u / 7))])
        cg = np.where(u > 10, 0.0, np.minimum(cg, cap))
        cost = cost + 0.7 * cg.sum(axis=0)
    # a dot length no mark is close to is not credible
    return float(cands[int(np.argmin(cost))])


def _bias(marks, gaps, dit):
    """Mark lengthening (s): marks come out longer and gaps shorter by this much."""
    m = np.asarray(marks)
    km = np.where(m > 2 * dit, 3, 1)
    rm = np.median(m - km * dit)
    g = np.asarray([x for x in gaps if x < 6 * dit])
    if len(g):
        kg = np.where(g > 2 * dit, 3, 1)
        rg = np.median(g - kg * dit)
    else:
        rg = -rm
    return float(np.clip((rm - rg) / 2, -0.4 * dit, 0.4 * dit))


def _timing(marks_s, gaps_s):
    dit = estimate_dit(marks_s, gaps_s)
    bias = _bias(marks_s, gaps_s, dit)
    dit = estimate_dit([max(1e-3, m - bias) for m in marks_s], [g + bias for g in gaps_s])
    bias = _bias(marks_s, gaps_s, dit)
    return dit, bias


# ----------------------------------------------------------------------------------------------
# 6. Decode

def _word_gap_units(marks, dit, bias):
    """Gap length, in dots, from which a gap separates words. Normally 5 (between 3 and 7).
    When even the shorter gaps between characters are well over 3 (Farnsworth spacing: fast
    characters, slow text), it is placed relative to those instead."""
    g = np.array([(marks[i + 1][0] - marks[i][1] + bias) / dit for i in range(len(marks) - 1)])
    g = g[g >= 2.0]
    if len(g) < 6:
        return 5.0
    char_gap = float(np.percentile(g, 25))
    return 5.0 if char_gap < 4.2 else 1.55 * char_gap


def decode_elements(marks, dit, bias):
    """marks: list of (start_s, end_s). Returns (chars [(t0,t1,str)], fit_err, valid_share)."""
    word_units = _word_gap_units(marks, dit, bias)
    dl = dit
    chars = []
    code = ''
    c0 = None
    errs = []
    n = len(marks)
    for i, (a, b) in enumerate(marks):
        d = (b - a) - bias
        u = d / dl
        sym = '-' if u > 2.0 else '.'
        ideal = 3 if sym == '-' else 1
        errs.append(abs(math.log(max(d, 1e-3) / (ideal * dl))))
        dl = min(max(0.9 * dl + 0.1 * d / ideal, 0.7 * dit), 1.4 * dit)
        if c0 is None:
            c0 = a
        code += sym
        end_char = end_word = False
        if i < n - 1:
            g = (marks[i + 1][0] - b) + bias
            ug = g / dl
            if ug >= 2.0:
                end_char = True
                end_word = ug >= word_units
                if ug < 5.0:
                    errs.append(abs(math.log(max(g, 1e-3) / (3 * dl))))
            else:
                errs.append(abs(math.log(max(g, 1e-3) / dl)))
        else:
            end_char = True
        if end_char:
            chars.append((c0, b, DECODE.get(code, '*')))
            if end_word:
                chars.append((b, marks[i + 1][0], ' '))
            code = ''
            c0 = None
    real = [c for c in chars if c[2] != ' ']
    valid = sum(1 for c in real if c[2] != '*') / max(1, len(real))
    fit = float(np.mean(errs)) if errs else 1.0
    return chars, fit, valid


def _plausible(chars):
    """1 for ordinary text; less when nearly every character is E, I or T, which is what
    noise crossing the threshold decodes to."""
    real = [c[2] for c in chars if c[2] != ' ']
    if not real:
        return 0.0
    p = sum(1 for c in real if c in 'EIT') / len(real)
    return 1.0 - 0.9 * min(1.0, max(0.0, (p - 0.4) / 0.4))


def _conf(snr_db, fit, valid, plaus=1.0, n_marks=99):
    """Two or three characters are weak evidence however well they fit, so a decode of fewer
    than 15 marks (about 5 characters) is scaled down."""
    s = 1.0 / (1.0 + math.exp(-(snr_db - 8.0) / 2.0))
    t = math.exp(-2.5 * fit)
    return (s * t * valid * plaus) ** 0.25 * min(1.0, n_marks / 15) ** 0.5


# ----------------------------------------------------------------------------------------------
# Whole pipeline on one array

def _marks(E, w, min_len):
    """Threshold a power envelope smoothed over w samples; returns (marks, D, floor)."""
    D, fl, pk, hi = _levels(E, w)
    # active where the mark level clears the noise's 99.9 % level
    act = float(np.median(hi - fl)) + 0.5
    m = _debounce(_runs(_binarize(D, fl, pk, hi, act)), min_len, min_len)
    return m, D, fl


def _durations(marks, r=ENV_RATE):
    ms = [(e - s) / r for s, e in marks]
    gs = [(marks[i + 1][0] - marks[i][1]) / r for i in range(len(marks) - 1)]
    return ms, gs


def _segments_from_env(E, fenv):
    """Decode a power envelope. Returns internal segment dicts (times in s).

    Pass 1 (40 ms smoothing) finds where keying happens and a first speed; for fast keying it is
    redone with 15 ms. Pass 2 tries several smoothing widths around half a dot and keeps the
    one whose decode fits best."""
    r = ENV_RATE
    marks, _, _ = _marks(E, 8, 3)
    groups = []
    for m in marks:
        if groups and (m[0] - groups[-1][-1][1]) / r < SEG_GAP_S:
            groups[-1].append(m)
        else:
            groups.append([m])
    out = []
    for g in groups:
        if len(g) < MIN_MARKS:
            continue
        pad = int(2.0 * r)
        a0 = max(0, g[0][0] - pad)
        a1 = min(len(E), g[-1][1] + pad)
        Eg = E[a0:a1]
        lo_s, hi_s = g[0][0] - a0 - int(0.5 * r), g[-1][1] - a0 + int(0.5 * r)
        dit, _ = _timing(*_durations(g))
        if dit < 0.045:  # faster than about 27 wpm: look again with less smoothing
            m1, _, _ = _marks(Eg, 3, 2)
            m1 = [m for m in m1 if m[1] > lo_s and m[0] < hi_s]
            if len(m1) >= MIN_MARKS:
                dit, _ = _timing(*_durations(m1))
        # Pass 2: try smoothing over half a dot at that speed and a few fixed widths, keep the
        # one whose decode fits whole units best. (Re-estimating in a loop instead can run away
        # on weak signals: chopped marks -> shorter dot -> less smoothing -> more chopping.)
        widths = sorted({max(1, int(round(SMOOTH_DITS * dit * r))), 4, 8, 12, 16})
        best = None
        for w in widths:
            mn = max(1, int(round(0.3 * dit * r)), w // 3)
            mw, Dw, fw = _marks(Eg, w, mn)
            mw = [m for m in mw if m[1] > lo_s and m[0] < hi_s]
            if len(mw) < MIN_MARKS:
                continue
            d, bi = _timing(*_durations(mw))
            if w > 1.2 * d * r:  # smoothing longer than a dot blurs the timing
                continue
            ch, fit, valid = decode_elements([(a / r, b / r) for a, b in mw], d, bi)
            sc = math.exp(-2.5 * fit) * valid * _plausible(ch)
            if best is None or sc > best[0]:
                best = (sc, mw, Dw, fw)
        if best is None:
            continue
        _, m2, D2, f2 = best
        # split again on long silences
        subs = [[m2[0]]]
        for m in m2[1:]:
            if (m[0] - subs[-1][-1][1]) / r >= SEG_GAP_S:
                subs.append([m])
            else:
                subs[-1].append(m)
        for sub in subs:
            if len(sub) < MIN_MARKS:
                continue
            # A lone mark touching the first or last sample is a cut-off mark or the click of a
            # carrier switching on: its length is unknown, so it is not a letter.
            word = 5 * dit * r
            if sub[0][0] + a0 <= 1 and sub[1][0] - sub[0][1] > word:
                sub = sub[1:]
            if sub[-1][1] + a0 >= len(E) - 1 and sub[-1][0] - sub[-2][1] > word:
                sub = sub[:-1]
            if len(sub) < MIN_MARKS:
                continue
            dit2, bias2 = _timing(*_durations(sub))
            marks_t = [((s + a0) / r, (e + a0) / r) for s, e in sub]
            if dit2 < 0.024:  # over 50 wpm: noise, not a satellite beacon
                continue
            chars, fit, valid = decode_elements(marks_t, dit2, bias2)
            on = np.zeros(a1 - a0, bool)
            for s, e in sub:
                on[s:e] = True
            snr = float(np.median((D2 - f2)[on])) if on.any() else 0.0
            i0, i1 = sub[0][0] + a0, sub[-1][1] + a0
            tone = float(np.median(fenv[i0:i1])) if i1 > i0 else float('nan')
            out.append({
                'start': marks_t[0][0], 'end': marks_t[-1][1],
                'text': ''.join(c[2] for c in chars).strip(),
                'wpm': 1.2 / dit2, 'conf': _conf(snr, fit, valid, _plausible(chars), len(sub)),
                'tone_hz': tone,
                'snr_db': snr, 'chars': chars, 'dit': dit2,
            })
    return out


def _decode_internal(x8):
    tr = track_tone(x8)
    if tr is None:
        return []
    E, fenv = envelope(x8, tr)
    return _segments_from_env(E, fenv)


def _public(seg, offset=0.0, keep_chars=False):
    d = {
        'start': round(float(seg['start']) + offset, 2),
        'end': round(float(seg['end']) + offset, 2),
        'text': seg['text'],
        'wpm': round(seg['wpm'], 1),
        'conf': round(seg['conf'], 2),
        'tone_hz': round(seg['tone_hz'], 1),
        'snr_db': round(seg['snr_db'], 1),
    }
    if keep_chars:
        d['chars'] = [[round(float(a) + offset, 3), round(float(b) + offset, 3), c] for a, b, c in seg['chars']]
    return d


def decode_array(x, fs, min_conf=None, keep_chars=False):
    """Decode Morse in a mono sample array. Returns {"segments":[...]}."""
    if min_conf is None:
        min_conf = MIN_CONF
    x8 = to_internal_rate(x, fs)
    segs = [s for s in _decode_internal(x8) if s['text'] and s['conf'] >= min_conf]
    return {'segments': [_public(s, 0.0, keep_chars) for s in segs]}


def decode(path, start=None, end=None, min_conf=None, keep_chars=False):
    """Decode Morse in an audio file. Times in the result are from the start of the file."""
    x, fs = load_audio(path)
    off = 0.0
    if start is not None or end is not None:
        a = int((start or 0.0) * fs)
        b = int(end * fs) if end is not None else len(x)
        x = x[a:b]
        off = a / fs
    r = decode_array(x, fs, min_conf=min_conf, keep_chars=keep_chars)
    for s in r['segments']:
        s['start'] = round(s['start'] + off, 2)
        s['end'] = round(s['end'] + off, 2)
        if 'chars' in s:
            s['chars'] = [[round(a + off, 3), round(b + off, 3), c] for a, b, c in s['chars']]
    return r


# ----------------------------------------------------------------------------------------------
# Streaming

class _Decimator:
    """Chunk-by-chunk conversion to 8 kHz that carries filter state across chunks, so chunk
    edges leave no clicks. Integer ratios (48 k, 16 k, ...) are low-passed and decimated; other
    rates (44.1 k, 22.05 k ...) are low-passed and linearly interpolated, which is fine because
    the signal is then far below the input Nyquist frequency."""

    def __init__(self, fs):
        self.fs = fs
        self.q = fs // FS if fs % FS == 0 else 0
        if fs != FS:
            self.sos = signal.butter(10, min(3700, 0.45 * fs), fs=fs, output='sos')
            self.zi = np.zeros((self.sos.shape[0], 2))
        self.phase = 0      # integer case: index of the next kept sample in the next chunk
        self.next_t = 0.0   # general case: input-sample time of the next output sample
        self.prev = 0.0

    def __call__(self, x):
        if self.fs == FS or len(x) == 0:
            return x
        y, self.zi = signal.sosfilt(self.sos, x, zi=self.zi)
        if self.q > 1:
            out = y[self.phase::self.q]
            self.phase = (self.phase - len(x)) % self.q
            return out
        step = self.fs / FS
        n = int(np.floor((len(y) - 1 - self.next_t) / step)) + 1 if self.next_t <= len(y) - 1 else 0
        t = self.next_t + step * np.arange(max(0, n))
        out = np.interp(t, np.arange(-1, len(y)), np.concatenate([[self.prev], y]))
        self.next_t = (self.next_t + step * max(0, n)) - len(y)
        self.prev = y[-1]
        return out


class MorseStream:
    """Feed audio in chunks; finished segments come back as soon as the sender pauses.

        st = MorseStream(48000)
        for chunk in source:
            for seg in st.feed(chunk):
                print(seg)            # same shape as the file decoder's segments
        for seg in st.flush():
            print(seg)

    `partial()` gives the text of the segment still in progress (for a live view).
    Internally the buffered audio since the last finished segment is decoded again each
    `step_s` seconds (each 5 % of the buffer length when that is more, to bound the work); a segment is final once `hold_s` of silence follows it. A transmission
    longer than `max_buffer_s` with no pause is cut at a word gap and continued.
    """

    def __init__(self, fs, step_s=1.0, hold_s=SEG_GAP_S + 0.5, max_buffer_s=60.0, min_conf=None):
        self.in_fs = int(fs)
        self._dec = _Decimator(self.in_fs)
        fs = FS  # everything below works on the 8 kHz stream
        self.fs = FS
        self.step = int(step_s * fs)
        self.hold = hold_s
        self.max_buf = max_buffer_s
        self.min_conf = MIN_CONF if min_conf is None else min_conf
        self.buf = np.zeros(0, dtype=np.float32)
        self.t0 = 0.0          # stream time of buf[0], seconds
        self.pending = 0
        self._partial = None

    def _analyse(self, final):
        out = []
        if len(self.buf) < self.fs:  # under a second: nothing to do
            if final:
                self.buf = self.buf[:0]
            return out
        segs = _decode_internal(self.buf.astype(np.float64))
        dur = len(self.buf) / self.fs
        cut = None
        self._partial = None
        for s in segs:
            if final or s['end'] < dur - self.hold:
                if s['text'] and s['conf'] >= self.min_conf:
                    out.append(_public(s, self.t0))
                cut = s['end'] + 0.5
            else:
                if dur > self.max_buf:
                    # cut a long transmission at the last word gap before the hold zone
                    words = [c for c in s['chars'] if c[2] == ' ' and c[1] < dur - self.hold]
                    if words:
                        wa, wb, _ = words[-1]
                        head = [c for c in s['chars'] if c[1] <= wa]
                        if head:
                            part = dict(s)
                            part['chars'] = head
                            part['text'] = ''.join(c[2] for c in head).strip()
                            part['end'] = head[-1][1]
                            if part['text'] and part['conf'] >= self.min_conf:
                                out.append(_public(part, self.t0))
                            cut = (wa + wb) / 2
                if s['text']:
                    self._partial = _public(s, self.t0)
                break
        if final:
            self.t0 += dur
            self.buf = self.buf[:0]
            self._partial = None
        elif cut is not None:
            n = min(len(self.buf), int(cut * self.fs))
            self.buf = self.buf[n:]
            self.t0 += n / self.fs
        elif dur > min(40.0, self.max_buf) and not segs:
            # nothing keyed lately: keep the last few seconds only
            n = len(self.buf) - int(20 * self.fs)
            self.buf = self.buf[n:]
            self.t0 += n / self.fs
        return out

    def feed(self, chunk):
        chunk = np.nan_to_num(np.asarray(chunk, dtype=np.float64).ravel(), nan=0.0, posinf=0.0, neginf=0.0)
        chunk = self._dec(chunk).astype(np.float32)
        self.buf = np.concatenate([self.buf, chunk])
        self.pending += len(chunk)
        if self.pending < max(self.step, 0.05 * len(self.buf)):
            return []
        self.pending = 0
        return self._analyse(final=False)

    def partial(self):
        return self._partial

    def flush(self):
        return self._analyse(final=True)


# ----------------------------------------------------------------------------------------------
# CLI

def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m comms.morse', description='Decode Morse (CW) audio.')
    ap.add_argument('file', nargs='?', help='audio file (ogg, wav, flac); omit with --stdin')
    ap.add_argument('--start', type=float)
    ap.add_argument('--end', type=float)
    ap.add_argument('--min-conf', type=float, default=MIN_CONF)
    ap.add_argument('--chars', action='store_true', help='include per-character times')
    ap.add_argument('--stream', action='store_true', help='decode the file through the streaming decoder')
    ap.add_argument('--chunk', type=float, default=0.5, help='chunk length for --stream, seconds')
    ap.add_argument('--stdin', action='store_true',
                    help='read raw signed 16-bit mono PCM from stdin, print one JSON line per segment')
    ap.add_argument('--rate', type=int, default=48000, help='sample rate for --stdin')
    a = ap.parse_args(argv)

    if a.stdin:
        st = MorseStream(a.rate, min_conf=a.min_conf)
        n = int(a.rate * a.chunk) * 2
        while True:
            raw = sys.stdin.buffer.read(n)
            if not raw:
                break
            x = np.frombuffer(raw[:len(raw) // 2 * 2], dtype='<i2').astype(np.float32) / 32768
            for s in st.feed(x):
                print(json.dumps(s), flush=True)
        for s in st.flush():
            print(json.dumps(s), flush=True)
        return 0
    if not a.file:
        ap.error('give a file or --stdin')
    try:
        load_audio(a.file)
    except (OSError, RuntimeError) as e:          # soundfile raises a RuntimeError for unreadable files
        sys.exit(f'comms.morse: cannot read {a.file}: {e}')
    if a.stream:
        x, fs = load_audio(a.file)
        st = MorseStream(fs, min_conf=a.min_conf)
        n = int(fs * a.chunk)
        segs = []
        for i in range(0, len(x), n):
            segs += st.feed(x[i:i + n])
        segs += st.flush()
        print(json.dumps({'segments': segs}))
        return 0
    print(json.dumps(decode(a.file, a.start, a.end, a.min_conf, a.chars)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
