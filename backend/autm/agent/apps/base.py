"""Adapter building blocks.

An `Intent` is one thing an app can do directly (play liked songs, open a URL...). It has a
plain-English description Laya chooses between, optional regex triggers that skip Laya
entirely, and a `run(ctx)` that returns a one-line summary for the notch.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class Ctx:
    """What an intent gets to work with."""
    task: str
    match: re.Match | None             # the trigger that fired, if any (named groups = params)
    gemma: Any
    ask: Callable[[str, list[str] | None], Awaitable[str]]
    confirm: Callable[[str, str | None], Awaitable[bool]]
    progress: Callable[[str], Awaitable[None]]

    def group(self, name: str) -> str | None:
        if self.match and name in self.match.groupdict():
            value = self.match.group(name)
            return value.strip(" .!?\"'“”") if value else None
        return None

    async def param(self, name: str, describe: str) -> str | None:
        """A parameter from the trigger, else pulled out of the request by Gemma."""
        if value := self.group(name):
            return value
        d = await self.gemma.generate_json(
            "fill", f"Request: {self.task}\n\nFields:\n{name}: {describe}", max_tokens=60)
        value = str(d.get(name) or "").strip()
        return value or None


@dataclass
class Intent:
    key: str
    description: str
    run: Callable[[Ctx], Awaitable[str]]
    triggers: list[str] = field(default_factory=list)     # regexes, matched case-insensitively
    risky: bool = False                                    # always confirm first

    def trigger(self, text: str) -> re.Match | None:
        for pattern in self.triggers:
            if m := re.search(pattern, text, re.I):
                return m
        return None


@dataclass
class AppAdapter:
    name: str
    bundle_ids: tuple[str, ...]
    intents: list[Intent]
    aliases: tuple[str, ...] = ()
    always: bool = False          # applies regardless of which app is open (e.g. system volume)

    def mentioned(self, text: str) -> bool:
        t = text.lower()
        return any(re.search(rf"\b{re.escape(n)}\b", t) for n in (self.name.lower(), *self.aliases))

    def strip_mention(self, text: str) -> str:
        """'search for X in chrome' -> 'search for X', so parameters don't swallow the app name."""
        names = "|".join(re.escape(n) for n in (self.name.lower(), *self.aliases))
        return re.sub(rf"\s+(?:in|on|using|with|from|via)\s+(?:the\s+)?(?:{names})(?:\s+app)?\b", "", text, flags=re.I).strip()
