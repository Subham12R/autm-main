"""What came in before anyone transcribes it: is there speech, is it loud and clean enough, and where it is.

Runs on the 16 kHz mono WAV the app records for one utterance, before Whisper:

  level    RMS and peak in dBFS, and the share of clipped samples
  snr      loud (speech) frames against the quiet floor, in dB
  speech   per 32 ms frame, is someone talking: Silero VAD (onnxruntime, ~2 MB, fetched once) or, when
           that can't load, an energy gate over the noise floor
  trim     the speech span with 200 ms either side (push-to-talk keeps the key-press and the tail)
  gain     quiet speech lifted to about -20 dBFS, never past a -1 dBFS peak

`analyze` gives a verdict: ok, quiet, clipped, noisy or no_speech. No speech means nothing is transcribed and
the notch says it didn't catch that; quiet and clipped speech is still transcribed (after gain), with the
verdict logged and shown as a hint. After Whisper, `confident` reads its own numbers (log-probability,
no-speech probability, compression ratio) to catch a pass that made words up out of noise.
"""

from __future__ import annotations

import gzip
import logging
import math
import threading
import wave
from dataclasses import dataclass, field
from typing import Any

import numpy as np

log = logging.getLogger("autm.voice")

RATE = 16000
FRAME = 512                      # 32 ms, Silero's window at 16 kHz
CONTEXT = 64                     # Silero v5 reads the last 64 samples of the previous window with each one
PAD_S = 0.2
MIN_SPEECH_S = 0.25              # less than this is a click, a breath or a cough
QUIET_DB = -42.0                 # speech RMS below this is too quiet to trust without gain
TARGET_DB = -20.0
CLIP = 0.99
CLIPPED_SHARE = 0.002            # 0.2% of samples at full scale: distorted
NOISY_SNR_DB = 8.0
SILERO_REPO, SILERO_FILE = "onnx-community/silero-vad", "onnx/model.onnx"
SPEECH_P = 0.5


@dataclass
class Analysis:
    verdict: str                          # ok | quiet | clipped | noisy | no_speech
    rms_db: float
    peak_db: float
    clipped: float
    snr_db: float
    speech_s: float
    span: tuple[int, int] = (0, 0)       # sample range kept
    vad: str = "energy"
    notes: list[str] = field(default_factory=list)

    @property
    def speech(self) -> bool:
        return self.verdict != "no_speech"


def read(path: str) -> np.ndarray:
    """A 16-bit PCM WAV as floats in -1...1, mono (the app writes 16 kHz mono)."""
    with wave.open(path, "rb") as w:
        n, ch, width, rate = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(n)
    if width != 2:
        raise ValueError(f"{width * 8}-bit audio")
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if rate != RATE:                                     # linear resample: only for files from elsewhere (eval)
        t = np.arange(0, len(x) * RATE / rate) * rate / RATE
        x = np.interp(t, np.arange(len(x)), x).astype(np.float32)
    return x


def db(v: float) -> float:
    return 20 * math.log10(max(v, 1e-9))


def frames(x: np.ndarray) -> np.ndarray:
    n = len(x) // FRAME
    return x[: n * FRAME].reshape(n, FRAME) if n else np.zeros((0, FRAME), np.float32)


def level(x: np.ndarray) -> tuple[float, float, float]:
    """(RMS dBFS, peak dBFS, share of clipped samples)."""
    if not len(x):
        return -180.0, -180.0, 0.0
    return db(float(np.sqrt(np.mean(x ** 2)))), db(float(np.max(np.abs(x)))), float(np.mean(np.abs(x) >= CLIP))


def frame_db(x: np.ndarray) -> np.ndarray:
    f = frames(x)
    return 20 * np.log10(np.maximum(np.sqrt(np.mean(f ** 2, axis=1)), 1e-9)) if len(f) else np.zeros(0)


def snr(x: np.ndarray) -> float:
    """Loud frames (90th percentile) over the floor (10th), in dB: speech against the room."""
    e = frame_db(x)
    if len(e) < 4:
        return 0.0
    return float(np.percentile(e, 90) - np.percentile(e, 10))


def energy_speech(x: np.ndarray) -> np.ndarray:
    """Per frame: 10 dB over the room's floor and not silent; anything clearly loud counts too (a clip that is
    all talking has no quiet floor to measure against). Without a model, the fallback."""
    e = frame_db(x)
    if not len(e):
        return np.zeros(0, bool)
    floor = float(np.percentile(e, 10))
    gate = min(max(floor + 10, -55.0), -38.0)
    on = e > gate
    # a frame between two speech frames is speech (the gap between words)
    if len(on) > 2:
        on[1:-1] |= on[:-2] & on[2:]
    return on


class Silero:
    """Silero VAD v5 through onnxruntime, loaded once, on first use, shared."""

    _lock = threading.Lock()
    _session: Any = None
    _failed = False

    @classmethod
    def session(cls) -> Any:
        with cls._lock:
            if cls._session is None and not cls._failed:
                try:
                    import onnxruntime
                    from huggingface_hub import hf_hub_download
                    path = hf_hub_download(SILERO_REPO, SILERO_FILE)
                    opts = onnxruntime.SessionOptions()
                    opts.inter_op_num_threads = opts.intra_op_num_threads = 1
                    cls._session = onnxruntime.InferenceSession(path, opts, providers=["CPUExecutionProvider"])
                except Exception as e:              # offline, or no onnxruntime: the energy gate does it
                    log.info("Silero VAD unavailable (%s); using the energy gate", type(e).__name__)
                    cls._failed = True
            return cls._session

    @staticmethod
    def probs(session: Any, x: np.ndarray) -> np.ndarray:
        """Speech probability per 512-sample frame."""
        names = {i.name for i in session.get_inputs()}
        state = np.zeros((2, 1, 128), np.float32)
        context = np.zeros(CONTEXT, np.float32)
        out = []
        for f in frames(x):
            chunk = np.concatenate([context, f])[None, :].astype(np.float32)
            feed = {"input": chunk, "state": state, "sr": np.array(RATE, np.int64)}
            p, state = session.run(None, {k: v for k, v in feed.items() if k in names})[:2]
            out.append(float(np.asarray(p).reshape(-1)[0]))
            context = f[-CONTEXT:]
        return np.array(out)


def speech(x: np.ndarray, session: Any = "auto") -> tuple[np.ndarray, str]:
    """(is-speech per frame, which detector said so)."""
    s = Silero.session() if session == "auto" else session
    if s is not None:
        try:
            p = Silero.probs(s, x)
            on = p > SPEECH_P
            if len(on) > 2:
                on[1:-1] |= on[:-2] & on[2:]
            return on, "silero"
        except Exception as e:
            log.info("Silero VAD failed (%s); using the energy gate", type(e).__name__)
    return energy_speech(x), "energy"


def span(on: np.ndarray, n: int) -> tuple[int, int]:
    """The sample range from the first speech frame to the last, padded; (0, 0) with none."""
    idx = np.flatnonzero(on)
    if not len(idx):
        return 0, 0
    pad = int(PAD_S * RATE)
    return max(0, idx[0] * FRAME - pad), min(n, (idx[-1] + 1) * FRAME + pad)


def gain(x: np.ndarray, rms_db: float) -> np.ndarray:
    """Quiet speech up to about TARGET_DB, the peak kept under -1 dBFS; loud speech left as it is."""
    if rms_db >= TARGET_DB - 3 or not len(x):
        return x
    peak = float(np.max(np.abs(x))) or 1e-9
    g = min(10 ** ((TARGET_DB - rms_db) / 20), 0.89 / peak, 30.0)
    return (x * g).astype(np.float32)


def analyze(x: np.ndarray, session: Any = "auto") -> Analysis:
    on, vad = speech(x, session)
    speech_s = float(on.sum()) * FRAME / RATE
    a, b = span(on, len(x))
    voiced = frames(x)[on] if len(on) else np.zeros((0, FRAME))
    rms_db, peak_db, clipped = level(voiced.reshape(-1) if len(voiced) else x)
    s = snr(x)
    notes = []
    if speech_s < MIN_SPEECH_S:
        verdict = "no_speech"
    elif clipped >= CLIPPED_SHARE:
        verdict, notes = "clipped", ["too loud: move back from the mic"]
    elif rms_db < QUIET_DB:
        verdict, notes = "quiet", ["quiet: speak up or move closer"]
    elif s < NOISY_SNR_DB:
        verdict, notes = "noisy", ["noisy room"]
    else:
        verdict = "ok"
    return Analysis(verdict, round(rms_db, 1), round(peak_db, 1), round(clipped, 4), round(s, 1),
                    round(speech_s, 2), (a, b), vad, notes)


def prepare(x: np.ndarray, session: Any = "auto") -> tuple[np.ndarray, Analysis]:
    """The audio Whisper gets (trimmed to the speech, quiet speech lifted) and what was found."""
    r = analyze(x, session)
    if not r.speech:
        return x[:0], r
    a, b = r.span
    return gain(x[a:b], r.rms_db), r


def compression_ratio(text: str) -> float:
    """Whisper's own repetition check: a looping, made-up pass compresses far better than speech."""
    b = text.encode()
    return len(b) / max(1, len(gzip.compress(b))) if b else 0.0


def confident(segments: list[dict], text: str) -> float | None:
    """0...1 from Whisper's segments: exp(mean log-probability) weighted by length, times (1 - no-speech),
    and zero for a pass that loops (compression ratio over 2.4) or says words over no speech."""
    segs = [s for s in segments or [] if isinstance(s, dict) and "avg_logprob" in s]
    if not segs:
        return None
    if len(text) > 40 and compression_ratio(text) > 2.4:
        return 0.0
    weight = [max(1, len(str(s.get("text", "")))) for s in segs]
    lp = sum(s["avg_logprob"] * w for s, w in zip(segs, weight)) / sum(weight)
    speech_p = 1 - max(float(s.get("no_speech_prob", 0) or 0) for s in segs)
    return round(max(0.0, min(1.0, math.exp(lp) * speech_p)), 4)
