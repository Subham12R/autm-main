"""Secret hygiene: nothing secret-looking is written to disk, logged, or handed to Gemma.

- `redact(text)`: masks private keys, API tokens, card numbers, passwords in key=value form,
  bearer tokens, JWTs. Used on command output (before Gemma reads it), log lines, and anything
  the decision log or a taught workflow stores.
- `looks_secret(value)`: a single typed value that should never be saved (a taught workflow
  turns it into a parameter asked for at run time instead).
- `private_dir(path)`: Autm's data folder is readable by you only (0700).
- `RedactFilter`: a logging filter that redacts every record.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

MASK = "[redacted]"

_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),                             # AWS access key id
    re.compile(r"\b(?:sk|pk|rk)-(?:live|test|proj|ant)?-?[A-Za-z0-9_-]{16,}\b"),  # Stripe/OpenAI/Anthropic-style
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),                            # GitHub tokens
    re.compile(r"\b(?:gsk|sk|xi|sk_car)_[A-Za-z0-9_]{20,}\b"),                # Groq, ElevenLabs, Cartesia
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),                          # Slack tokens
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),                                 # Google API key
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),  # JWT
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"(?i)\b(pass(?:word|wd)?|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret)"
               r"(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|\S+)"),
]
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


_SECRETS: set[str] = set()


def register_secret(value: str | None) -> None:
    """An exact key the app gave us (provider settings): never appears in logs, whatever its format."""
    if value and len(value) >= 8:
        _SECRETS.add(value)


def redact(text: str) -> str:
    if not text:
        return text
    for s in _SECRETS:
        if s in text:
            text = text.replace(s, MASK)
    for p in _PATTERNS:
        if p.groups >= 3:
            text = p.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
        else:
            text = p.sub(MASK, text)

    def card(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return MASK if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)

    return _CARD.sub(card, text)


def looks_secret(value: str | None) -> bool:
    """A typed value that must not be stored: it redacts to something different, or it looks like
    a one-time code / PIN typed on its own."""
    if not value:
        return False
    v = value.strip()
    return redact(v) != v or bool(re.fullmatch(r"\d{4,8}", v))


def private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, None
        return True
