"""Speech to text for one utterance, with the engine you picked (Settings › Voice › Hearing).

Every engine is one adapter: `@engine("name")` on an async (path, provider, terms, language) -> Heard
function. Heard is the text plus a confidence in 0...1 when the engine gives one (the app falls back
to Apple's live transcript when it's below your floor, or on an error). Adding an engine = one adapter.

On this Mac (models downloaded on first use, kept loaded while you use them):
  local      picks one of the two below for your language (Settings › Dictation › Language): Parakeet
             for English and the European languages it knows, Whisper for Indian English, Hindi,
             Hinglish and the other Indian languages (Parakeet has none of them)
  parakeet   NVIDIA Parakeet TDT 0.6B v3 (mlx-audio): ~50 ms per utterance warm, 25 languages
  whisper    Whisper large-v3 turbo (mlx-audio): most languages; your Dictionary terms go in as its prompt
  whistle    Cactus Whistle (the cactus-needle package's speech model): 16 kHz mono WAV, <= 30 s per
             pass (longer clips stream), 7 languages; terms go in as keywords; confidence = mean word
             probability
Cloud (your key, sent per request over the app's local socket):
  openai / groq   OpenAI-compatible /audio/transcriptions (gpt-4o-transcribe, whisper-large-v3-turbo)
  elevenlabs      Scribe
  gemini          Gemini audio understanding
  deepgram        Nova-3, with your terms as key terms
The WAV is deleted afterwards. Dictionary corrections run in the app on whatever comes back.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..models.providers import Provider

from .cache import IdleCache

log = logging.getLogger("autm.stt")
os.environ.setdefault("NEEDLE_TELEMETRY", "0")      # the speech package's usage counts stay off
os.environ.setdefault("DO_NOT_TRACK", "1")

LOCAL = {"parakeet": "mlx-community/parakeet-tdt-0.6b-v3", "whisper": "mlx-community/whisper-large-v3-turbo-asr-fp16"}
ON_DEVICE = set(LOCAL) | {"whistle", "local"}
_models = IdleCache()


@dataclass
class Heard:
    text: str
    confidence: float | None = None       # None: the engine doesn't say


Adapter = Callable[[str, Provider, list[str], "str | None", Any], Awaitable[Heard]]
ENGINES: dict[str, Adapter] = {}


def engine(name: str):
    """Register a speech-to-text adapter under the provider kind it serves."""
    def add(fn: Adapter) -> Adapter:
        ENGINES[name] = fn
        return fn
    return add


def _local(kind: str, model: str | None):
    repo = model or LOCAL[kind]

    def load():
        from mlx_audio.stt.utils import load_model
        t = time.perf_counter()
        m = load_model(repo)
        log.info("%s loaded in %.1fs", repo, time.perf_counter() - t)
        return m
    return _models.get(repo, load)


# Languages Parakeet v3 transcribes (its 25 European ones); anything else goes to Whisper
PARAKEET_LANGS = {"en", "de", "fr", "es", "it", "pt", "nl", "pl", "ru", "uk", "sv", "da", "fi", "no", "cs", "sk",
                  "sl", "hr", "bg", "ro", "hu", "el", "et", "lv", "lt", "mt"}
# Whisper's prompt sets the spelling and the script it writes in: a sentence in the style you speak
STYLE = {
    "en-IN": "Okay, so I'll send the report to Priya by Friday, and then we'll book the cab to Bengaluru. "
             "Can you check Swiggy, Zomato and my UPI payments?",
    "hinglish": "Haan, main kal office aa raha hoon. Meeting ke baad call kar dena, theek hai? "
                "Mujhe report bhejni hai, so please check kar lo.",
    "hi": "हाँ, मैं कल ऑफिस आ रहा हूँ। मीटिंग के बाद कॉल कर देना, ठीक है?",
}


def route(language: str | None) -> tuple[str, str | None]:
    """(engine, Whisper language) for the `local` engine and a language setting."""
    lang = (language or "auto").lower()
    if lang in ("auto", ""):
        return "parakeet", None
    if lang == "en-in":
        return "whisper", "en"
    if lang == "hinglish":
        return "whisper", None                     # detects Hindi or English per pass; the prompt keeps Roman script
    base = lang.split("-")[0]
    return ("parakeet", None) if base in PARAKEET_LANGS else ("whisper", base)


def _whisper_prompt(language: str | None, terms: list[str]) -> str | None:
    lang = (language or "").lower()
    style = STYLE.get("en-IN" if lang == "en-in" else lang if lang == "hinglish" else lang.split("-")[0], "")
    words = ", ".join(terms[:40])
    return " ".join(x for x in (style, words) if x) or None


def _confidence(r: Any) -> float | None:
    """exp(mean log-probability) over Whisper's segments, weighted by length; None without them."""
    import math
    segs = [s for s in (getattr(r, "segments", None) or []) if isinstance(s, dict) and "avg_logprob" in s]
    if not segs:
        return None
    weight = [max(1, len(str(s.get("text", "")))) for s in segs]
    lp = sum(s["avg_logprob"] * w for s, w in zip(segs, weight)) / sum(weight)
    speech = 1 - max(float(s.get("no_speech_prob", 0) or 0) for s in segs)
    return round(max(0.0, min(1.0, math.exp(lp) * speech)), 4)


def _local_sync(path: str, kind: str, model: str | None, terms: list[str], language: str | None) -> Heard:
    whisper_lang = language
    if kind == "local":
        kind, whisper_lang = route(language)
        model = None
    m = _local(kind, model)
    kw: dict[str, Any] = {}
    if kind == "whisper":
        if prompt := _whisper_prompt(language, terms):
            kw["initial_prompt"] = prompt
        if whisper_lang and whisper_lang not in ("auto", "hinglish"):
            kw["language"] = whisper_lang.split("-")[0]
        kw["condition_on_previous_text"] = False     # long dictation: a bad pass doesn't spill into the next
    r = m.generate(path, **kw)
    text = (getattr(r, "text", "") or "").strip()
    if (language or "").lower() == "hinglish":
        from .roman import romanize
        text = romanize(text)                          # any Devanagari that slipped through, in Roman letters
    log.info("%s heard %d chars (%s)", kind, len(text), language or "auto")
    return Heard(text, _confidence(r) if kind == "whisper" else None)


async def transcribe(path: str, p: Provider, terms: list[str], language: str | None = None, worker: Any = None,
                     keep: bool = False) -> Heard:
    try:
        adapter = ENGINES.get(p.kind)
        if adapter is None:
            raise ValueError(f"no speech engine {p.kind!r}")
        return await adapter(path, p, terms, language, worker)
    finally:
        if not keep:
            try:
                os.remove(path)
            except OSError:
                pass


@engine("local")
@engine("parakeet")
@engine("whisper")
async def _mlx_audio(path: str, p: Provider, terms: list[str], language: str | None, worker: Any) -> Heard:
    run = worker.run if worker is not None else asyncio.to_thread
    return await run(_local_sync, path, p.kind, p.model, terms, language)


def prewarm(kind: str, language: str | None, worker: Any = None) -> None:
    """Load the engine you'll need while you're still talking (the first pass otherwise waits for it)."""
    if kind == "local":
        kind, _ = route(language)
    if kind not in LOCAL:
        return
    run = worker.run if worker is not None else asyncio.to_thread
    asyncio.ensure_future(run(_local, kind, None))


WHISTLE_PASS_S = 30
_WHISTLE = __import__("concurrent.futures").futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="whistle")          # Whistle's one-pass limit; longer audio goes through needle.stream


def _whistle_sync(path: str, terms: list[str], language: str | None, weights: str | None) -> Heard:
    import wave

    import needle

    lang = language if language in ("en", "de", "fr", "es", "it", "nl", "pl") else None
    with wave.open(path, "rb") as w:
        seconds = w.getnframes() / float(w.getframerate() or 16000)
    if seconds <= WHISTLE_PASS_S:
        r = needle.transcribe(path, language=lang, keywords=terms[:40] or None, word_timestamps=True, weights=weights)
        words = r.get("words") or []
    else:                                                    # dictation can run for minutes
        from needle.agent.whistle import _read_wav        # 16 kHz mono floats, as stream() wants
        samples, rate = _read_wav(path), 16000
        chunks = [samples[i:i + rate] for i in range(0, len(samples), rate)]
        texts, words = [], []
        for part in needle.stream(chunks, language=lang, keywords=terms[:40] or None, weights=weights):
            if part.get("text"):
                texts.append(part["text"])
            words += part.get("words") or []
        r = {"text": " ".join(texts)}
    probs = [w["probability"] for w in words if isinstance(w.get("probability"), (int, float))]
    conf = round(sum(probs) / len(probs), 4) if probs else (None if r.get("text") else 0.0)
    return Heard((r.get("text") or "").strip(), conf)


@engine("whistle")
async def _whistle(path: str, p: Provider, terms: list[str], language: str | None, worker: Any) -> Heard:
    loop = asyncio.get_running_loop()             # the engine is one model per process: one thread for it
    return await loop.run_in_executor(_WHISTLE, _whistle_sync, path, terms, language, p.model or None)


@engine("openai")
@engine("groq")
async def _openai_heard(path, p, terms, language, worker) -> Heard:
    return Heard(await _openai(path, p, terms, language))


@engine("elevenlabs")
async def _elevenlabs_heard(path, p, terms, language, worker) -> Heard:
    return Heard(await _elevenlabs(path, p, language))


@engine("gemini")
async def _gemini_heard(path, p, terms, language, worker) -> Heard:
    return Heard(await _gemini(path, p, terms, language))


@engine("deepgram")
async def _deepgram_heard(path, p, terms, language, worker) -> Heard:
    return Heard(await _deepgram(path, p, terms, language))


async def _openai(path: str, p: Provider, terms: list[str], language: str | None) -> str:
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=p.api_key or "not-needed", base_url=p.openai_base, timeout=30, max_retries=1)
    model = p.model or ("whisper-large-v3-turbo" if p.kind == "groq" else "gpt-4o-transcribe")
    with open(path, "rb") as f:
        r = await client.audio.transcriptions.create(file=f, model=model, prompt=", ".join(terms[:40]) or None,
                                                     language=language or None)
    return (getattr(r, "text", "") or "").strip()


async def _elevenlabs(path: str, p: Provider, language: str | None) -> str:
    import httpx
    async with httpx.AsyncClient(timeout=30) as c:
        with open(path, "rb") as f:
            r = await c.post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": p.api_key or ""},
                             data={"model_id": p.model or "scribe_v1", **({"language_code": language} if language else {})},
                             files={"file": ("speech.wav", f, "audio/wav")})
    r.raise_for_status()
    return (r.json().get("text") or "").strip()


async def _gemini(path: str, p: Provider, terms: list[str], language: str | None) -> str:
    import httpx
    audio = base64.standard_b64encode(Path(path).read_bytes()).decode()
    ask = "Transcribe this speech exactly, as plain text with punctuation. Reply with the transcript only."
    if terms:
        ask += " These words may appear, spelled like this: " + ", ".join(terms[:40]) + "."
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "audio/wav", "data": audio}}, {"text": ask}]}]}
    model = p.model or "gemini-2.5-flash"
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                         headers={"x-goog-api-key": p.api_key or ""}, json=body)
    r.raise_for_status()
    parts = r.json()["candidates"][0]["content"]["parts"]
    return "".join(x.get("text", "") for x in parts).strip()


async def _deepgram(path: str, p: Provider, terms: list[str], language: str | None) -> str:
    import httpx
    params: list[tuple[str, str]] = [("model", p.model or "nova-3"), ("smart_format", "true")]
    params += [("keyterm", t) for t in terms[:50]]
    if language:
        params.append(("language", language))
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post("https://api.deepgram.com/v1/listen", params=params, content=Path(path).read_bytes(),
                         headers={"Authorization": f"Token {p.api_key or ''}", "Content-Type": "audio/wav"})
    r.raise_for_status()
    return (r.json()["results"]["channels"][0]["alternatives"][0].get("transcript") or "").strip()


async def test(p: Provider) -> tuple[bool, str, list[str], float]:
    """Settings › Test: a second of silence through the engine (local: loads / downloads the model)."""
    import tempfile
    import wave
    t = time.perf_counter()
    f = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    with wave.open(f.name, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)
    try:
        await transcribe(f.name, p, [], None, keep=p.kind == "local")
        if p.kind == "local":                                # both engines it picks from: downloads Whisper too
            await transcribe(f.name, p, [], "en-IN")
    except Exception as e:
        msg = str(e)
        hint = "check the API key" if "401" in msg or "403" in msg else msg[:120]
        return False, f"Didn't work: {hint}", [], (time.perf_counter() - t) * 1000
    ms = (time.perf_counter() - t) * 1000
    return True, f"Ready ({ms / 1000:.1f} s{' incl. download' if p.kind in ON_DEVICE and ms > 5000 else ''})", [], ms
