"""Browser Autopilot: web goals through Playwright, read as text, decided one action at a time.

Routing (agent/loop.py): a goal on a website (a URL, a site Autopilot knows, "in the browser") comes here;
a goal in a native app stays with the accessibility tree; when neither is enough, the screenshot Autopilot
(Gemma's eyes) takes over. Each turn: the AI aria snapshot -> the writer picks one action by ref ->
browser.act (risky clicks and submits ask you) -> LoopGuard (agent/loopguard.py, shared with Autopilot)
checks for repeats. A screenshot goes to the eyes only when the snapshot is ambiguous: the action named a
ref whose name several elements share.
"""

from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path
from typing import Any, Awaitable, Callable

from .. import guard, prompts
from ..browser import Browser, BrowserError, elements
from ..models.writer import parse_json
from .autopilot import Finished
from .loopguard import LoopGuard, action_key, screen_key

log = logging.getLogger("autm.browser_pilot")

MAX_ACTIONS = 30
_URL = re.compile(r"\bhttps?://\S+|\b[\w-]+\.(?:com|in|org|net|io|ai|dev|app|co)\b", re.I)


def wants(task: str) -> bool:
    """A goal for the browser: a URL or site in it, or "in the browser"."""
    from .autopilot import _SITES
    return bool(_URL.search(task) or re.search(rf"\b(?:{_SITES})\b|\b(?:browser|website|web page|webpage|site)\b",
                                               task, re.I))


MIN_REFS = 3                 # fewer usable elements than this: the page is a canvas or an image; use the eyes


class NotEnough(Exception):
    """The snapshot shows too little to act on (canvas apps, images of text): Gemma's eyes instead."""


class BrowserPilot:
    def __init__(self, browser: Browser, writer: Any, seer: Any = None,
                 progress: Callable[[str], Awaitable[None]] | None = None, max_actions: int = MAX_ACTIONS):
        self.browser, self.writer, self.seer = browser, writer, seer
        self.progress = progress
        self.max_actions = max_actions
        self.history: list[str] = []

    async def run(self, goal: str) -> str:
        loops = LoopGuard()
        note = ""
        for i in range(self.max_actions):
            snap = await self.browser.snapshot()
            if i == 0 and len(elements(snap)) < MIN_REFS and "about:blank" not in snap:
                raise NotEnough(f"only {len(elements(snap))} usable things on the page")
            d = await self.decide(goal, snap, note)
            a = d.get("action")
            if a == "done":
                return str(d.get("summary") or "Done")[:200]
            if a in ("fail", "stop"):
                raise Finished(False, str(d.get("reason") or "I couldn't do that")[:200])
            step = str(d.get("step") or a)[:60]
            if self.progress:
                await self.progress(step)
            ref = str(d.get("ref") or "")
            target = next((e.name for e in elements(snap) if e.ref == ref), "")
            try:
                did = await self.browser.act(d, given=goal)
            except BrowserError as e:
                if str(e) == "you said no":
                    raise Finished(False, "Okay, I stopped before that")
                did = f"{a} → failed: {e}"
            except Exception as e:                          # Playwright: timeouts, detached elements
                did = f"{a} → failed: {type(e).__name__}: {str(e).splitlines()[0][:80]}"
            log.info("browser %d: %s | %s", i + 1, guard.redact(did)[:160], guard.redact(str(d.get("thought", "")))[:100])
            self.history.append(did)
            verdict = loops.record(action_key(str(a), target or str(d.get("url") or d.get("key") or ""),
                                              str(d.get("text") or d.get("direction") or "")),
                                   screen_key(_page_key(snap)), step.lower(), progressive=a == "scroll")
            if verdict.kind == "abort":
                raise Finished(False, verdict.reason)
            note = verdict.reason if verdict.kind == "replan" else ""
        raise Finished(False, "That needed more steps than I'm allowed, so I stopped")

    async def decide(self, goal: str, snap: str, note: str) -> dict:
        history = "\n".join(f"{i}. {h}" for i, h in enumerate(self.history[-12:], 1))
        text = prompts.browser(goal, snap, history, note)
        for attempt in range(2):
            raw = await self._ask(text if attempt == 0 else text + "\nReply with the JSON object only.", snap)
            try:
                d = parse_json(raw)
            except ValueError:
                continue
            if isinstance(d.get("action"), dict):
                d = {**d, **d["action"]}
            if d.get("action"):
                d["action"] = str(d["action"]).strip().lower()
                if (m := re.fullmatch(r"(click|type|select|read|extract)\s+(e\d+)", d["action"])):   # "click e12"
                    d["action"], d["ref"] = m.group(1), m.group(2)
                return d
        raise Finished(False, "I couldn't work out the next step")

    async def _ask(self, text: str, snap: str) -> str:
        g = await self.writer.generate("browser", f"{prompts.BROWSER_RULES}\n\n{text}", 320)
        reply = g.text
        try:
            d = parse_json(reply)
        except ValueError:
            return reply
        ref = str(d.get("ref") or "")
        name = next((e.name for e in elements(snap) if e.ref == ref), "")
        # ambiguous: several things share the name it picked -> look at the page once
        if name and self.seer is not None and hasattr(self.seer, "see") and await self.browser.ambiguous(name):
            shot = Path(tempfile.mkdtemp()) / "page.png"
            await self.browser.screenshot(shot)
            try:
                return await self.seer.see(str(shot), prompts.BROWSER_RULES, text, max_tokens=320)
            finally:
                shot.unlink(missing_ok=True)
        return reply


def _page_key(snap: str) -> str:
    """What the page is, ignoring refs (they're renumbered on every snapshot)."""
    return REF_RE.sub("", snap)


REF_RE = re.compile(r"\s*\[ref=e\d+\]")
