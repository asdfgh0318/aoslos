"""Real beacon recordings (data/fixtures/audio/, git-ignored; skipped when absent).

Only text confirmed by something outside this decoder is asserted (see docs/morse.md):
the callsign or web address in the catalogue, or SatNOGS's own decode of the same pass.
Run:  .venvs/morse/bin/python -m pytest tests/morse/test_real.py -q -s
"""

import os
import re
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT)
from comms.morse import MorseStream, decode, load_audio  # noqa: E402

AUDIO = os.path.join(ROOT, 'data', 'fixtures', 'audio')


def path(name):
    p = os.path.join(AUDIO, name + '.ogg')
    if not os.path.exists(p):
        pytest.skip('recording not on this machine: ' + p)
    return p


def texts(name):
    segs = decode(path(name))['segments']
    print()
    for s in segs:
        print(name, s['start'], s['wpm'], s['conf'], s['text'])
    return [s['text'] for s in segs]


CONFIRMED = [
    # name, text, how many times it must appear
    ('CW_15714351', 'JR5YGJ KOSEN-1', 3),                       # callsign in the catalogue
    ('CW_15708580', 'JQ1YGU SEEDS', 2),                         # satellite name
    ('CW_15708580', '007 000 000 7C3 750 88F 82C', 1),          # SatNOGS decoded the same groups
    ('CW_15708580', '0002 0004 0004 42E5 6E 40 70', 1),         # SatNOGS decoded the same groups
    ('CW_15708579', 'UT1WWW.SPACE.T.U-TOKYO.AC.JP', 1),         # web address in the catalogue
    ('CW_15714952', 'UT1WWW.SPACE.T.U-TOKYO.AC.JP', 1),         # web address in the catalogue
    ('CW_15708571', 'CUTE 87', 3),                              # satellite name
]


@pytest.mark.parametrize('name,text,times', CONFIRMED)
def test_confirmed_text(name, text, times):
    assert sum(text in t for t in texts(name)) >= times


def test_two_receivers_agree_on_the_same_pass():
    """Stations 2173 and 1466 recorded the same XI-IV pass; 1466 started 60 s later."""
    a = {s['text']: s['start'] for s in decode(path('CW_15714952'))['segments']}
    b = {s['text']: s['start'] for s in decode(path('CW_15714968'))['segments']}
    for t in ('UT201FDFF', 'UT3E0AA003B', 'UT43B4300'):
        assert abs(a[t] - 60 - b[t]) < 1.0


def test_stream_reads_a_real_beacon():
    x, fs = load_audio(path('CW_15714351'))
    st = MorseStream(fs)
    out = []
    for i in range(0, len(x), fs // 2):
        out += st.feed(x[i:i + fs // 2])
    out += st.flush()
    print([s['text'] for s in out])
    # letters only: a stray word gap in the weakest of the three (8 dB) is tolerated
    assert sum(s['text'].replace(' ', '') == 'JR5YGJKOSEN-1' for s in out) >= 3


def test_voice_and_packet_recordings_give_little():
    """FM voice and AFSK recordings are not Morse. Print what slips through."""
    files = sorted(f[:-4] for f in os.listdir(AUDIO) if f.startswith(('FM_', 'AFSK_'))) \
        if os.path.isdir(AUDIO) else []
    if not files:
        pytest.skip('no recordings on this machine')
    n = strong = 0
    for f in files:
        for s in decode(path(f))['segments']:
            n += 1
            strong += s['conf'] >= 0.7
            print(f, s['start'], s['end'], s['wpm'], s['conf'], s['snr_db'], s['tone_hz'], repr(s['text'][:70]))
            assert not re.search('SOS', s['text']), s
    print(f'{len(files)} non-Morse recordings: {n} segments, {strong} with conf >= 0.7')
