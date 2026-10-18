"""Talking back with a voice that isn't Apple's (Settings › Voice › Voice engine). Returns an audio
file the app plays; it's deleted after a minute.

On this Mac:
  piper    Piper (ONNX, CPU): tiny voices (~60 MB), real time on one core: the lowest system use
  kokoro   Kokoro-82M (mlx-audio, GPU): the most natural local voice (~330 MB)
Cloud (your key): openai (gpt-4o-mini-tts), elevenlabs (Flash v2.5), gemini (Gemini TTS),
cartesia (Sonic), xai (Grok voices: eve, ara, leo, rex, sal).
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

from ..models.providers import Provider

from .cache import IdleCache

log = logging.getLogger("autm.tts")

PIPER_VOICES = {   # voice id -> path in rhasspy/piper-voices
    "en_US-lessac-medium": "en/en_US/lessac/medium/en_US-lessac-medium",
    "en_US-amy-medium": "en/en_US/amy/medium/en_US-amy-medium",
    "en_US-ryan-high": "en/en_US/ryan/high/en_US-ryan-high",
    "en_GB-alba-medium": "en/en_GB/alba/medium/en_GB-alba-medium",
    "en_US-hfc_female-medium": "en/en_US/hfc_female/medium/en_US-hfc_female-medium",
}
KOKORO_VOICES = ["af_heart", "af_bella", "af_nicole", "am_michael", "am_fenrir", "bf_emma", "bm_george"]
OPENAI_VOICES = ["alloy", "ash", "coral", "echo", "sage", "shimmer", "verse"]
_cache = IdleCache()


def _out(suffix: str) -> str:
    folder = Path(tempfile.gettempdir()) / "autm-voice"
    folder.mkdir(exist_ok=True)
    now = time.time()
    for old in folder.glob("*"):                     # what the app already played
        if now - old.stat().st_mtime > 60:
            old.unlink(missing_ok=True)
    return str(folder / f"say-{int(now * 1000)}{suffix}")


def _piper_sync(text: str, voice: str, speed: float) -> str:
    from huggingface_hub import hf_hub_download
    from piper import PiperVoice, SynthesisConfig
    voice = voice if voice in PIPER_VOICES else "en_US-lessac-medium"
    def load():
        base = PIPER_VOICES[voice]
        model = hf_hub_download("rhasspy/piper-voices", base + ".onnx")
        hf_hub_download("rhasspy/piper-voices", base + ".onnx.json")
        return PiperVoice.load(model)
    piper = _cache.get(voice, load)
    path = _out(".wav")
    with wave.open(path, "wb") as w:
        piper.synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=1.0 / max(0.5, speed)))
    return path


def _kokoro_sync(text: str, voice: str, speed: float) -> str:
    import numpy as np
    import soundfile as sf
    from mlx_audio.tts.utils import load_model
    m = _cache.get("kokoro", lambda: load_model("mlx-community/Kokoro-82M-bf16"))
    chunks = [np.array(r.audio) for r in m.generate(text=text, voice=voice if voice in KOKORO_VOICES else "af_heart",
                                                    speed=speed)]
    path = _out(".wav")
    sf.write(path, np.concatenate(chunks), m.sample_rate)
    return path


async def synthesize(text: str, p: Provider, speed: float = 1.0, worker: Any = None) -> str:
    voice = getattr(p, "voice", None) or (p.model if p.kind in ("piper", "kokoro") else None) or ""
    if p.kind == "piper":
        return await asyncio.to_thread(_piper_sync, text, voice, speed)        # CPU: never waits on the GPU
    if p.kind == "kokoro":
        run = worker.run if worker is not None else asyncio.to_thread
        return await run(_kokoro_sync, text, voice, speed)
    if p.kind == "openai":
        return await _openai(text, p, voice, speed)
    if p.kind == "elevenlabs":
        return await _elevenlabs(text, p, voice, speed)
    if p.kind == "gemini":
        return await _gemini(text, p, voice)
    if p.kind == "cartesia":
        return await _cartesia(text, p, voice, speed)
    if p.kind == "xai":
        return await _xai(text, p, voice, speed)
    raise ValueError(f"no voice engine {p.kind!r}")


async def _openai(text: str, p: Provider, voice: str, speed: float) -> str:
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=p.api_key or "not-needed", base_url=p.openai_base, timeout=30, max_retries=1)
    r = await client.audio.speech.create(model=p.model or "gpt-4o-mini-tts", voice=voice or "coral", input=text,
                                         speed=speed, response_format="mp3")
    path = _out(".mp3")
    Path(path).write_bytes(r.content if hasattr(r, "content") else await r.aread())
    return path


async def _elevenlabs(text: str, p: Provider, voice: str, speed: float) -> str:
    import httpx
    vid = voice or "21m00Tcm4TlvDq8ikWAM"                       # "Rachel", a default voice
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}", params={"output_format": "mp3_44100_128"},
                         headers={"xi-api-key": p.api_key or ""},
                         json={"text": text, "model_id": p.model or "eleven_flash_v2_5", "voice_settings": {"speed": speed}})
    r.raise_for_status()
    path = _out(".mp3")
    Path(path).write_bytes(r.content)
    return path


async def _gemini(text: str, p: Provider, voice: str) -> str:
    import httpx
    model = p.model or "gemini-2.5-flash-preview-tts"
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice or "Kore"}}}}}
    async with httpx.AsyncClient(timeout=40) as c:
        r = await c.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                         headers={"x-goog-api-key": p.api_key or ""}, json=body)
    r.raise_for_status()
    pcm = base64.b64decode(r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
    path = _out(".wav")
    with wave.open(path, "wb") as w:                             # 24 kHz, 16-bit mono PCM
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(pcm)
    return path


async def _cartesia(text: str, p: Provider, voice: str, speed: float) -> str:
    import httpx
    body = {"model_id": p.model or "sonic-2", "transcript": text,
            "voice": {"mode": "id", "id": voice or "a0e99841-438c-4a64-b679-ae501e7d6091"},
            "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": 44100}, "language": "en"}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post("https://api.cartesia.ai/tts/bytes", json=body,
                         headers={"X-API-Key": p.api_key or "", "Cartesia-Version": "2025-04-16"})
    r.raise_for_status()
    path = _out(".wav")
    Path(path).write_bytes(r.content)
    return path


XAI_VOICES = ["eve", "ara", "leo", "rex", "sal"]


async def _xai(text: str, p: Provider, voice: str, speed: float) -> str:
    """xAI's Grok voices (POST /v1/tts): mp3 back, language picked from the text."""
    import httpx
    body: dict = {"text": text, "voice_id": voice if voice in XAI_VOICES else "eve", "language": "auto",
                  "output_format": {"codec": "mp3", "sample_rate": 24000}}
    if abs(speed - 1.0) > 0.01:
        body["speed"] = max(0.7, min(1.5, speed))
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(p.base_url or "https://api.x.ai/v1/tts", json=body,
                         headers={"Authorization": f"Bearer {p.api_key or ''}"})
    r.raise_for_status()
    path = _out(".mp3")
    Path(path).write_bytes(r.content)
    return path


def voices(kind: str) -> list[str]:
    return {"xai": XAI_VOICES, "piper": list(PIPER_VOICES), "kokoro": KOKORO_VOICES, "openai": OPENAI_VOICES,
            "gemini": ["Kore", "Puck", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"]}.get(kind, [])


async def test(p: Provider) -> tuple[bool, str, list[str], float]:
    t = time.perf_counter()
    try:
        path = await synthesize("Hi, I'm Autm.", p)
        os.remove(path)
    except Exception as e:
        msg = str(e)
        hint = "check the API key" if "401" in msg or "403" in msg else msg[:120]
        return False, f"Didn't work: {hint}", voices(p.kind), (time.perf_counter() - t) * 1000
    ms = (time.perf_counter() - t) * 1000
    return True, f"Ready ({ms / 1000:.1f} s)", voices(p.kind), ms
