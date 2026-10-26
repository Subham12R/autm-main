"""Adapter building blocks.

An `Intent` is one thing an app can do directly (play liked songs, open a URL...). It has a
plain-English description Kev chooses between, optional regex triggers that skip Kev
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
    control: Any = None                # autm.control.Control, for intents that finish the job in the UI
    how: str = "rule"                  # how the intent was picked: "rule" (exact phrase) or "decider" (classified)
    args: dict = field(default_factory=dict)   # typed arguments (tool call); checked before regex groups
    fill: Callable[[], Awaitable[dict]] | None = None   # asks Gemma for the tool's arguments (native tool call)
    skill: Callable[[str, dict], Awaitable[str]] | None = None   # the agent's own handlers ("look", "open_app"...)
    speak: bool = False                                  # set by a tool whose summary is an answer to read aloud

    def group(self, name: str) -> str | None:
        if self.args.get(name) not in (None, ""):
            return str(self.args[name]).strip(" .!?\"'“”")
        if self.match and name in self.match.groupdict():
            value = self.match.group(name)
            return value.strip(" .!?\"'“”") if value else None
        return None

    async def param(self, name: str, describe: str) -> str | None:
        """A parameter from the trigger or the tool call, else the writer fills the tool's arguments
        (one checked, grounded call for all of them), else a free-form fill that is kept only when the
        request says it (tools/grounding.py): never a value nobody said."""
        if value := self.group(name):
            return value
        if self.fill is not None:
            self.args.update({k: v for k, v in (await self.fill()).items() if v not in (None, "")})
            self.fill = None                          # one call per task
            if value := self.group(name):
                return value
            return None
        from ...tools.grounding import said_in
        d = await self.gemma.generate_json(
            "fill", f"Request: {self.task}\n\nFields:\n{name}: {describe}", max_tokens=60)
        value = str(d.get(name) or "").strip()
        return value if value and said_in(value, self.task) else None


# MARK: volume wording, shared by the Mac and Spotify adapters

_UP = r"up|louder|increase|raise|higher|boost|turn up|crank|pump"
_DOWN = r"down|quieter|decrease|lower|reduce|softer|turn down|quieten|dim"
VOLUME_TRIGGER = (rf"\b(?:volume|sound level)\b|\b(?:louder|quieter|softer)\b|\b(?:full|max(?:imum)?) sound\b"
                  rf"|\bturn (?:it|the (?:sound|music|audio)) (?:up|down)\b|\bturn (?:up|down) the (?:sound|music|audio)\b"
                  rf"|\b(?:sound|audio) (?:up|down)\b")


@dataclass
class VolumeChange:
    level: int | None = None        # absolute 0-100
    direction: int = 0              # +1 up, -1 down, 0 = not said
    step: int | None = None         # "by 20", "a bit", "a lot"


def parse_volume(text: str) -> VolumeChange:
    """'increase the volume' / 'turn it down a bit' / 'volume to 40%' / 'max volume'."""
    t = text.lower()
    if re.search(r"\b(?:max(?:imum)?|full) (?:volume|sound)\b|\bvolume (?:to )?(?:the )?max(?:imum)?\b|"
                 r"\b(?:to|at) (?:a |the )?(?:full|max(?:imum)?|100)\b|\ball the way up\b|\bcompletely (?:up|full)\b|"
                 r"\bvolume (?:all the way |completely )?(?:full|max(?:imum)?)\b", t):
        return VolumeChange(level=100)
    by = re.search(r"\bby (\d{1,3})\s*(?:%|percent)?", t)
    to = re.search(r"\b(?:to|at)\s+(\d{1,3})\s*(?:%|percent)?\b|\bvolume\s+(\d{1,3})\b|\b(\d{1,3})\s*(?:%|percent)", t)
    if to and not by:
        return VolumeChange(level=max(0, min(100, int(next(g for g in to.groups() if g)))))
    ups = [m.start() for m in re.finditer(rf"\b(?:{_UP})\b", t)]
    downs = [m.start() for m in re.finditer(rf"\b(?:{_DOWN})\b", t)]
    direction = 0
    if ups or downs:                                   # the word said first wins ("lower, not louder")
        direction = 1 if (ups and (not downs or ups[0] < downs[0])) else -1
    step = int(by.group(1)) if by else 6 if re.search(r"\b(?:a (?:little|bit|touch)|slightly)\b", t) \
        else 25 if re.search(r"\b(?:a lot|way|much)\b", t) else None
    return VolumeChange(direction=direction, step=step)


async def volume_change(ctx: Ctx) -> VolumeChange | None:
    """What the request asks for; asks "louder or quieter?" rather than guessing a direction."""
    change = parse_volume(ctx.task)
    if change.level is not None or change.direction:
        return change
    answer = await ctx.ask("Louder or quieter?", ["Louder", "Quieter"])
    change = parse_volume(answer or "")
    return change if change.level is not None or change.direction else None


@dataclass
class Intent:
    key: str
    description: str
    run: Callable[[Ctx], Awaitable[str]]
    triggers: list[str] = field(default_factory=list)     # regexes, matched case-insensitively
    risky: bool = False                                    # always confirm first
    named_only: bool = False                               # only when the app is named ("spotify volume up")
    spoken: bool = False                                   # read the summary aloud for voice requests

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
    claims: tuple[str, ...] = ()  # requests that mean this app even when it isn't named or open

    def claimed(self, text: str) -> bool:
        return any(re.search(p, text, re.I) for p in self.claims)

    def mentioned(self, text: str) -> bool:
        t = text.lower()
        return any(re.search(rf"\b{re.escape(n)}\b", t) for n in (self.name.lower(), *self.aliases))

    def strip_mention(self, text: str) -> str:
        """'search for X in chrome' -> 'search for X', so parameters don't swallow the app name."""
        names = "|".join(re.escape(n) for n in (self.name.lower(), *self.aliases))
        return re.sub(rf"\s+(?:in|on|using|with|from|via)\s+(?:the\s+)?(?:{names})(?:\s+app)?\b", "", text, flags=re.I).strip()
