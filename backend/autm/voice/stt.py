"""Speech to text for one utterance, with the engine you picked (Settings › Voice › Hearing).

Every engine is one adapter: `@engine("name")` on an async (path, provider, terms, language) -> Heard
function. Heard is the text plus a confidence in 0...1 when the engine gives one (the app falls back
to Apple's live transcript when it's below your floor, or on an error). Adding an engine = one adapter.

On this Mac (downloaded on first use, kept loaded while you use them):
  local      Whisper small (mlx-audio, ~0.5 GB) for every language; the context prompt (your Dictionary,
             names on screen, the style you speak) sets spelling and script. Before it runs, the audio is
             checked (voice/analysis.py): no speech is never transcribed, silence is trimmed, quiet
             speech lifted. Confidence = Whisper's own log-probability, no-speech and repetition checks.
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

WHISPER = "mlx-community/whisper-small-asr-fp16"
ON_DEVICE = {"local"}
_models = IdleCache()


@dataclass
class Heard:
    text: str
    confidence: float | None = None       # None: the engine doesn't say
    quality: str | None = None            # analysis verdict: ok, quiet, clipped, noisy, no_speech


Adapter = Callable[[str, Provider, list[str], "str | None", Any], Awaitable[Heard]]
ENGINES: dict[str, Adapter] = {}


def engine(name: str):
    """Register a speech-to-text adapter under the provider kind it serves."""
    def add(fn: Adapter) -> Adapter:
        ENGINES[name] = fn
        return fn
    return add


def whisper_repo(model: str | None = None) -> str:
    return model or os.environ.get("AUTM_WHISPER_MODEL") or WHISPER


def _load(model: str | None = None):
    repo = whisper_repo(model)

    def load():
        from mlx_audio.stt.utils import load_model
        t = time.perf_counter()
        m = load_model(repo)
        log.info("%s loaded in %.1fs", repo, time.perf_counter() - t)
        return m
    return _models.get(repo, load)


def route(language: str | None) -> str | None:
    """Whisper's language for a language setting: None lets it detect (auto, and Hinglish, which switches
    between Hindi and English mid-sentence; the prompt keeps it in Roman script)."""
    lang = (language or "auto").lower()
    if lang in ("auto", "", "hinglish"):
        return None
    return lang.split("-")[0]


def _local_sync(path: str, model: str | None, terms: list[str], language: str | None, context: str | None) -> Heard:
    from . import analysis, pipeline
    x = analysis.read(path)
    audio, found = analysis.prepare(x)
    log.info("audio: %s, %.1fs speech, %.0f dBFS, snr %.0f dB (%s)", found.verdict, found.speech_s, found.rms_db,
             found.snr_db, found.vad)
    if not found.speech:
        return Heard("", 0.0, "no_speech")
    m = _load(model)
    kw: dict[str, Any] = {"condition_on_previous_text": False}      # long dictation: a bad pass doesn't spill over
    if prompt := pipeline.prompt(language, terms, context):
        kw["initial_prompt"] = prompt
    if lang := route(language):
        kw["language"] = lang
    r = m.generate(audio, **kw)
    text = (getattr(r, "text", "") or "").strip()
    if (language or "").lower() == "hinglish":
        from .roman import romanize
        text = romanize(text)                          # any Devanagari that slipped through, in Roman letters
    conf = analysis.confident(getattr(r, "segments", None) or [], text)
    log.info("whisper heard %d chars (%s), confidence %s", len(text), language or "auto", conf)
    return Heard(text, conf, found.verdict)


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
async def _whisper(path: str, p: Provider, terms: list[str], language: str | None, worker: Any) -> Heard:
    run = worker.run if worker is not None else asyncio.to_thread
    return await run(_local_sync, path, p.model, terms, language, None)


def prewarm(kind: str, language: str | None = None, worker: Any = None) -> None:
    """Load Whisper while you're still talking (the first pass otherwise waits for it)."""
    if kind not in ON_DEVICE:
        return
    run = worker.run if worker is not None else asyncio.to_thread
    asyncio.ensure_future(run(_load, None))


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
    try:
        if p.kind in ON_DEVICE:                              # silence is never transcribed: load the model itself
            await asyncio.to_thread(_load, p.model)
        else:
            f = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
            with wave.open(f.name, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b"\x00\x00" * 16000)
            await transcribe(f.name, p, [], None)
    except Exception as e:
        msg = str(e)
        hint = "check the API key" if "401" in msg or "403" in msg else msg[:120]
        return False, f"Didn't work: {hint}", [], (time.perf_counter() - t) * 1000
    ms = (time.perf_counter() - t) * 1000
    return True, f"Ready ({ms / 1000:.1f} s{' incl. download' if p.kind in ON_DEVICE and ms > 5000 else ''})", [], ms
