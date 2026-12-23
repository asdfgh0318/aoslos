"""Synthetic Morse: known text at 10/15/20/25 wpm with noise and frequency drift.

Run:  .venvs/morse/bin/python -m pytest tests/morse/test_synthetic.py -q -s
or    .venvs/morse/bin/python tests/morse/test_synthetic.py      (prints the full table)
"""

import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..')))

from synth import char_error_rate, morse_audio  # noqa: E402
from comms.morse import CODE, DECODE, decode_array, keying  # noqa: E402

TEXTS = [
    'CQ CQ DE SP5XYZ SP5XYZ PSE K',
    'JR5YGJ KOSEN-1 S1 3D 23 94 3D',
    'VVV DE PE0SAT TEST 1234567890 73',
    'UT1WWW.SPACE.T.U-TOKYO.AC.JP',
]
SPEEDS = [10, 15, 20, 25]
# SNR in a 2500 Hz bandwidth; 0 dB here is about +13 dB in the decoder's 120 Hz bandwidth
SNRS = [10, 0, -3, -6]
DRIFTS = {
    'none': dict(),
    'linear 5 Hz/s': dict(drift_hz_s=5.0),
    'doppler 600 Hz': dict(doppler_hz=600.0),            # residual Doppler, S-shaped
    # Uncorrected pass. The steepest Doppler rate at 435 MHz is v^2 f / (h c), about 170 Hz/s for a
    # 500 km orbit overhead; 200 Hz/s covers 420 km and up.
    'uncorrected, 200 Hz/s': dict(doppler_hz=3000.0, f0=1800.0, max_rate_hz_s=200.0),
    # Steeper than any real pass (up to 570 Hz/s at 25 wpm): reported, not required to be exact.
    'stress, up to 570 Hz/s': dict(doppler_hz=3000.0, f0=1800.0),
}
STRESS = 'stress, up to 570 Hz/s'


def run_case(text, wpm, snr, drift, seed):
    kw = dict(DRIFTS[drift])
    kw.setdefault('f0', 650.0 + 40 * (seed % 5))
    x, _ = morse_audio(text, wpm, snr_db=snr, seed=seed, **kw)
    r = decode_array(x, 48000, min_conf=0.0)
    hyp = ' '.join(s['text'] for s in r['segments'])
    cer = char_error_rate(text, hyp)
    wpm_est = r['segments'][0]['wpm'] if r['segments'] else 0.0
    conf = max((s['conf'] for s in r['segments']), default=0.0)
    return cer, wpm_est, conf, hyp, len(r['segments'])


def sweep(verbose=False):
    rows = []
    seed = 0
    for drift in DRIFTS:
        for snr in SNRS:
            for wpm in SPEEDS:
                for text in TEXTS:
                    seed += 1
                    cer, w, conf, hyp, n = run_case(text, wpm, snr, drift, seed)
                    rows.append((drift, snr, wpm, text, cer, w, conf, hyp, n))
                    if verbose and cer > 0:
                        print(f'  miss  {drift:<28} snr {snr:+3d} {wpm:2d} wpm  cer {cer:.3f}  '
                              f'{text!r} -> {hyp!r}')
    return rows


def summarise(rows):
    print(f'\n{"drift":<30}{"SNR dB":>7}' + ''.join(f'{w:>9} wpm' for w in SPEEDS))
    for drift in DRIFTS:
        for snr in SNRS:
            line = f'{drift:<30}{snr:>+7d}'
            for w in SPEEDS:
                sel = [r for r in rows if r[0] == drift and r[1] == snr and r[2] == w]
                cer = np.mean([r[4] for r in sel])
                ok = sum(1 for r in sel if r[4] == 0)
                line += f'   {ok}/{len(sel)} {cer:5.3f}'
            print(line)
    print('cells: exact decodes / cases, mean character error rate')


def test_table_round_trip():
    # every code decodes to its own character, and keying() uses standard spacing
    for ch, code in CODE.items():
        assert DECODE[code] == ch
    k = keying('E E')
    assert k == [(True, 1), (False, 7), (True, 1)]
    assert keying('SOS') != keying('<SOS>')


def test_sweep():
    rows = sweep()
    summarise(rows)
    good = [r for r in rows if r[1] >= 0 and r[0] != STRESS]
    exact = sum(1 for r in good if r[4] == 0)
    # at 0 dB and better (2500 Hz bandwidth) every case must decode exactly
    assert exact == len(good), [r for r in good if r[4] > 0][:5]
    stress = np.mean([r[4] for r in rows if r[1] >= 0 and r[0] == STRESS])
    assert stress < 0.05, stress
    # speed within 5 % wherever the text came out right
    for r in rows:
        if r[4] == 0:
            assert abs(r[5] / r[2] - 1) < 0.05, r
    # at -3 dB the mean character error rate stays under 2 %
    m3 = np.mean([r[4] for r in rows if r[1] == -3 and r[0] != STRESS])
    assert m3 < 0.02, m3


def test_noise_only_is_silent():
    rng = np.random.default_rng(7)
    total = 0
    for i in range(5):
        x = rng.standard_normal(48000 * 60).astype(np.float32) * 0.1
        r = decode_array(x, 48000)
        total += len(r['segments'])
        for s in r['segments']:
            print('noise decode:', s)
    assert total == 0


def test_strong_carrier_is_ignored():
    """A steady carrier far stronger than the keyed tone (like the sweeping carrier in
    observation 15701500) must not pull the tracker away from the Morse."""
    text = 'DE JR5YGJ KOSEN-1 K'
    x, _ = morse_audio(text, 18, f0=800.0, snr_db=5, seed=3)
    t = np.arange(len(x)) / 48000
    carrier = 4 * np.max(np.abs(x)) * np.sin(2 * np.pi * (1500 * t + 0.5 * 15 * t ** 2))  # sweeps up
    r = decode_array(x + carrier.astype(np.float32), 48000)
    assert r['segments'], r
    assert r['segments'][0]['text'] == text
    assert abs(r['segments'][0]['tone_hz'] - 800) < 30


def test_sos_and_prosigns():
    text = '<SOS> <SOS> DE SP5XYZ <SK>'
    x, _ = morse_audio(text, 15, snr_db=5, seed=11)
    r = decode_array(x, 48000)
    assert r['segments'][0]['text'] == text


def test_farnsworth_and_hand_keying():
    text = 'CQ DE SP5XYZ TEST'
    x, _ = morse_audio(text, 20, farnsworth_wpm=10, snr_db=5, seed=5)
    r = decode_array(x, 48000)
    assert r['segments'][0]['text'] == text, r
    x, _ = morse_audio(text, 15, jitter=0.12, snr_db=5, seed=6)
    r = decode_array(x, 48000)
    assert char_error_rate(text, r['segments'][0]['text']) <= 0.06, r


def test_speed_change_between_transmissions():
    a, _ = morse_audio('VVV DE SLOW', 10, snr_db=5, seed=1, tail_s=4)
    b, _ = morse_audio('VVV DE FAST', 25, snr_db=5, seed=2, lead_s=1)
    r = decode_array(np.concatenate([a, b]), 48000)
    texts = [s['text'] for s in r['segments']]
    speeds = [s['wpm'] for s in r['segments']]
    assert texts == ['VVV DE SLOW', 'VVV DE FAST'], r
    assert abs(speeds[0] - 10) < 0.5 and abs(speeds[1] - 25) < 1.25


if __name__ == '__main__':
    rows = sweep(verbose=True)
    summarise(rows)
