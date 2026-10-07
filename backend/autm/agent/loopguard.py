"""Loop detection for anything that acts turn by turn (Autopilot, the Dock, the browser tool).

What the logs showed (Settings › … › logs/autm.log, Oct 2026): Autopilot opened the same Amazon URL 8
times in a row, clicked "Add to cart" (box 60 / 64) 13 times, clicked box 1 six times after "the
previous action failed". The old check only counted *consecutive identical* actions on an *unchanged*
screen, so a page that re-rendered (a spinner, an ad) or a renumbered box reset it every turn.

Here an action is compared by what it does (verb + the label it touched / the URL / the text), not by
box number, over a window of recent turns, and the screen by a coarse fingerprint:

  replan  the same action 3 times in the window, or the same action on the same screen twice:
          tell the planner to do something different
  abort   the same action 5 times, the same action on the same screen 3 times, or the screen
          cycling between the same two states 3 times: stop, with a reason a person can read
"""

from __future__ import annotations

import hashlib
from collections import Counter, deque
from dataclasses import dataclass

WINDOW = 10
REPLAN_SAME = 3
ABORT_SAME = 5
REPLAN_SAME_SCREEN = 2
ABORT_SAME_SCREEN = 3
ABORT_CYCLES = 3


@dataclass
class Verdict:
    kind: str                  # ok | replan | abort
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.kind == "ok"


def screen_key(fingerprint: bytes | str | None, levels: int = 16) -> str:
    """A coarse hash of a tiny grey screenshot (or any observation text): small flicker doesn't count."""
    if fingerprint is None:
        return ""
    data = fingerprint.encode() if isinstance(fingerprint, str) else bytes(b * levels // 256 for b in fingerprint)
    return hashlib.sha1(data).hexdigest()[:12]


def action_key(verb: str, target: str = "", detail: str = "") -> str:
    norm = lambda s: " ".join(str(s or "").lower().split())[:80]
    return f"{norm(verb)}|{norm(target)}|{norm(detail)}"


class LoopGuard:
    def __init__(self, window: int = WINDOW):
        self.actions: deque[str] = deque(maxlen=window)
        self.pairs: deque[tuple[str, str]] = deque(maxlen=window)
        self.screens: deque[str] = deque(maxlen=window * 2)
        self.replans = 0

    def record(self, action: str, screen_before: str, describe: str = "", progressive: bool = False) -> Verdict:
        """Call once per turn with the action taken and the screen it was taken on. `progressive`
        actions (scrolling a long page) are only a loop when the screen doesn't move."""
        self.actions.append(action)
        self.pairs.append((action, screen_before))
        if screen_before and (not self.screens or self.screens[-1] != screen_before):
            self.screens.append(screen_before)
        what = describe or action.split("|")[0] + (f" “{action.split('|')[1]}”" if action.split("|")[1] else "")
        same = 0 if progressive else Counter(self.actions)[action]
        same_screen = Counter(self.pairs)[(action, screen_before)] if screen_before else 0
        if same >= ABORT_SAME:
            return Verdict("abort", f"I got stuck: I tried to {what} {same} times and it didn't get anywhere, so I stopped")
        if same_screen >= ABORT_SAME_SCREEN:
            return Verdict("abort", f"I got stuck: I kept trying to {what} on the same screen and nothing changed, so I stopped")
        if self._cycles() >= ABORT_CYCLES:
            return Verdict("abort", "I got stuck going back and forth between the same two screens, so I stopped")
        if same >= REPLAN_SAME or same_screen >= REPLAN_SAME_SCREEN:
            self.replans += 1
            return Verdict("replan", f"You already tried to {what} {same} times without getting closer. "
                                     "Do something different, or fail if it can't be done.")
        return Verdict("ok")

    def _cycles(self) -> int:
        """A-B-A-B...: how many times the last two distinct screens have alternated."""
        s = list(self.screens)
        if len(s) < 4:
            return 0
        a, b = s[-2], s[-1]
        if a == b:
            return 0
        n = 0
        for i in range(len(s) - 1, 0, -2):
            if s[i] == b and s[i - 1] == a:
                n += 1
            else:
                break
        return n
