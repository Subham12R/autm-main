"""One task at a time; later requests wait their turn. Two kinds don't wait: a stop phrase cancels,
and a quick command (quit/close/hide an app, pause the music) cancels the running task and runs now,
because saying one mid-task almost always means the running task went the wrong way."""

from __future__ import annotations

import asyncio
import logging
import re
from collections import deque
from typing import Awaitable, Callable

log = logging.getLogger("autm.queue")

LIMIT = 5
STOP = {"stop", "cancel", "never mind", "nevermind", "stop it", "stop that", "cancel that", "abort", "hold on"}
STOP_ALL = {"stop everything", "cancel everything", "stop all", "cancel all", "clear the queue"}


# how the wake word comes back from speech ("Autm" is often heard as "autumn" or "Adam")
_WAKE = r"(?:autm|autumn|atom|adam|auto)"
_LEAD = re.compile(rf"^(?:(?:hey|ok|okay)\s+\w+|{_WAKE})[,.!]?\s+")
_QUICK = re.compile(r"^(?:quit|close|hide|force quit|pause|stop|mute)\s+(?!all\b|everything\b|it\b|that\b)"
                    r"(?:the\s+|my\s+)?[\w.' ]{2,40}$")


def _plain(text: str) -> str:
    t = text.strip().lower()
    t = _LEAD.sub("", t)
    t = re.sub(r"[^\w\s'.]", "", t).strip(" .")
    return re.sub(r"\s+(?:please|now)$", "", re.sub(r"^please\s+", "", t))


def is_quick(text: str) -> bool:
    """A one-step command that should never wait behind a long task: "quit Cursor and Discord",
    "stop the music", "close Safari". Not "close this tab and send the report" (that's a task)."""
    t = _plain(text)
    return bool(_QUICK.match(t)) and len(t.split()) <= 7 and " then " not in t


def stop_kind(text: str) -> str | None:
    """'current', 'all', or None if this isn't a stop request."""
    t = _plain(text)
    if t in STOP_ALL:
        return "all"
    if t in STOP:
        return "current"
    return None


class TaskQueue:
    def __init__(self, run: Callable[[str, str], Awaitable[None]],
                 notify: Callable[[str, int], Awaitable[None]], limit: int = LIMIT):
        self._run = run                 # (text, source) -> runs one task to completion
        self._notify = notify           # (label, position) -> tell the app it's waiting
        self.limit = limit
        self.pending: deque[tuple[str, str]] = deque()
        self.current: asyncio.Task | None = None

    @property
    def busy(self) -> bool:
        return self.current is not None and not self.current.done()

    def submit(self, text: str, source: str = "text") -> str:
        """Returns what happened: started, queued, full, or stopped (for stop phrases)."""
        if kind := stop_kind(text):
            self.cancel(all=kind == "all")
            return "stopped"
        if not self.busy:
            self._start(text, source)
            return "started"
        if is_quick(text):
            log.info("quick command %r replaces the running task", text)
            self.pending.appendleft((text, source))
            self.current.cancel()                          # _run_then_next starts it next
            return "preempted"
        if len(self.pending) >= self.limit:
            log.info("queue full, dropping %r", text)
            return "full"
        self.pending.append((text, source))
        asyncio.create_task(self._notify(text[:60], len(self.pending)))
        log.info("queued %r at position %d", text, len(self.pending))
        return "queued"

    def cancel(self, all: bool = False) -> None:
        if all:
            self.pending.clear()
        if self.busy:
            self.current.cancel()

    def _start(self, text: str, source: str) -> None:
        self.current = asyncio.create_task(self._run_then_next(text, source))

    async def _run_then_next(self, text: str, source: str) -> None:
        try:
            await self._run(text, source)
        finally:
            if self.pending:
                nxt, src = self.pending.popleft()
                self._start(nxt, src)
