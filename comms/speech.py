"""Speech-to-text for satellite and receiver audio, with a guard against invented text.

Contract (docs/comms-format.md):
    python -m comms.speech FILE.ogg [--start s --end s]
    -> {"model":"...","segments":[{"start":s,"end":s,"text":"...","lang":"en","conf":0..1}]}

Pipeline, the same for whole files and for live streams:

1. Decode to 16 kHz mono (PyAV, any format the server or SatNOGS gives us).
2. Find where something could be spoken:
   * FM receiver audio with no squelch is loud white-ish noise when nothing is on the air, and a
     signal "quiets" that noise, most clearly above the voice band. If the audio has such noise,
     the regions where the 4.5-7.5 kHz band drops well below the noise level are candidates
     (the "carrier gate"). Silero VAD sees nothing in this audio (measured, see docs/speech.md),
     so it cannot be the only filter.
   * Otherwise Silero VAD (bundled with faster-whisper) picks the speech regions.
3. Band-pass 250-3400 Hz when FM noise was found, then transcribe each region.
4. Guard: Whisper writes fluent sentences into noise ("Thanks for watching, please subscribe").
   Every segment gets a confidence; segments under the threshold, with a high no-speech
   probability, repetitive text, or a known noise phrase are DROPPED, never printed as a guess.
   The thresholds were set on real non-voice satellite recordings (negatives) and on read speech
   mixed into real satellite noise (positives); see docs/speech.md for the numbers.

Backends: Cohere Transcribe 2.0 Nano (`cohere-nano`, the default: transformers + torch on CPU,
Apache-2.0 weights, 14 languages), faster-whisper `small` (the fallback) and `base` (CTranslate2, int8),
Moonshine Streaming small (English only). Everything runs on this computer; no audio leaves it.

Streaming: `Streamer` takes audio in chunks of any length (a few seconds is the intended use) and
returns segments as soon as an utterance has ended (or has run for `max_utt` seconds).
    python -m comms.speech --stream FILE.ogg --chunk 3    # simulates a live feed from a file
    ... | python -m comms.speech --stream - --rate 16000  # raw s16le mono on stdin, JSON lines out
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import re
import sys
import time

import numpy as np

SR = 16000
FRAME = 0.1                      # seconds per analysis frame for the carrier gate
DEFAULT_MODEL = "cohere-nano"
FALLBACK_MODEL = "small"         # used if the default cannot be loaded (no transformers/torch, no weights)
# lowest accepted confidence per model, calibrated by tests/speech/sweep.py, see docs/speech.md
MIN_CONF = {"cohere-nano": 0.70, "small": 0.55, "base": 0.55, "moonshine-small": 0.60}
MIN_SPEECH_S = 1.5               # shorter bursts are dropped: too little context, mostly invented words
DEFAULTS = {
    "max_no_speech": 0.60,       # whisper's own no-speech probability
    "max_compression": 2.2,      # repetitive text ("really, really, really, ...")
    "beam_size": 5,
}
MODELS = {
    "small": ("whisper", "small"),
    "base": ("whisper", "base"),
    "whisper-small": ("whisper", "small"),
    "whisper-base": ("whisper", "base"),
    "cohere-nano": ("cohere", "CohereLabs/cohere-transcribe-2.0-nano"),
    "moonshine-small": ("moonshine", "moonshine-ai/moonshine-streaming-small"),
}

# Phrases Whisper produces on noise, music and silence (subtitle-credit residue of its training
# data). Matched against the whole segment after _norm(): lower case, punctuation turned into spaces. Seen on our own
# negatives or widely reported; a real radio contact never says these.
NOISE_PHRASES = [
    r"thanks? (you )?for watching.*", r"please subscribe.*", r".*(like|subscribe) (button|to (my|the|our) channel).*",
    r"subtitles? (by|made by|created by).*", r".*amara org.*", r"transcription by.*", r"translated by.*",
    r"(thank you *)+", r"(bye *)+", r"you", r"music", r"applause", r"silence",
    r"(i'?m going to|i'?ll) see you (in the|next) .*", r"see you (in the )?next (time|video).*",
    r"untertitel.*", r"sous titr.*", r"napisy .*", r"продолжение следует.*", r"редактор субтитров.*",
]
_NOISE_RE = [re.compile(p) for p in NOISE_PHRASES]


def _norm(text: str) -> str:
    return re.sub(r"[^\w' ]+", " ", text.lower().replace("\u2019", "'")).strip() if text else ""


def is_noise_phrase(text: str) -> bool:
    t = re.sub(r"\s+", " ", _norm(text)).strip()
    return any(r.fullmatch(t) for r in _NOISE_RE)


# --------------------------------------------------------------------------- audio

def load_audio(path, start: float | None = None, end: float | None = None, sr: int = SR) -> np.ndarray:
    """Any audio file (ogg/vorbis, wav, flac, opus, ...) -> float32 mono at `sr`."""
    import av
    c = av.open(path if not isinstance(path, (bytes, bytearray)) else io.BytesIO(path))
    try:
        rs = av.AudioResampler(format="s16", layout="mono", rate=sr)
        out = []
        for fr in c.decode(audio=0):
            for f2 in rs.resample(fr):
                out.append(f2.to_ndarray().reshape(-1))
        for f2 in rs.resample(None):
            out.append(f2.to_ndarray().reshape(-1))
    finally:
        c.close()
    a = (np.concatenate(out).astype(np.float32) / 32768.0) if out else np.zeros(0, np.float32)
    a = np.nan_to_num(a, nan=0.0, posinf=0.0, neginf=0.0)
    s = int((start or 0) * sr)
    e = int(end * sr) if end is not None else None
    return a[s:e]


def bandpass(a: np.ndarray, lo=250.0, hi=3400.0, sr=SR) -> np.ndarray:
    from scipy.signal import butter, sosfilt
    sos = butter(6, [lo, hi], btype="band", fs=sr, output="sos")
    return sosfilt(sos, a).astype(np.float32)


def _frame_bands(a: np.ndarray, sr=SR):
    """Per 0.1 s frame: power in 4.5-7.5 kHz (dB), spectral flatness there, and 300-3000 Hz power."""
    n = int(FRAME * sr)
    m = len(a) // n
    if m == 0:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    fr = a[: m * n].reshape(m, n) * np.hanning(n)
    P = np.abs(np.fft.rfft(fr, axis=1)) ** 2 + 1e-12
    f = np.fft.rfftfreq(n, 1 / sr)
    hb = P[:, (f > 4500) & (f < 7500)]
    hf = 10 * np.log10(hb.mean(1))
    flat = np.exp(np.log(hb).mean(1)) / hb.mean(1)
    vb = 10 * np.log10(P[:, (f > 300) & (f < 3000)].mean(1))
    return hf, flat, vb


class CarrierGate:
    """FM quieting detector. Keeps a running reference of the open-squelch noise level.

    A frame is "FM noise" when its 4.5-7.5 kHz band is spectrally flat (flatness > 0.35) and
    loud (> -50 dB re full scale per bin). The noise reference is the 98th percentile of those
    frames (not the median: quieted frames are flat too, and a long over would otherwise pull the
    reference down to its own level and hide itself). A frame is "carrier" when that band is QUIET_DB below
    the reference. No noise frames seen yet -> the gate is inactive and the caller falls back to Silero VAD.

    Live (history_frames set): quieted frames stay out of the history, so a carrier that stays up does not
    become its own reference; after MAX_TX_FRAMES of it, it is taken for a lasting change of volume.
    Whole file (history_frames=None): one reference for the file, because SatNOGS records at a fixed gain.
    """
    QUIET_DB = 6.0
    MAX_TX_FRAMES = 18000        # 30 minutes

    def __init__(self, history_frames: int | None = 1200):
        self.noise = []          # recent HF levels of noise frames
        self.hist = history_frames
        self.quiet_run = 0       # frames since the last one at noise level

    def update(self, hf, flat):
        is_noise = (flat > 0.35) & (hf > 10 * math.log10(1e-5 * int(FRAME * SR)))
        if self.hist is None:
            self.noise.extend(hf[is_noise].tolist())
            return
        for i in range(0, len(hf), 10):                       # 1 s at a time
            h, ok = hf[i:i + 10], is_noise[i:i + 10]
            if self.active:
                quiet = h < self.reference() - self.QUIET_DB
                self.quiet_run = self.quiet_run + len(h) if quiet.all() else 0
                if self.quiet_run <= self.MAX_TX_FRAMES:
                    ok = ok & ~quiet
            self.noise = (self.noise + h[ok].tolist())[-self.hist:]

    def reference(self) -> float:
        return float(np.percentile(self.noise, 98))

    @property
    def active(self) -> bool:
        return len(self.noise) >= 20

    def carrier(self, hf):
        if not self.active:
            return np.zeros(len(hf), bool)
        return hf < self.reference() - self.QUIET_DB


def _runs(mask: np.ndarray, step: float, pad: float, merge: float, min_len: float):
    """Boolean frame mask -> [(start_s, end_s)] with padding, gap merging and a minimum length."""
    out = []
    i, n = 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            out.append([max(0.0, i * step - pad), j * step + pad])
            i = j
        else:
            i += 1
    merged = []
    for s, e in out:
        if merged and s - merged[-1][1] < merge:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged if e - s >= min_len]


def silero_regions(a: np.ndarray, threshold=0.5):
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    ts = get_speech_timestamps(a, VadOptions(threshold=threshold, min_speech_duration_ms=250,
                                             min_silence_duration_ms=600, speech_pad_ms=300))
    return [(t["start"] / SR, t["end"] / SR) for t in ts]


WHOLE_IF_SHORT = 30.0


def find_regions(a: np.ndarray, gate: CarrierGate | None = None, segment: str = "auto"):
    """Candidate speech regions in seconds, and whether FM noise was found (-> band-pass).

    segment="auto": carrier gate if the audio has open-squelch FM noise, else Silero VAD; if neither
    finds anything in a clip of at most WHOLE_IF_SHORT seconds, the whole clip is used (a live
    segment that the activity detector already cut out; Silero misses speech in FM audio).
    segment="whole": no region finding, the guard alone decides.
    """
    dur = len(a) / SR
    if not dur:
        return [], False
    gate = gate or CarrierGate(history_frames=None)
    hf, flat, _ = _frame_bands(a)
    gate.update(hf, flat)
    fm = gate.active
    if segment == "whole":
        return [(0.0, dur)], fm
    if fm:
        regs = _runs(gate.carrier(hf), FRAME, pad=0.2, merge=0.6, min_len=0.5)
    else:
        regs = silero_regions(a)
    if not regs and dur <= WHOLE_IF_SHORT:
        regs = [(0.0, dur)]
    return regs, fm


# --------------------------------------------------------------------------- models

_LOADED = {}


def _threads():
    return int(os.environ.get("AOSLOS_SPEECH_THREADS", min(4, os.cpu_count() or 4)))


class WhisperBackend:
    def __init__(self, size: str, beam_size: int = DEFAULTS["beam_size"]):
        from faster_whisper import WhisperModel
        self.name = f"faster-whisper-{size}-int8"
        self.m = WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=_threads())
        self.beam = beam_size

    def run(self, a: np.ndarray, lang: str | None = None):
        """-> list of raw segments: start, end (s, relative to `a`), text, lang, features."""
        segs, info = self.m.transcribe(
            a, language=lang, beam_size=self.beam, vad_filter=False, word_timestamps=True,
            temperature=0.0, condition_on_previous_text=False,
            no_speech_threshold=None, log_prob_threshold=None, compression_ratio_threshold=None)
        out = []
        for s in segs:
            words = list(s.words or [])
            wp = float(np.mean([w.probability for w in words])) if words else 0.0
            out.append({"start": float(s.start), "end": float(s.end), "text": s.text.strip(),
                        "lang": info.language, "lang_p": float(info.language_probability),
                        "wp": wp, "logprob": float(s.avg_logprob), "no_speech": float(s.no_speech_prob),
                        "cr": float(s.compression_ratio)})
        return out


def _cached_first(load, repo, **kw):
    """Load from the local cache without contacting any server; download only if it is not there."""
    try:
        return load(repo, local_files_only=True, **kw)
    except OSError:
        return load(repo, **kw)


class CohereBackend:
    """Cohere Transcribe 2.0 Nano. No word timestamps used here: one segment per region."""

    def __init__(self, repo: str):
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        torch.set_num_threads(_threads())
        self.torch = torch
        self.name = "cohere-transcribe-2.0-nano-fp32"
        self.proc = _cached_first(AutoProcessor.from_pretrained, repo)
        self.m = _cached_first(AutoModelForSpeechSeq2Seq.from_pretrained, repo, dtype=torch.float32).eval()
        self.specials = set(self.proc.tokenizer.all_special_ids)
        self.nospeech = self.proc.tokenizer.convert_tokens_to_ids("<|nospeech|>")

    def run(self, a: np.ndarray, lang: str | None = None):
        import logging
        logging.getLogger("transformers").setLevel(logging.ERROR)
        inp = self.proc.apply_transcription_request(a, sampling_rate=SR, language=lang)
        chunk_idx = inp.pop("audio_chunk_index", None)
        max_new = min(448, int(min(len(a) / SR, 35.0) * 12) + 16)     # speech is well under 12 tokens/s
        with self.torch.inference_mode():
            out = self.m.generate(**inp, return_dict_in_generate=True, output_scores=True, max_new_tokens=max_new)
        texts = self.proc.decode(out.sequences, skip_special_tokens=True, audio_chunk_index=chunk_idx)
        text = " ".join(t.strip() for t in (texts if isinstance(texts, list) else [texts])).strip()
        # the model does not report which language it heard: "und" (undetermined) unless forced
        seg = _token_features(text, out.sequences, out.scores, self.m, self.specials, self.nospeech, lang or "und")
        seg.update(start=0.0, end=len(a) / SR)
        return [seg]


def _token_features(text, seqs, scores, model, specials, nospeech_id=None, lang="und"):
    """Mean token probability etc. from HF generate() scores -> one raw segment (no times)."""
    import zlib
    sc = model.compute_transition_scores(seqs, scores, normalize_logits=True)
    gen = seqs[:, -sc.shape[1]:]
    lp, nos = [], False
    for row_tok, row_sc in zip(gen.tolist(), sc.tolist()):
        for t, v in zip(row_tok, row_sc):
            if nospeech_id is not None and t == nospeech_id:
                nos = True
            if t not in specials and math.isfinite(v):
                lp.append(v)
    p = [math.exp(x) for x in lp]
    raw = text.encode()
    return {"text": text, "lang": lang, "lang_p": 0.0, "wp": float(np.mean(p)) if p else 0.0,
            "logprob": float(np.mean(lp)) if lp else -10.0, "no_speech": 1.0 if nos else 0.0,
            "cr": len(raw) / max(1, len(zlib.compress(raw))) if raw else 0.0}


class MoonshineBackend:
    """Moonshine Streaming (MIT, English only). Run here on whole regions through transformers;
    the transformers path does not do incremental encoder streaming (model card)."""

    def __init__(self, repo: str):
        import torch
        from transformers import AutoProcessor, MoonshineStreamingForConditionalGeneration
        torch.set_num_threads(_threads())
        self.torch = torch
        self.name = "moonshine-streaming-small-fp32"
        self.proc = _cached_first(AutoProcessor.from_pretrained, repo)
        self.m = _cached_first(MoonshineStreamingForConditionalGeneration.from_pretrained, repo, dtype=torch.float32).eval()
        self.specials = set(self.proc.tokenizer.all_special_ids)

    def run(self, a: np.ndarray, lang: str | None = None):
        inp = self.proc(a, sampling_rate=SR, return_tensors="pt")
        max_len = max(8, int(len(a) / SR * 6.5) + 4)     # card: ~6.5 tokens/s caps hallucination loops
        with self.torch.inference_mode():
            out = self.m.generate(**inp, max_length=max_len, return_dict_in_generate=True, output_scores=True)
        text = self.proc.decode(out.sequences[0], skip_special_tokens=True).strip()
        seg = _token_features(text, out.sequences, out.scores, self.m, self.specials, lang="en")
        seg.update(start=0.0, end=len(a) / SR)
        return [seg]


def get_model(name: str | None = None):
    """Load a backend once. name=None: the default model, or Whisper small if that cannot be loaded."""
    if name is None:
        try:
            return get_model(DEFAULT_MODEL)
        except Exception as e:
            print(f"comms.speech: {DEFAULT_MODEL} not available ({type(e).__name__}: {e}); "
                  f"using whisper {FALLBACK_MODEL}", file=sys.stderr)
            _LOADED[DEFAULT_MODEL] = get_model(FALLBACK_MODEL)
            return _LOADED[DEFAULT_MODEL]
    if name not in MODELS:
        raise ValueError(f"unknown model {name!r}; one of {sorted(MODELS)}")
    if name not in _LOADED:
        kind, ref = MODELS[name]
        be = {"whisper": WhisperBackend, "cohere": CohereBackend, "moonshine": MoonshineBackend}[kind](ref)
        be.min_conf = MIN_CONF[name.replace("whisper-", "")]
        _LOADED[name] = be
    return _LOADED[name]


# --------------------------------------------------------------------------- guard

def judge(seg: dict, min_conf: float, max_no_speech=DEFAULTS["max_no_speech"],
          max_cr=DEFAULTS["max_compression"]):
    """-> (conf 0..1, reason it is dropped or None)."""
    text = seg["text"]
    # confidence: mean word (token) probability, discounted by the no-speech probability
    conf = seg["wp"] * (1.0 - 0.5 * seg["no_speech"])
    dur = max(0.05, seg["end"] - seg["start"])
    if not _norm(text):
        return conf, "empty"
    if is_noise_phrase(text):
        return conf, "noise-phrase"
    if seg["no_speech"] > max_no_speech:
        return conf, "no-speech"
    if seg["cr"] > max_cr:
        return conf, "repetitive"
    if seg.get("region_s", 99.0) < MIN_SPEECH_S:
        return conf, "too-short"
    if len(text) / dur > 30:
        return conf, "too-fast"
    if conf < min_conf:
        return conf, "low-confidence"
    return conf, None


# --------------------------------------------------------------------------- batch

def transcribe(path, start: float | None = None, end: float | None = None, model: str | None = None,
               min_conf: float | None = None, lang: str | None = None,
               keep_dropped: bool = False, audio: np.ndarray | None = None, debug: bool = False,
               segment: str = "auto") -> dict:
    """File (or `audio` at 16 kHz) -> contract dict. Times are seconds from the start of the recording.

    keep_dropped: add "dropped" (segments the guard refused, with the reason).
    debug: add "raw" (every segment with all guard features), for calibration."""
    t_wall, t_cpu = time.time(), time.process_time()
    a = audio if audio is not None else load_audio(path, start, end)
    off = float(start or 0.0)
    regions, fm = find_regions(a, segment=segment)
    if not regions:                       # nothing to read: do not load the model for it
        return {"model": MODELS[model or DEFAULT_MODEL][1], "segments": [], **({"dropped": []} if keep_dropped else {}),
                **({"raw": [], "regions": []} if debug else {}),
                "stats": {"audio_s": round(len(a) / SR, 1), "regions": 0, "region_s": 0.0, "fm_noise": fm,
                          "wall_s": round(time.time() - t_wall, 2), "cpu_s": round(time.process_time() - t_cpu, 2), "rtf": None}}
    be = get_model(model)
    min_conf = be.min_conf if min_conf is None else min_conf
    x = bandpass(a) if fm else a
    segs, dropped, raw = [], [], []
    for rs, re_ in regions:
        piece = x[int(rs * SR): int(re_ * SR)]
        if len(piece) < int(0.3 * SR):
            continue
        piece = piece / (np.abs(piece).max() + 1e-9) * 0.9
        for s in be.run(piece, lang=lang):
            s["region_s"] = len(piece) / SR
            s["start"] += rs
            s["end"] = min(s["end"] + rs, re_)
            conf, why = judge(s, min_conf=min_conf)
            out = {"start": round(off + s["start"], 2), "end": round(off + s["end"], 2), "text": s["text"],
                   "lang": s["lang"], "conf": round(conf, 3)}
            if debug:
                raw.append({**s, "start": out["start"], "end": out["end"], "conf": conf, "why": why})
            if why is None:
                segs.append(out)
            elif keep_dropped:
                dropped.append({**out, "why": why, "no_speech": round(s["no_speech"], 2), "cr": round(s["cr"], 2)})
    res = {"model": be.name, "segments": segs}
    dur = len(a) / SR
    res["stats"] = {"audio_s": round(dur, 1), "regions": len(regions),
                    "region_s": round(sum(e - s for s, e in regions), 1), "fm_noise": fm,
                    "wall_s": round(time.time() - t_wall, 2),
                    "cpu_s": round(time.process_time() - t_cpu, 2),
                    "rtf": round((time.time() - t_wall) / dur, 3) if dur else None}
    if keep_dropped:
        res["dropped"] = dropped
    if debug:
        res["raw"] = raw
        res["regions"] = [(round(off + a_, 2), round(off + b_, 2)) for a_, b_ in regions]
    return res


run = transcribe


# --------------------------------------------------------------------------- streaming

class Streamer:
    """Live transcription. feed() audio chunks (16 kHz float32) -> finished segments.

    Utterance-based: an active region (carrier or VAD) is transcribed once it has been followed by
    `tail` seconds of inactivity, or when it has run `max_utt` seconds (then it is cut and the rest
    continues as a new utterance). Delay = tail + processing time; measured in docs/speech.md.
    """

    def __init__(self, model=None, min_conf=None, lang=None, tail=0.6, max_utt=8.0,
                 keep_dropped=False):
        self.be = get_model(model)
        min_conf = self.be.min_conf if min_conf is None else min_conf
        self.min_conf, self.lang, self.tail, self.max_utt = min_conf, lang, tail, max_utt
        self.keep_dropped = keep_dropped
        self.gate = CarrierGate()
        self.buf = np.zeros(0, np.float32)   # audio not yet consumed
        self.t0 = 0.0                        # stream time of buf[0]
        self.n_in = 0
        self.busy_s = 0.0
        self.last_proc_s = 0.0
        self._seen_frames = 0

    @property
    def now(self):
        return self.n_in / SR

    def _transcribe(self, piece, t_start, fm):
        x = bandpass(piece) if fm else piece
        x = x / (np.abs(x).max() + 1e-9) * 0.9
        out = []
        for s in self.be.run(x, lang=self.lang):
            s["region_s"] = len(piece) / SR
            conf, why = judge(s, min_conf=self.min_conf)
            seg = {"start": round(t_start + s["start"], 2), "end": round(t_start + min(s["end"], len(piece) / SR), 2),
                   "text": s["text"], "lang": s["lang"], "conf": round(conf, 3)}
            if why is None:
                out.append(seg)
            elif self.keep_dropped:
                out.append({**seg, "dropped": why})
        return out

    def feed(self, chunk: np.ndarray, final=False):
        t = time.time()
        chunk = np.asarray(chunk, np.float32).reshape(-1)
        self.n_in += len(chunk)
        self.buf = np.concatenate([self.buf, chunk])
        n = int(FRAME * SR)
        hf, flat, _ = _frame_bands(self.buf)
        # update the noise reference only with frames not seen before
        self.gate.update(hf[self._seen_frames:], flat[self._seen_frames:])
        if self.gate.active:
            fm = True
            act = self.gate.carrier(hf)
            regs = _runs(act, FRAME, pad=0.2, merge=0.6, min_len=0.5)
        else:
            fm = False
            regs = silero_regions(self.buf) if len(self.buf) >= SR // 2 else []
        buf_s = len(self.buf) / SR
        out, cut = [], None
        for s, e in regs:
            e = min(e, buf_s)
            closed = final or (buf_s - e) >= self.tail
            if closed or (e - s) >= self.max_utt:
                if not closed:
                    e = s + self.max_utt
                if e - s >= 0.3:
                    out += self._transcribe(self.buf[int(s * SR): int(e * SR)], self.t0 + s, fm)
                cut = e
            else:
                break                         # an open utterance: wait for more audio
        if cut is None:                        # nothing closed: keep the open utterance, or 1 s of context
            cut = regs[0][0] if regs else max(0.0, buf_s - 1.0)
        k = int(cut * SR) // n * n
        self.buf = self.buf[k:]
        self.t0 += k / SR
        self._seen_frames = max(0, len(hf) - k // n)
        self.last_proc_s = time.time() - t
        self.busy_s += self.last_proc_s
        return out

    def flush(self):
        return self.feed(np.zeros(0, np.float32), final=True)


def stream_file(path, model=None, chunk=3.0, realtime=False, **kw):
    """Simulate a live feed from a file. Returns (segments with emit info, stats)."""
    a = load_audio(path)
    st = Streamer(model=model, **kw)
    out, step = [], int(chunk * SR)
    t_start = time.time()
    for i in range(0, len(a), step):
        if realtime:
            wait = t_start + i / SR - time.time()
            if wait > 0:
                time.sleep(wait)
        segs = st.feed(a[i:i + step])
        avail = min(len(a), i + step) / SR       # stream time when this chunk was complete
        for s in segs:
            # delay: end of the utterance (stream time) -> text exists, if audio arrives in real time
            # and processing keeps up (rtf < 1): waiting for the chunk + processing of this feed
            s["delay_s"] = round(avail - s["end"] + st.last_proc_s, 2)
            out.append(s)
    segs = st.flush()
    for s in segs:
        s["delay_s"] = round(len(a) / SR - s["end"] + st.last_proc_s, 2)
        out.append(s)
    wall = time.time() - t_start
    return out, {"audio_s": round(len(a) / SR, 1), "wall_s": round(wall, 2), "busy_s": round(st.busy_s, 2),
                 "rtf": round(st.busy_s / (len(a) / SR), 3) if len(a) else None, "chunk_s": chunk}


# --------------------------------------------------------------------------- CLI

def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m comms.speech", description=__doc__.split("\n")[0])
    p.add_argument("file", help="audio file, or - for raw s16le mono on stdin with --stream")
    p.add_argument("--start", type=float)
    p.add_argument("--end", type=float)
    p.add_argument("--model", default=os.environ.get("AOSLOS_SPEECH_MODEL"), choices=sorted(MODELS))
    p.add_argument("--min-conf", type=float, default=None, help="default: calibrated per model")
    p.add_argument("--lang", default=None, help="force a language (en, es, pl, ...); default: detect")
    p.add_argument("--keep-dropped", action="store_true", help="also list dropped segments and why")
    p.add_argument("--stream", action="store_true", help="streaming mode: JSON line per segment")
    p.add_argument("--chunk", type=float, default=3.0, help="stream chunk length in seconds")
    p.add_argument("--rate", type=int, default=SR, help="sample rate of raw stdin audio")
    p.add_argument("--realtime", action="store_true", help="with a file: feed at real-time pace")
    a = p.parse_args(argv)
    if a.model is not None and a.model not in MODELS:      # argparse does not check a default taken from the environment
        p.error(f"AOSLOS_SPEECH_MODEL={a.model!r} is not one of {', '.join(sorted(MODELS))}")
    if a.file != "-":
        import av
        try:
            load_audio(a.file, 0, 0)
        except (OSError, av.error.FFmpegError, IndexError) as e:
            sys.exit(f"comms.speech: cannot read {a.file}: {e}")
    if not a.stream:
        r = transcribe(a.file, a.start, a.end, model=a.model, min_conf=a.min_conf, lang=a.lang,
                       keep_dropped=a.keep_dropped)
        print(json.dumps(r, ensure_ascii=False))
        return 0
    if a.file == "-":
        st = Streamer(model=a.model, min_conf=a.min_conf, lang=a.lang, keep_dropped=a.keep_dropped)
        step = int(a.chunk * a.rate) * 2
        while True:
            raw = sys.stdin.buffer.read(step)
            if not raw:
                break
            x = np.frombuffer(raw[: len(raw) // 2 * 2], "<i2").astype(np.float32) / 32768.0
            if a.rate != SR:
                from scipy.signal import resample_poly
                g = math.gcd(a.rate, SR)
                x = resample_poly(x, SR // g, a.rate // g).astype(np.float32)
            for s in st.feed(x):
                print(json.dumps(s, ensure_ascii=False), flush=True)
        for s in st.flush():
            print(json.dumps(s, ensure_ascii=False), flush=True)
        return 0
    segs, stats = stream_file(a.file, model=a.model, chunk=a.chunk, realtime=a.realtime, min_conf=a.min_conf,
                              lang=a.lang, keep_dropped=a.keep_dropped)
    for s in segs:
        print(json.dumps(s, ensure_ascii=False))
    print(json.dumps({"stats": stats}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
