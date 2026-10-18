"""The general assistant: what happens when no exact phrase covers a request.

Before, a request the rules didn't know fell to a yes/no guess per skill, or was dropped as
"conversation", so "write a follow up about the email on my screen" or "just ask them about the
MOU" did nothing useful. Now the writing model (your Claude/ChatGPT/Gemini sign-in or API key) gets
the request together with what was just said and done and what's on screen, and chooses one move:

  - a tool, with its arguments filled from all of that (an email's address and text, a Slack
    channel, a timer's length)
  - doing it on screen, click by click (Autopilot), when no tool does it
  - opening an app or website
  - just answering out loud

The fast paths before it (exact phrases, connected apps, Clef's confident picks) still handle plain
commands in well under a second; this is the slower, smarter lane, like Clicky's agent.
"""

from __future__ import annotations

import time
from typing import Any

from .. import guard
from ..protocol import AXNode, Tree
from ..tools.spec import Param, Tool

MAX_SCREEN_CHARS = 1800


async def _never(_ctx) -> str:     # the assistant's own moves are handled by the loop, never run
    raise RuntimeError("not a runnable tool")


SAY = Tool("assistant.say", "say something back: answer the question, or explain what's needed, when no "
           "action fits or the request is just talk", _never,
           [Param("text", description="what to say, one or two short spoken sentences", required=True)])
ON_SCREEN = Tool("assistant.on_screen", "do it on screen, clicking and typing in an app or website, when no "
                 "other tool does it (booking, ordering, filling a page, anything inside an app)", _never,
                 [Param("goal", description="the whole goal in plain words, with every name, address and text "
                                            "it needs", required=True)])
OPEN = Tool("assistant.open", "open an app or a website", _never,
            [Param("name", description="the app's name, or the website's address", required=True)])
OWN = [SAY, ON_SCREEN, OPEN]

RULES = (
    "You are Autm, a voice assistant on the user's Mac. The request was spoken, so the transcript "
    "may mishear names (\"Jedi Kolkata\" may be \"GDG Kolkata\"); read it with the recent "
    "conversation and the screen. Pick exactly ONE tool call that does what the user wants now. "
    "Fill arguments from the request, the recent conversation and the screen: if they asked "
    "earlier for an email and now say \"just ask them about the MOU\", that's the same email. "
    "Write any message text yourself in the user's voice, short and natural. Spoken addresses "
    "become real ones (\"dev at the rate subham dot me\" -> dev@subham.me). Prefer a specific tool "
    "over doing it on screen. Use assistant_say to answer questions or when the request is only "
    "talk. Never invent an email address."
)


def screen_text(tree: Tree | None, limit: int = MAX_SCREEN_CHARS) -> str:
    """The readable text of the window in front (titles, values), secrets masked."""
    if tree is None:
        return ""
    seen: set[str] = set()
    out: list[str] = []
    size = 0

    def walk(n: AXNode) -> None:
        nonlocal size
        if size >= limit:
            return
        for t in (n.title, n.label, n.value):
            t = " ".join(str(t or "").split())
            if len(t) >= 2 and t not in seen:
                seen.add(t)
                out.append(t[:300])
                size += len(t[:300]) + 1
        for c in n.children or []:
            walk(c)
    for n in tree.nodes:
        walk(n)
    return guard.redact("\n".join(out))[:limit]


def context(history: list[tuple[str, str, bool]], app: str | None, screen: str) -> str:
    lines = [RULES, f"Now: {time.strftime('%A %d %B %Y, %H:%M')}."]
    if history:
        lines.append("Recent conversation (oldest first):")
        lines += [f"- User said: {s!r} -> {'done' if ok else 'did not work'}: {r[:160]}" for s, r, ok in history[-4:]]
    if app:
        lines.append(f"App in front: {app}")
    if screen:
        lines.append(f"On screen:\n<screen>\n{screen}\n</screen>")
    return "\n".join(lines)


async def toolset(decider: Any, task: str, tools: list[Tool], k: int = 14) -> list[Tool]:
    """The tools closest to the request (the encoder's shortlist), plus the assistant's own moves."""
    from ..tools import select

    pool = await select.shortlist(decider, task, tools, k)
    return list(pool) + OWN
