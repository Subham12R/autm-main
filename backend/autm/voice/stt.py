"""Speech to text for one utterance, with the engine you picked (Settings › Voice › Hearing).

On this Mac (mlx-audio, models downloaded on first use, kept loaded while you use them):
  parakeet   NVIDIA Parakeet TDT 0.6B v3: ~50 ms per utterance warm, 25 languages
  whisper    Whisper large-v3 turbo: most languages; your Dictionary terms go in as its prompt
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
from pathlib import Path
from typing import Any

from ..models.providers import Provider

from .cache import IdleCache

log = logging.getLogger("autm.stt")

LOCAL = {"parakeet": "mlx-community/parakeet-tdt-0.6b-v3", "whisper": "mlx-community/whisper-large-v3-turbo-asr-fp16"}
_models = IdleCache()


def _local(kind: str, model: str | None):
    repo = model or LOCAL[kind]

    def load():
        from mlx_audio.stt.utils import load_model
        t = time.perf_counter()
        m = load_model(repo)
        log.info("%s loaded in %.1fs", repo, time.perf_counter() - t)
        return m
    return _models.get(repo, load)


def _local_sync(path: str, kind: str, model: str | None, terms: list[str], language: str | None) -> str:
    m = _local(kind, model)
    kw: dict[str, Any] = {}
    if kind == "whisper":
        if terms:
            kw["initial_prompt"] = ", ".join(terms[:40])
        if language:
            kw["language"] = language
    r = m.generate(path, **kw)
    return (getattr(r, "text", "") or "").strip()


async def transcribe(path: str, p: Provider, terms: list[str], language: str | None = None, worker: Any = None) -> str:
    try:
        if p.kind in LOCAL:
            run = worker.run if worker is not None else asyncio.to_thread
            return await run(_local_sync, path, p.kind, p.model, terms, language)
        if p.kind in ("openai", "groq"):
            return await _openai(path, p, terms, language)
        if p.kind == "elevenlabs":
            return await _elevenlabs(path, p, language)
        if p.kind == "gemini":
            return await _gemini(path, p, terms, language)
        if p.kind == "deepgram":
            return await _deepgram(path, p, terms, language)
        raise ValueError(f"no speech engine {p.kind!r}")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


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
        await transcribe(f.name, p, [], None)
    except Exception as e:
        msg = str(e)
        hint = "check the API key" if "401" in msg or "403" in msg else msg[:120]
        return False, f"Didn't work: {hint}", [], (time.perf_counter() - t) * 1000
    ms = (time.perf_counter() - t) * 1000
    return True, f"Ready ({ms / 1000:.1f} s{' incl. download' if p.kind in LOCAL and ms > 5000 else ''})", [], ms
