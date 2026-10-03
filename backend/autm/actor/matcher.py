"""Rank on-screen elements for a request with no LLM.

Score = word/synonym overlap with the label and its context + how well the element kind fits
the verb + (optional) Laya-encoder similarity. The gap between first and second tells the
caller whether to act directly or double-check (near-ties are where mistakes live).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np

SYNONYMS: dict[str, set[str]] = {
    "email": {"mail", "message"}, "mail": {"email", "message"}, "message": {"mail", "email"},
    "new": {"compose", "create"}, "compose": {"new"}, "check": {"get", "fetch", "refresh"},
    "draft": {"drafts"}, "drafts": {"draft"}, "trash": {"deleted", "bin"}, "delete": {"trash", "remove"},
    "search": {"find", "look"}, "find": {"search"}, "reply": {"respond", "answer"}, "subject": {"title"},
    "sent": {"send"}, "settings": {"preferences", "options"}, "close": {"dismiss"},
}
STOP = {"the", "a", "an", "to", "my", "this", "it", "me", "for", "of", "in", "on", "please", "go", "show",
        "open", "put", "start", "from", "cursor", "at", "what", "i", "can", "you"}
VERB_KIND = [  # first match wins
    (r"\b(open|show|select)\b.*\b(email|message|mail|file|item) (from|about|called|named)\b", "row"),
    (r"\b(type|put|enter|write|fill|cursor)\b", "field"),
    (r"\bsearch\b", "search"),
    (r"\b(go to|show|look at)\b", "row"),
    (r"\b(check|tick|enable|turn on)\b.*\bbox\b", "checkbox"),
    (r".", "button"),
]


@dataclass(frozen=True)
class Element:
    id: str
    kind: str            # button, field, search, row, tab, menuitem, checkbox, ...
    label: str
    context: str = ""    # e.g. "message toolbar", "sidebar"


@dataclass
class Ranking:
    order: list[int]     # element indexes, best first
    scores: list[float]

    @property
    def gap(self) -> float:
        return self.scores[0] - self.scores[1] if len(self.scores) > 1 else float("inf")


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def wanted_kind(request: str) -> str:
    r = request.lower()
    return next(kind for pattern, kind in VERB_KIND if re.search(pattern, r))


def rank(request: str, elements: Sequence[Element],
         embed: Callable[[list[str]], np.ndarray] | None = None) -> Ranking:
    target = {w for w in _words(request) if w not in STOP}
    target |= {s for w in target for s in SYNONYMS.get(w, ())}
    kind = wanted_kind(request)
    acts_on_current = bool(re.search(r"\b(this|it)\b", request.lower()))

    cos = np.zeros(len(elements))
    if embed is not None and elements:
        vecs = embed([request] + [f"{e.kind} {e.label}" for e in elements])
        q, m = vecs[0], vecs[1:]
        cos = (m @ q) / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-9)

    scores = []
    for i, e in enumerate(elements):
        label_words = set(_words(e.label))
        overlap = len(target & label_words) / max(1, len(target))
        fits = 1.0 if e.kind == kind or (kind == "row" and e.kind in ("cell", "row")) else 0.0
        if acts_on_current and "toolbar" in e.context.lower() and e.kind == "button":
            fits += 0.3                      # "archive this": the open item's toolbar
        scores.append(2.0 * overlap + 0.8 * fits + 1.0 * float(cos[i]))
    order = sorted(range(len(elements)), key=lambda i: -scores[i])
    return Ranking(order, [scores[i] for i in order])
