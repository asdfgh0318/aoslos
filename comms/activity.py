"""Activity detector for receiver audio: when is something transmitted, and what is it.

Contract (docs/comms-format.md):
    python -m comms.activity FILE.ogg
    -> {"segments":[{"start":s,"end":s,"kind":"voice"|"morse"|"data"|"carrier","snr_db":x}]}

No machine learning. Short-time spectra, band energies and envelopes, with the
thresholds collected in PARAMS below and explained in docs/activity.md.

Two kinds of receiver audio are handled, because they behave in opposite ways:

* "fm": audio after an FM demodulator with no squelch (SatNOGS FM, AFSK, FSK
  observations, most web receivers on 2 m / 70 cm FM). With no signal the output
  is loud broadband noise. A signal *lowers* that noise ("quieting"), most
  clearly above the speech band. Activity = quieting of the 4-10 kHz noise.
* "ssb": audio after an SSB/CW demodulator (SatNOGS CW observations, linear
  transponders, QO-100). Band-limited to about 3-5 kHz; with no signal a low
  noise floor. Activity = a narrow tone above the local noise, or a rise of the
  300-3000 Hz energy above the running noise floor.

The regime is detected from the audio itself (is there noise above ~4.5 kHz?)
unless a hint is given (--mode fm|ssb).

Streaming: ActivityDetector.feed(chunk) takes any chunk length (1-2 s is the
intended use), keeps only bounded state (one FFT frame of overlap, about 60 s
of per-block numbers, about 3 s of per-frame numbers), and returns segments as
soon as they are closed. `current()` reports an open segment so that a live
transcriber can be started while the transmission is still going on.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import deque
from dataclasses import dataclass, field

import numpy as np

# ---------------------------------------------------------------------------
# Thresholds. The reasoning behind the main ones is in docs/activity.md.
# ---------------------------------------------------------------------------
PARAMS = {
    # analysis
    "frame_s": 0.021,          # FFT frame length (rounded to a power of two: 1024 samples at 48 kHz)
    "block_s": 0.25,           # decision unit
    "history_s": 60.0,         # how far back the noise references look
    "env_s": 3.0,              # window for the keying features of a tone
    "voice_band": (300.0, 3000.0),
    "lo_band": (300.0, 1000.0),        # strongest speech energy (pitch harmonics, first formant)
    "mid_band": (1000.0, 3000.0),
    "tone_band_fm": (250.0, 3500.0),   # above CTCSS tones and mains hum
    "tone_band_ssb": (150.0, 3500.0),
    "hi_band": (4000.0, 10000.0),      # FM demodulator noise band (capped at 0.45*sr)
    "regime_hi_minus_voice_db": -15.0, # hi-band density this far below the voice band => "ssb"
    # activity, FM regime
    "fm_quiet_on_db": 1.2,     # quieting of the 4-10 kHz noise needed to call a block active
    "fm_weak_db": 0.75,        # or: mean quieting over the last 4 blocks above this ...
    "fm_weak_block_db": 0.5,   # ... with the present block above this (long weak signals)
    "fm_learn_s": 15.0,        # until this much reference exists: no weak detections, every block enters it
    "fm_max_tx_s": 1800.0,     # strongly quieted blocks stay out of the reference until a transmission has lasted this
                               # long; after that it is taken for a lasting change of volume
    "fm_quiet_ref_pct": 85,    # percentile of each sub-band level over history_s = "no signal"
    "subbands": (300, 1000, 2000, 3000, 4500, 6000, 8000, 10000),
    # activity, SSB regime
    "ssb_rise_on_db": 3.0,     # one 500 Hz passband sub-band this far above its usual share
    "ssb_bands": (300, 800, 1300, 1800, 2300, 2800, 3300),
    # tones (both regimes)
    "tone_on_db": 7.0,         # block-mean spectrum peak over the median of +-10 bins
    "tone_search_bins": 3,     # per-frame tracking of a drifting tone, +- bins
    "max_tones": 4,            # tones followed at once (a beacon under a drifting carrier)
    # morse = keyed tone, judged over env_s
    "morse_range_db": 8.0,     # p90 - p10 of the tone envelope
    "morse_rate": (0.7, 18.0), # on->off transitions per second
    "morse_on_frac": (0.08, 0.9),
    "morse_jitter_bins": 1.6,      # ssb: std of frame-to-frame change of the tone bin while on
    "morse_jitter_fm_bins": 0.8,   # fm: an audio tone has no Doppler, so it must be steadier
    "morse_tone_share": 0.5,       # the tone carries at least this share of the voice-band excess
    "morse_on_spread_db": 7.0,     # p90 - p10 of the level while on: keying is on/off, speech is not
    # carrier
    "carrier_range_db": 6.0,       # tone envelope p90-p10 below this = steady
    # voice / data
    "voice_range_db": 5.0,     # p90-p10, over the last 1.5 s of signal frames, of both the smoothed
                               # 300-1000 Hz level and its ratio to 1000-3000 Hz (syllables, formants)
    "voice_range_tonal_db": 8.0,  # the same, needed when the spectrum is tonal (voiced speech is; so is AFSK)
    "voice_min_window_s": 0.5, # at least this much signal before judging modulation
    "voice_min_quiet_db": 3.0, # fm: below this quieting the modulation measure is mostly noise
    "fill_on_db": 4.0,         # fm: voice band quieted this much less than 4-10 kHz => audio content
    "tonal_flatness": 0.7,     # fm: spectral flatness of 300-3000 Hz below this => tones (AFSK...)
    "tonal_fill_db": 0.8,      # fm: fill needed together with a tonal spectrum
    # squelched audio (digital silence between transmissions)
    "silence_db": -90.0,       # block RMS below this (dB full scale) = squelch closed
    "squelch_frac": 0.3,       # this share of recent blocks silent => sound itself means activity
    # segments
    "hang_s": 1.0,             # a segment stays open this long after the last active block
    "hang_morse_s": 2.5,       # longer for morse (gaps between characters and words)
    "min_dur_s": {"voice": 0.75, "morse": 1.0, "data": 0.25, "carrier": 0.75},
    "min_dur_strong_s": 0.25,  # for any kind but morse when the FM quieting reaches strong_db
    "strong_db": 3.0,
    "switch_s": 1.0,           # ssb: keying seen this long inside a carrier segment starts a morse segment
    "voice_share": 0.35,       # share of the weighted votes that makes a segment voice
}

# transmitter modes (SatNOGS DB "mode") -> what the receiver's demodulator produces
_SSB_MODES = {"CW", "SSB", "USB", "LSB", "BPSK", "QPSK", "LORA", "LINEAR"}


def regime_for_mode(mode: str | None) -> str:
    """'ssb' for CW/SSB/PSK transmitters, 'fm' for FM/AFSK/FSK/GMSK, 'auto' when unknown."""
    if not mode or not mode.strip():
        return "auto"
    m = mode.upper().split()[0]
    if m in _SSB_MODES or m.startswith("BPSK") or m.startswith("CW"):
        return "ssb"
    if m.startswith(("FM", "NFM", "DUV", "AFSK", "FSK", "GFSK", "GMSK", "MSK", "APT", "SSTV")):
        return "fm"
    return "auto"


KINDS = ("voice", "morse", "data", "carrier")


def _pow2(n: float) -> int:
    return 1 << max(6, int(round(math.log2(max(n, 64)))))


@dataclass
class _Seg:
    start: float
    end: float
    votes: dict = field(default_factory=lambda: {k: 0.0 for k in KINDS})
    snrs: list = field(default_factory=list)
    tones: list = field(default_factory=list)
    key_tones: list = field(default_factory=list)
    strong: float = 0.0
    detector: str = ""
    nblocks: int = 0
    last_morse: float = -1.0    # end of the last block with keying
    morse_run: float = 0.0      # seconds of keying seen in this segment
    switched: bool = False      # the carrier -> morse split was already considered
    nvoice: int = 0             # number of blocks judged voice


@dataclass
class _Tone:
    """One followed tone: per-frame level and bin over env_s."""
    bin: int
    born: float
    seen: float
    env: deque
    bins: deque
    db: float = 0.0
    ex: float = 0.0             # power above the local noise in the current block
    noise: float = 1e-20
    present: bool = True


class ActivityDetector:
    """Streaming activity detector. Feed float audio (mono, -1..1) in chunks."""

    def __init__(self, sr: int, mode: str = "auto", params: dict | None = None):
        self.sr = int(sr)
        self.p = dict(PARAMS)
        if params:
            self.p.update(params)
        self.mode_hint = mode
        self.n = _pow2(self.sr * self.p["frame_s"])
        self.hop = self.n // 2
        self.win = np.hanning(self.n).astype(np.float32)
        self.df = self.sr / self.n
        self.fpb = max(4, int(round(self.p["block_s"] * self.sr / self.hop)))  # frames per block
        self.block_dt = self.fpb * self.hop / self.sr
        hi_lo, hi_hi = self.p["hi_band"]
        hi_hi = min(hi_hi, 0.45 * self.sr)
        self.b_voice = self._band(*self.p["voice_band"])
        self.b_lo = self._band(*self.p["lo_band"])
        self.b_mid = self._band(*self.p["mid_band"])
        self.b_tone_fm = self._band(*self.p["tone_band_fm"])
        self.b_tone_ssb = self._band(*self.p["tone_band_ssb"])
        self.b_hi = self._band(hi_lo, hi_hi) if hi_hi > hi_lo + 500 else None
        if self.b_hi is None and mode == "fm":
            print(f"comms.activity: FM quieting cannot be measured at {self.sr} Hz; use 12 kHz or more", file=sys.stderr)
        edges = [e for e in self.p["subbands"] if e <= 0.45 * self.sr]
        self.subbands = [self._band(a, b) for a, b in zip(edges[:-1], edges[1:])]
        self.sub_hi = np.array([a >= 4000 for a in edges[:-1]])
        self.sub_voice = np.array([b <= 3000 for b in edges[1:]])
        se = [e for e in self.p["ssb_bands"] if e <= 0.45 * self.sr]
        self.ssb_bands = [self._band(a, b) for a, b in zip(se[:-1], se[1:])]

        hist_blocks = int(self.p["history_s"] / self.block_dt)
        self.h_sub = deque(maxlen=hist_blocks)      # FM: sub-band levels per block (dB)
        self.h_regime = deque(maxlen=hist_blocks)
        self.h_silent = deque(maxlen=hist_blocks)
        self.last_q = deque(maxlen=4)
        self.n_strong = 0
        self.env_frames = int(self.p["env_s"] * self.sr / self.hop)
        self.tones: list = []                       # followed tones, at most max_tones
        self.env_level = deque(maxlen=int(1.5 * self.sr / self.hop))
        self.env_ratio = deque(maxlen=int(1.5 * self.sr / self.hop))
        self.h_shape = deque(maxlen=hist_blocks)    # SSB: passband shape of inactive blocks

        self.buf = np.zeros(0, dtype=np.float32)    # less than one frame of samples between calls
        self.frames: list = []                      # spectra of the block being filled (< 1 block)
        self.block_index = 0
        self.seg: _Seg | None = None
        self.last_active_t = -1e9
        self.out: list = []                         # segments closed during the current call only
        self.debug: list | None = None

    # -- helpers ----------------------------------------------------------
    def _band(self, lo: float, hi: float) -> slice:
        a = int(math.ceil(lo / self.df))
        b = int(math.floor(hi / self.df)) + 1
        return slice(max(a, 1), min(b, self.n // 2))

    @staticmethod
    def _smooth(v):
        """Mean of 3 frames (32 ms). Stronger smoothing (median of 7, mean of 5) was tried: it removes
        few of the false "voice" calls on empty carriers near the FM threshold and loses real weak
        speech (numbers in docs/activity.md)."""
        v = np.array(v)
        return np.convolve(v, np.ones(3) / 3.0, mode="valid") if len(v) >= 12 else v

    @staticmethod
    def _db(x):
        return 10.0 * np.log10(np.maximum(x, 1e-20))

    def regime(self) -> str:
        if self.mode_hint in ("fm", "ssb"):
            return self.mode_hint
        if self.b_hi is None or not self.h_regime:
            return "ssb" if self.b_hi is None else "fm"
        return "ssb" if float(np.median(self.h_regime)) < self.p["regime_hi_minus_voice_db"] else "fm"

    # -- streaming API ----------------------------------------------------
    def feed(self, x) -> list:
        """Add audio; return the list of segments closed by this chunk."""
        x = np.asarray(x, dtype=np.float32)
        if x.ndim > 1:
            x = x.mean(axis=1)
        x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
        self.out = []
        self.buf = np.concatenate([self.buf, x])
        nfr = (len(self.buf) - self.n) // self.hop + 1 if len(self.buf) >= self.n else 0
        if nfr > 0:
            idx = np.arange(self.n)[None, :] + self.hop * np.arange(nfr)[:, None]
            spec = np.abs(np.fft.rfft(self.buf[idx] * self.win, axis=1)) ** 2
            self.buf = self.buf[nfr * self.hop:]
            for row in spec:
                self.frames.append(row)
                if len(self.frames) == self.fpb:
                    self._block(np.array(self.frames))
                    self.frames = []
        return self.out

    def flush(self) -> list:
        """End of stream: close the open segment."""
        self.out = []
        self._close(force=True)
        return self.out

    def current(self) -> dict | None:
        """The open segment, if any (for gating a live transcriber)."""
        if not self.seg:
            return None
        return self._seg_dict(self.seg, open_=True)

    # -- per block ----------------------------------------------------------
    def _block(self, F: np.ndarray):
        p = self.p
        t0 = self.block_index * self.block_dt
        t1 = t0 + self.block_dt
        self.block_index += 1

        mean_spec = F.mean(axis=0)
        e_voice_f = self._db(F[:, self.b_voice].sum(axis=1))          # per frame
        e_voice = float(self._db(mean_spec[self.b_voice].sum()))
        if self.b_hi is not None:
            e_hi_f = self._db(F[:, self.b_hi].sum(axis=1))
            e_hi = float(self._db(mean_spec[self.b_hi].sum()))
            self.h_regime.append(float(self._db(mean_spec[self.b_hi].mean()) - self._db(mean_spec[self.b_voice].mean())))
        else:
            e_hi_f, e_hi = None, None
        regime = self.regime()

        tones = self._track(F, mean_spec, self.b_tone_ssb if regime == "ssb" else self.b_tone_fm, t0, t1)
        keyed = [(tn, ft) for tn, ft in tones if ft["keyed"]]
        main, mft = max(keyed or tones, key=lambda a: a[0].ex) if tones else (None, {})
        tone_present = main is not None
        tone_bin = main.bin if main else 0

        # --- activity decision --------------------------------------------
        active = False
        detector = ""
        snr = None
        fill = 0.0
        q = 0.0
        rms_db = float(self._db(2 * mean_spec.sum() / (self.n * float(np.sum(self.win ** 2)))))
        silent = rms_db < p["silence_db"]
        squelched = len(self.h_silent) >= 4 and float(np.mean(self.h_silent)) >= p["squelch_frac"]
        self.h_silent.append(silent)
        strong = 0.0
        fq = np.ones(len(e_voice_f), bool)
        if silent:
            if self.h_regime and self.b_hi is not None:
                self.h_regime.pop()
        elif squelched:
            # the receiver mutes itself between transmissions: there is no noise to compare with
            active, detector, q = True, "squelch", 20.0
            top = float(self._db(mean_spec[self.b_hi].mean())) if self.b_hi is not None else -200.0
            fill = min(max(float(self._db(mean_spec[self.b_voice].mean())) - top, 0.0), 40.0)
            snr = fill
        elif regime == "fm" and e_hi is not None:
            L = self._db(np.array([mean_spec[b].sum() for b in self.subbands]))
            learned = len(self.h_sub) * self.block_dt >= p["fm_learn_s"]
            if not learned or self.n_strong == 0 or self.n_strong * self.block_dt > p["fm_max_tx_s"]:
                self.h_sub.append(L)
            ref = np.percentile(np.array(self.h_sub), p["fm_quiet_ref_pct"], axis=0)
            qb = ref - L
            hi_mask = self.sub_hi
            q = float(np.mean(qb[hi_mask])) if hi_mask.any() else float(np.mean(qb))
            # content: how much less the voice band is quieted than the noise above it. An empty
            # carrier quiets low frequencies at least as much as high ones (FM noise rises with
            # frequency), so it gives <= 0; audio in the voice band gives > 0.
            fill = float(q - np.min(qb[self.sub_voice])) if self.sub_voice.any() else 0.0
            self.last_q.append(q)
            weak = (len(self.last_q) == 4 and float(np.mean(self.last_q)) >= p["fm_weak_db"]
                    and q >= p["fm_weak_block_db"] and learned
                    # the noise tail after a strong signal must not keep its segment open
                    and (self.seg is None or self.seg.strong < p["strong_db"]))
            if q >= p["fm_quiet_on_db"] or weak:
                strong = q
                active, detector, snr = True, "quieting", q
            elif tone_present:
                active, detector = True, "tone"
            # frames that are really quieted (the signal can fade in and out inside a block)
            ref_hi = float(self._db(np.sum(10 ** (ref[self.sub_hi] / 10)))) if self.sub_hi.any() else None
            if ref_hi is not None:
                fq = (ref_hi - e_hi_f) >= p["fm_quiet_on_db"] + 1.0
            else:
                fq = np.ones(len(e_voice_f), bool)
        else:
            # gain-invariant: compare the *shape* of the passband (sub-band levels minus their mean)
            # with its usual shape. Receiver gain changes and clicks move all sub-bands together;
            # a voice or data signal fills part of the band.
            L = self._db(np.array([mean_spec[b].sum() for b in self.ssb_bands]))
            shape = L - L.mean()
            ref = np.median(np.array(self.h_shape), axis=0) if len(self.h_shape) >= 4 else shape
            dev = shape - ref
            ib = int(np.argmax(dev))
            fill = float(dev[ib])
            if tone_present:
                active, detector = True, "tone"
            elif fill >= p["ssb_rise_on_db"] and len(self.h_shape) >= 4:
                active, detector = True, "energy"
                snr = float(10 * math.log10(max(10 ** (fill / 10) - 1, 1e-6)))
            if not active:
                self.h_shape.append(shape)
        self.n_strong = self.n_strong + 1 if strong >= p["strong_db"] else 0
        # Modulation features over the signal frames of the last 1.5 s: the 300-1000 Hz level and its
        # ratio to 1000-3000 Hz (smoothed in _smooth). Fades move both bands together and change
        # only the level; speech changes both. The first block of a segment is
        # skipped because it contains the step from noise to signal.
        if active and self.seg is not None:
            e_lo_f = self._db(F[:, self.b_lo].sum(axis=1))
            e_mid_f = self._db(F[:, self.b_mid].sum(axis=1))
            keep = fq.copy()
            keep[[0, -1]] = False
            self.env_level.extend(e_lo_f[keep].tolist())
            self.env_ratio.extend((e_lo_f - e_mid_f)[keep].tolist())
        elif not active:
            self.env_level.clear()
            self.env_ratio.clear()
        if tone_present:
            snr_tone = float(self._db(max(main.ex, 1e-20)) - self._db(main.noise * 2500.0 / self.df))
            if detector == "tone" or snr is None:
                snr = snr_tone

        # --- classification ---------------------------------------------
        kind = None
        feats = {}
        if active:
            vb = mean_spec[self.b_voice]
            flat = float(np.exp(np.mean(np.log(np.maximum(vb, 1e-30)))) / max(np.mean(vb), 1e-30))
            kind, feats = self._classify("fm" if detector == "squelch" else regime, tone_present, q, fill, flat, mft)

        if self.debug is not None:
            self.debug.append({"t": round(t0, 2), "regime": regime, "e_voice": round(e_voice, 2),
                               "e_hi": None if e_hi is None else round(e_hi, 2), "tone_db": round(main.db, 1) if main else 0.0,
                               "tone_hz": round(tone_bin * self.df), "active": active, "det": detector,
                               "snr": None if snr is None else round(snr, 1), "q": round(q, 2),
                               "fill": round(fill, 2), "kind": kind, **feats})

        # --- segments -------------------------------------------------------
        if not active:
            self._close(now=t1)
            return
        if self.seg is None:
            self.seg = _Seg(start=t0, end=t1, detector=detector)
        s = self.seg
        if regime == "ssb" and detector == "tone":
            # a beacon can come and go while an unrelated carrier stays: split there
            if kind == "morse":
                s.morse_run += self.block_dt
                if s.morse_run >= p["switch_s"] and not s.switched:
                    s.switched = True
                    nm = s.votes["morse"] + 1.0
                    if s.votes["carrier"] > nm and main.born - s.start >= p["switch_s"]:
                        s.end, s.votes["morse"] = main.born, 0.0
                        self._emit(s)
                        s = self.seg = _Seg(start=main.born, end=t1, detector=detector, switched=True)
                        s.votes["morse"], s.nblocks = nm - 1.0, int(nm - 1)
            elif kind == "carrier" and s.votes["morse"] >= 3 and t1 - s.last_morse >= p["hang_morse_s"] \
                    and t1 - main.born >= p["hang_morse_s"]:
                s.end = s.last_morse
                self._emit(s)
                s = self.seg = _Seg(start=s.last_morse, end=t1, detector=detector)
        s.end = t1
        s.nblocks += 1
        # in FM a block says more about its content the better the noise is quieted
        w = min(max(strong / 3.0, 0.3), 3.0) if strong else 1.0
        s.votes[kind] += w
        s.strong = max(s.strong, strong)
        s.nvoice += kind == "voice"
        if kind == "morse":
            s.last_morse = t1
        if snr is not None:
            s.snrs.append(snr)
        if tone_present:
            (s.key_tones if kind == "morse" else s.tones).append(tone_bin * self.df)
        self.last_active_t = t1

    def _classify(self, regime, tone_present, q, fill, flat, mft):
        p = self.p
        feats = {k: v for k, v in mft.items() if k != "keyed"}
        keyed, steady = mft.get("keyed", False), mft.get("rng", 99) < p["carrier_range_db"]
        lev = self._smooth(self.env_level)
        rat = self._smooth(self.env_ratio)
        mod = 0.0
        if len(lev) * self.hop / self.sr >= p["voice_min_window_s"]:
            m1 = float(np.percentile(lev, 90) - np.percentile(lev, 10))
            m2 = float(np.percentile(rat, 90) - np.percentile(rat, 10))
            mod = min(m1, m2)
        feats["mod"] = round(mod, 2)
        feats["flat"] = round(flat, 2)
        voice_mod = mod >= p["voice_range_db"]

        if regime == "fm":
            if keyed and mod >= p["voice_range_db"] and feats["jit"] <= p["morse_jitter_fm_bins"]:
                return "morse", feats           # keyed audio tone (MCW)
            tonal = flat < p["tonal_flatness"]
            # voiced speech is as tonal as AFSK; what separates them is that its level and its
            # low/high balance swing by much more
            if q >= p["voice_min_quiet_db"] and mod >= p["voice_range_tonal_db" if tonal else "voice_range_db"]:
                return "voice", feats
            if fill >= p["fill_on_db"] or (tonal and fill >= p["tonal_fill_db"] and q >= p["voice_min_quiet_db"]):
                return "data", feats
            return "carrier", feats
        # ssb / cw audio
        if keyed:
            return "morse", feats
        if tone_present and steady:
            return "carrier", feats
        if voice_mod:
            return "voice", feats
        if tone_present:
            return "carrier", feats
        return "data", feats

    def _track(self, F, mean_spec, band, t0, t1):
        """Follow up to max_tones narrow peaks. Returns [(tone, features)] for those present now."""
        p = self.p
        seg = mean_spec[band]
        k = 21                                                   # about 1 kHz
        pad = np.pad(seg, k // 2, mode="edge")
        local = np.median(np.lib.stride_tricks.sliding_window_view(pad, k), axis=1)
        ratio = self._db(seg) - self._db(local)
        noise_med = max(float(np.median(local)), 1e-20)
        sb = p["tone_search_bins"]
        peaks = []
        for i in np.argsort(ratio)[::-1]:
            if ratio[i] < p["tone_on_db"] or len(peaks) == p["max_tones"]:
                break
            if all(abs(int(i) - j) > sb for j in peaks):
                peaks.append(int(i))
        self.tones = [t for t in self.tones if t1 - t.seen <= p["env_s"]]
        for t in self.tones:
            t.present = False
        for i in peaks:
            b = band.start + i
            near = [t for t in self.tones if not t.present and abs(t.bin - b) <= sb + 1]
            t = min(near, key=lambda t: abs(t.bin - b)) if near else None
            if t is None:
                if len(self.tones) >= p["max_tones"]:
                    idle = [x for x in self.tones if not x.present]
                    if not idle:
                        continue
                    self.tones.remove(min(idle, key=lambda x: x.seen))
                t = _Tone(b, t0, t1, deque(maxlen=self.env_frames), deque(maxlen=self.env_frames))
                self.tones.append(t)
            t.bin, t.seen, t.present, t.db = b, t1, True, float(ratio[i])
            t.noise = noise_med
            t.ex = max(float(mean_spec[max(b - 1, 0):b + 2].sum()) - 3 * float(local[i]), 1e-20)
        for t in self.tones:                                     # per-frame level, peak bin +-1
            lo, hi = max(band.start, t.bin - sb), min(band.stop, t.bin + sb + 1)
            sub = F[:, lo:hi]
            j = np.argmax(sub, axis=1)
            q = np.pad(sub, ((0, 0), (1, 1)))
            r = np.arange(len(j))
            t.env.extend(self._db(q[r, j] + q[r, j + 1] + q[r, j + 2]).tolist())
            t.bins.extend((lo + j).tolist())
        here = [t for t in self.tones if t.present]
        if not here:
            return []
        nv = self.b_voice.stop - self.b_voice.start
        band_ex = float(mean_spec[self.b_voice].sum()) - noise_med * nv
        feats = [self._tone_feats(t) for t in here]
        steady_ex = sum(t.ex for t, f in zip(here, feats) if f["rng"] < p["carrier_range_db"])
        for t, f in zip(here, feats):
            # share of the voice-band power above noise, other steady carriers left out: about 1 for a
            # CW tone, small for the many harmonics of speech
            other = steady_ex - (t.ex if f["rng"] < p["carrier_range_db"] else 0.0)
            f["share"] = round(t.ex / max(band_ex - other, t.ex), 2)
            f["keyed"] = bool(f["key"] and f["share"] >= p["morse_tone_share"])
            del f["key"]
        return list(zip(here, feats))

    def _tone_feats(self, t):
        p = self.p
        env, bins = np.array(t.env), np.array(t.bins)
        p10, p90 = np.percentile(env, [10, 90])
        on = env > (p10 + p90) / 2
        ends = int(np.sum(on[:-1] & ~on[1:]))
        rate = ends / (len(env) * self.hop / self.sr)
        frac = float(on.mean())
        jit = float(np.std(np.diff(bins[on]))) if on.sum() > 3 else 99.0
        core = on.copy()
        core[1:-1] = on[1:-1] & on[:-2] & on[2:]                 # leave out the edges of each element
        lv = env[core] if core.sum() >= 8 else env[on]
        spread = float(np.percentile(lv, 90) - np.percentile(lv, 10)) if len(lv) else 99.0
        key = (ends >= 2 and p90 - p10 >= p["morse_range_db"] and p["morse_rate"][0] <= rate <= p["morse_rate"][1]
               and p["morse_on_frac"][0] <= frac <= p["morse_on_frac"][1]
               and jit <= p["morse_jitter_bins"] and spread <= p["morse_on_spread_db"])
        return {"rng": round(float(p90 - p10), 1), "rate": round(rate, 2), "onfrac": round(frac, 2),
                "jit": round(jit, 2), "spread": round(spread, 1), "key": key}

    def _hang(self) -> float:
        s = self.seg
        if s and s.votes["morse"] >= 2:
            return self.p["hang_morse_s"]
        return self.p["hang_s"]

    def _close(self, now: float = 0.0, force: bool = False):
        s = self.seg
        if s is None:
            return
        if not force and now - self.last_active_t < self._hang():
            return
        self.seg = None
        self._emit(s)

    def _emit(self, s: _Seg):
        d = self._seg_dict(s)
        need = self.p["min_dur_s"][d["kind"]]
        if d["kind"] != "morse" and s.strong >= self.p["strong_db"]:
            need = self.p["min_dur_strong_s"] - 0.01
        if d["end"] - d["start"] >= need:
            self.out.append(d)

    def _seg_dict(self, s: _Seg, open_: bool = False) -> dict:
        v = s.votes
        total = max(sum(v.values()), 1e-9)
        # morse needs only a share of the blocks: the gaps between elements are not "tone present"
        if v["morse"] >= 3 and v["morse"] >= 0.25 * total and v["voice"] <= v["morse"]:
            kind = "morse"
        elif v["voice"] >= self.p["voice_share"] * total and s.nvoice >= 3:
            kind = "voice"
        else:
            kind = max([k for k in KINDS if k != "voice" or s.nvoice >= 3], key=lambda k: v[k])
        snr = float(np.percentile(s.snrs, 75)) if s.snrs else 0.0
        d = {"start": round(s.start, 2), "end": round(s.end, 2), "kind": kind, "snr_db": round(snr, 1),
             "conf": round(v[kind] / total, 2), "detector": s.detector}
        tn = s.key_tones if kind == "morse" else s.tones if kind == "carrier" else []
        if tn:
            d["tone_hz"] = round(float(np.median(tn)))
        if open_:
            d["open"] = True
        return d


# ---------------------------------------------------------------------------
# Files and CLI
# ---------------------------------------------------------------------------

def detect(path: str, mode: str = "auto", chunk_s: float = 1.0, debug: bool = False) -> dict:
    """Run the streaming detector over a file, chunk by chunk, as it would run live."""
    import soundfile as sf

    info = sf.info(path)
    det = ActivityDetector(info.samplerate, mode=mode)
    if debug:
        det.debug = []
    segs = []
    bs = max(1, int(chunk_s * info.samplerate))
    for chunk in sf.blocks(path, blocksize=bs, dtype="float32", always_2d=True):
        segs += det.feed(chunk.mean(axis=1))
    segs += det.flush()
    out = {"segments": segs, "duration_s": round(info.frames / info.samplerate, 2),
           "regime": det.regime(), "sr": info.samplerate}
    if debug:
        out["blocks"] = det.debug
    return out


def _stream_stdin(sr: int, mode: str, chunk_s: float):
    """Live mode: raw signed 16-bit mono PCM on stdin. Prints one JSON line per event:
    "open" when a transmission starts (with the provisional kind), "update" when the provisional
    kind changes, "segment" when it is closed (the final record, as in the file output)."""
    det = ActivityDetector(sr, mode=mode)
    nbytes = int(chunk_s * sr) * 2
    stdin = sys.stdin.buffer
    last_kind = None
    pending = b""
    while True:
        b = stdin.read(nbytes)
        if not b:
            break
        b = pending + b
        cut = len(b) // 2 * 2
        pending = b[cut:]
        x = np.frombuffer(b[:cut], dtype="<i2").astype(np.float32) / 32768.0
        for s in det.feed(x):
            print(json.dumps({"event": "segment", **s}), flush=True)
            last_kind = None
        cur = det.current()
        if cur and cur["kind"] != last_kind:
            print(json.dumps({"event": "open" if last_kind is None else "update", **cur}), flush=True)
        last_kind = cur["kind"] if cur else None
    for s in det.flush():
        print(json.dumps({"event": "segment", **s}), flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m comms.activity",
                                 description="Find and classify transmissions in receiver audio.")
    ap.add_argument("file", nargs="?", help="audio file (ogg, wav, flac); '-' for raw s16le PCM on stdin")
    ap.add_argument("--mode", default="auto", choices=["auto", "fm", "ssb"],
                    help="demodulator that produced the audio (default: detect)")
    ap.add_argument("--tx-mode", help="transmitter mode from the catalogue (CW, FM, AFSK, BPSK...); "
                    "sets --mode when --mode is auto")
    ap.add_argument("--chunk", type=float, default=1.0, help="chunk length in seconds (streaming)")
    ap.add_argument("--sr", type=int, default=48000, help="sample rate for stdin PCM")
    ap.add_argument("--debug", action="store_true", help="also print per-block features")
    a = ap.parse_args(argv)
    if not a.file:
        ap.error("give a file or '-'")
    if a.mode == "auto" and a.tx_mode:
        a.mode = regime_for_mode(a.tx_mode)
    if a.file == "-":
        _stream_stdin(a.sr, a.mode, a.chunk)
        return
    try:
        print(json.dumps(detect(a.file, a.mode, a.chunk, a.debug)))
    except (OSError, RuntimeError) as e:          # soundfile raises a RuntimeError for unreadable files
        sys.exit(f"comms.activity: cannot read {a.file}: {e}")


if __name__ == "__main__":
    main()
