"""Ranked elements -> the one to use.

- Clear winner (gap >= GAP): act on it directly (~0 ms beyond the ranking).
- Near-tie: Clef answers one yes/no per top candidate, batched: "Using <element in context>
  does: <step>". The best answer wins if it's >= YES and clearly ahead of the runner-up.
- Still unclear: ask the user "which one?" with the top options as chips (voice or click).
  Their answer goes to the decision log. Gemma never re-ranks clicks.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Sequence

from .matcher import Element, Ranking
from .. import prompts

GAP = 0.15             # score gap that counts as a clear winner
YES = 0.60             # Clef yes/no needed to accept a near-tie candidate
YES_MARGIN = 0.10      # ...and this far ahead of the next one
EVIDENCE = 0.20        # the top element must share words with the step (or stand out to the encoder)
TOP_N = 3
CHIPS = 3


@dataclass
class Choice:
    element: Element | None
    how: str                         # direct | decider | user | none
    confidence: float
    options: list[Element] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    yes: list[float] = field(default_factory=list)
    ms: float = 0.0

    @property
    def corrected(self) -> bool:
        """The user picked something other than our top candidate."""
        return self.how == "user" and bool(self.options) and self.element is not None and self.element != self.options[0]


def statement(step: str, e: Element) -> str:
    return prompts.decider_element_does(step, e.describe())


def _match_answer(answer: str, options: Sequence[Element]) -> Element | None:
    """Map a spoken/clicked answer back to an option: exact chip, ordinal, or best word overlap."""
    a = answer.strip().lower()
    if not a:
        return None
    for e in options:
        if a in (e.describe().lower(), e.label.lower()):
            return e
    ordinals = {"first": 0, "1": 0, "one": 0, "second": 1, "2": 1, "two": 1, "third": 2, "3": 2, "three": 2,
                "top": 0, "last": len(options) - 1}
    for w in re.findall(r"[a-z0-9]+", a):
        if w in ordinals and ordinals[w] < len(options):
            return options[ordinals[w]]
    words = set(re.findall(r"[a-z0-9]+", a))
    best, best_n = None, 0
    for e in options:
        n = len(words & set(re.findall(r"[a-z0-9]+", e.describe().lower())))
        if n > best_n:
            best, best_n = e, n
    return best


async def decide(step: str, elements: Sequence[Element], ranking: Ranking, *,
                 yes_no: Callable[[dict, list[str]], Awaitable[list[float]]] | None = None,
                 ask: Callable[[str, list[str] | None], Awaitable[str]] | None = None,
                 state: dict[str, Any] | None = None, gap: float = GAP) -> Choice:
    t = time.perf_counter()
    if not ranking.order:
        return Choice(None, "none", 0.0)
    top = ranking.top(TOP_N)
    options = [elements[i] for i in top]
    scores = ranking.scores[: len(top)]

    def done(c: Choice) -> Choice:
        c.ms = (time.perf_counter() - t) * 1000
        return c

    if ranking.evidence is not None and ranking.evidence[0] < EVIDENCE:
        options, scores = [], []                   # only the element kind fits: nothing really matches
    elif ranking.gap >= gap:
        return done(Choice(options[0], "direct", min(1.0, 0.6 + ranking.gap), options, scores))

    yes: list[float] = []
    if options and yes_no is not None:
        yes = await yes_no(state or {"step": step}, [statement(step, e) for e in options])
        order = sorted(range(len(yes)), key=lambda i: -yes[i])
        best, runner = order[0], (order[1] if len(order) > 1 else None)
        if yes[best] >= YES and (runner is None or yes[best] - yes[runner] >= YES_MARGIN):
            return done(Choice(options[best], "decider", yes[best], options, scores, yes))

    if ask is not None:
        chips = options[:CHIPS]
        question = f"Which one should I use to {step}?" if chips else f"I can't find what to use to {step}. What's it called?"
        answer = await ask(question[:80], [e.describe() for e in chips] or None)
        if picked := _match_answer(answer, chips):
            return done(Choice(picked, "user", 1.0, options, scores, yes))
        if answer.strip():
            # a name we don't have as a chip: look it up among everything on screen
            for e in elements:
                if e.label and e.label.lower() == answer.strip().lower():
                    return done(Choice(e, "user", 1.0, options, scores, yes))
    return done(Choice(None, "none", 0.0, options, scores, yes))
