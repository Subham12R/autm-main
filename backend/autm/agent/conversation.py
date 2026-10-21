"""Short-term memory between requests, so follow-ups mean what you meant.

"turn up the volume" … "bit more"        -> the volume again, a bit more
"play Kill Chori on Spotify" … "play it"  -> play the search result that's on screen
anything … "do that again"                -> the same request again

Without this, "bit more" reached the clicker as "press bit more" and clicked a song whose row
said "More options for …". Follow-ups only count for a few minutes after the request they follow.
"""

from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass

FOLLOW_UP_S = 180.0

_MORE_LESS = re.compile(
    r"^(?:(?:no|yes|yeah|and|now)[,.]?\s+)?(?:(?:just|maybe)\s+)?(?:(?:a|an)\s+)?(?P<size>(?:little|tiny|wee)\s+)?"
    r"(?:bit|touch|tad|lot|little|notch)?\s*(?:(?:bit|lot)\s+)?"
    r"(?P<dir>more|less|higher|lower|louder|quieter|up|down|further|softer|full|max(?:imum)?)"
    r"(?:\s+(?:please|still|again|than that))?$", re.I)
_AGAIN = re.compile(r"^(?:do (?:it|that|this) again|again|repeat(?: (?:it|that))?|once more|one more time|same again)$", re.I)
_PLAY_IT = re.compile(r"^(?:play|start|put on)\s+(?:it|that|this|the (?:song|track|first one|top one|first result|top result)"
                      r"|(?:that|this) (?:song|track)|the first song)$", re.I)


@dataclass
class Last:
    text: str                      # the request as run (after cleaning)
    skill: str                     # routed skill: adapter, open_app, ui_action...
    adapter: str | None = None     # "Mac", "Spotify"...
    intent: str | None = None      # "volume", "search"...
    ok: bool = True
    at: float = 0.0


class Conversation:
    def __init__(self, clock=time.monotonic):
        self.last: Last | None = None
        self._clock = clock
        self._turns: deque[tuple[str, str, bool, float]] = deque(maxlen=6)   # (you said, what happened, ok, when)

    def note(self, said: str, result: str, ok: bool) -> None:
        """Every request and how it went, so the next one can lean on it ("just ask them about the MOU")."""
        self._turns.append((said, result, ok, self._clock()))

    def history(self, within: float = 600.0) -> list[tuple[str, str, bool]]:
        now = self._clock()
        return [(s, r, ok) for s, r, ok, at in self._turns if now - at <= within]

    def recently_active(self, within: float = FOLLOW_UP_S) -> bool:
        return bool(self._turns) and self._clock() - self._turns[-1][3] <= within

    def record(self, text: str, skill: str, adapter: str | None, intent: str | None, ok: bool) -> None:
        self.last = Last(text, skill, adapter, intent, ok, self._clock())

    def _recent(self) -> Last | None:
        if self.last and self._clock() - self.last.at <= FOLLOW_UP_S:
            return self.last
        return None

    def follow_up(self, text: str) -> str | None:
        """The request this follow-up stands for, or None if it isn't one."""
        last = self._recent()
        if last is None:
            return None
        t = text.strip().strip(".!?").strip()
        if _AGAIN.match(t):
            return last.text
        if last.intent == "volume" and (m := _MORE_LESS.match(t)):
            d = m["dir"].lower()
            where = "spotify " if last.adapter == "Spotify" else ""
            if d in ("full", "max", "maximum"):
                return f"{where}volume to max"
            up = d in ("more", "higher", "louder", "up", "further") and not (
                d == "further" and re.search(r"\b(?:down|lower|quieter|decrease|reduce)\b", last.text, re.I))
            size = " a bit" if m["size"] or re.search(r"\b(?:bit|touch|tad|little|notch)\b", t, re.I) else \
                " a lot" if re.search(r"\blot\b", t, re.I) else ""
            return f"turn {where}volume {'up' if up else 'down'}{size}"
        if last.adapter == "Spotify" and last.intent in ("search", "play_result") and _PLAY_IT.match(t):
            return "play the top search result on spotify"
        return None
