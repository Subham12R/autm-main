"""The actor's only way to Gemma: text that doesn't exist yet.

Laya and the matcher decide where text goes and when; this module only supplies the string.
Kinds: compose (a reply, a note), query (a search), rewrite, value (a field the request didn't
give a value for). Every call is counted, so tests and the benchmark can assert that
non-writing tasks make zero Gemma calls.
"""

from __future__ import annotations

import logging
from typing import Any

from .. import prompts

log = logging.getLogger("autm.text_need")


class TextNeed:
    def __init__(self, gemma: Any):
        self._gemma = gemma
        self.calls = 0

    def prewarm(self) -> None:
        self._gemma.prewarm()

    @property
    def loaded(self) -> bool:
        return bool(getattr(self._gemma, "loaded", False))

    async def compose(self, task: str, where: str | None = None) -> str:
        """New words for `task`, to be typed into `where` (e.g. 'field “Message body”')."""
        self.calls += 1
        return (await self._gemma.compose(task, where)).strip()

    async def query(self, task: str) -> str:
        """A search query when the request describes what to find but doesn't quote it."""
        self.calls += 1
        return (await self._gemma.compose(f"Write only a short search query (a few words) for: {task}")).strip()

    async def value(self, task: str, label: str) -> str | None:
        """A value for a field the request implies but doesn't state. None if Gemma has nothing."""
        self.calls += 1
        d = await self._gemma.generate_json("fill", f"Request: {task}\n\nFields:\n{prompts.form(f'v: {label}')}",
                                            max_tokens=60)
        v = str(d.get("v") or "").strip()
        return v or None
