"""A voice engine you picked in Settings › Voice: hearing (voice/stt.py) or talking back (voice/tts.py).

Thinking never leaves this Mac (Kev decides, Qwen writes and sees: models/kev.py, models/local.py). Only
the voices can be a cloud service: "openai" (any OpenAI-compatible server), "groq", "gemini",
"elevenlabs", "deepgram", "xai"..., each with your own key, held in memory only and registered with the
log redactor; "local" runs on this Mac.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .. import guard


@dataclass
class Provider:
    kind: str = "local"
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    voice: str | None = None

    @classmethod
    def of(cls, p: Any) -> "Provider":
        if p is None:
            return cls()
        prov = cls(kind=str(getattr(p.kind, "value", p.kind)), base_url=p.base_url or None,
                   api_key=p.api_key or None, model=p.model or None, voice=getattr(p, "voice", None) or None)
        guard.register_secret(prov.api_key)
        return prov

    @property
    def openai_base(self) -> str:
        defaults = {"openai": "https://api.openai.com/v1", "groq": "https://api.groq.com/openai/v1",
                    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/"}
        return (self.base_url or defaults.get(self.kind, "https://api.openai.com/v1")).rstrip("/")

    def label(self) -> str:
        return f"{self.kind}:{self.model or '?'}"
