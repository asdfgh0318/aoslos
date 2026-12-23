"""Streaming decoder: the same audio fed in chunks must give the known text.

Run:  .venvs/morse/bin/python -m pytest tests/morse/test_stream.py -q -s
"""

import io
import json
import os
import subprocess
import sys
import time

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

from synth import morse_audio  # noqa: E402
from comms.morse import MorseStream  # noqa: E402

TEXT = 'CQ CQ DE SP5XYZ TEST 73 K'


def stream(x, fs, chunk, **kw):
    """Feed x in chunks. Returns [(stream time at emission, segment)]."""
    st = MorseStream(fs, **kw)
    out = []
    for i in range(0, len(x), chunk):
        out += [(min(len(x), i + chunk) / fs, s) for s in st.feed(x[i:i + chunk])]
    return out + [(len(x) / fs, s) for s in st.flush()]


@pytest.mark.parametrize('fs', [48000, 44100, 22050, 16000, 8000])
def test_sample_rates(fs):
    x, _ = morse_audio(TEXT, 20, fs=fs, snr_db=5, seed=1, drift_hz_s=5)
    assert ' '.join(s['text'] for _, s in stream(x, fs, fs // 2)) == TEXT


@pytest.mark.parametrize('chunk', [160, 4801, 48000, 480000])
def test_chunk_sizes(chunk):
    x, _ = morse_audio(TEXT, 15, snr_db=5, seed=2, doppler_hz=300)
    assert ' '.join(s['text'] for _, s in stream(x, 48000, chunk)) == TEXT


def test_segments_come_out_during_the_stream_with_right_times():
    a, ma = morse_audio('VVV DE FIRST', 15, snr_db=5, seed=3, tail_s=6)
    b, mb = morse_audio('VVV DE SECOND', 20, snr_db=5, seed=4, tail_s=6)
    r = stream(np.concatenate([a, b]), 48000, 24000)
    assert [s['text'] for _, s in r] == ['VVV DE FIRST', 'VVV DE SECOND']
    off = len(a) / 48000
    ends = [ma[-1][1], off + mb[-1][1]]
    for (t, s), start, end in zip(r, [ma[0][0], off + mb[0][0]], ends):
        assert abs(s['start'] - start) < 0.1 and abs(s['end'] - end) < 0.1, s
        print(f'{s["text"]}: ended {end:.1f} s, emitted at {t:.1f} s, delay {t - end:.1f} s')
        assert t - end < 6.0


def test_partial_text_while_sending():
    x, m = morse_audio(TEXT, 15, snr_db=5, seed=5)
    st = MorseStream(48000)
    upto = int(m[len(m) // 2][1] * 48000)
    for i in range(0, upto, 4800):
        assert st.feed(x[i:i + 4800]) == []
    p = st.partial()
    assert p and p['text'][:5] == TEXT[:5], p


def test_long_transmission_without_pause_loses_nothing():
    text = ' '.join(f'QRA{i:02d} SP5XYZ' for i in range(20))   # about 3 minutes at 20 wpm
    x, _ = morse_audio(text, 20, snr_db=5, seed=6, drift_hz_s=1)
    r = stream(x, 48000, 48000)
    assert len(r) > 1
    assert ' '.join(s['text'] for _, s in r) == text


def test_noise_is_silent_and_cpu_is_bounded():
    x = np.random.default_rng(9).standard_normal(48000 * 180).astype(np.float32) * 0.1
    c = time.process_time()
    r = stream(x, 48000, 24000)
    c = time.process_time() - c
    print(f'noise: {c / 180:.3f} CPU s per second of audio')
    assert r == []
    y, _ = morse_audio(' '.join(['PARIS'] * 50), 20, snr_db=5, seed=10)
    c = time.process_time()
    stream(y, 48000, 24000)
    c = (time.process_time() - c) / (len(y) / 48000)
    print(f'continuous keying: {c:.3f} CPU s per second of audio')
    assert c < 0.8


def test_stdin_cli():
    x, _ = morse_audio(TEXT, 20, fs=16000, snr_db=10, seed=7)
    raw = (x * 32000).astype('<i2').tobytes()
    p = subprocess.run([sys.executable, '-m', 'comms.morse', '--stdin', '--rate', '16000'],
                       input=raw, stdout=subprocess.PIPE, cwd=ROOT, check=True)
    lines = [json.loads(ln) for ln in io.BytesIO(p.stdout)]
    assert ' '.join(s['text'] for s in lines) == TEXT
