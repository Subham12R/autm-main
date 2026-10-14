"""Rank on-screen elements for a request with no LLM.

Score = word/synonym overlap with the label (and, weaker, its context) + how well the element
kind fits the verb + context fit ("this email" -> the open message's toolbar) + (optional)
sentence-encoder cosine similarity (models/embedder.py). The gap between first and second tells the caller whether to
act directly or double-check (near-ties are where mistakes live).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np

SYNONYMS: dict[str, set[str]] = {
    "email": {"mail", "message"}, "mail": {"email", "message"}, "message": {"mail", "email"},
    "new": {"compose", "create"}, "compose": {"new"}, "create": {"new", "add"}, "add": {"new", "create", "plus"},
    "check": {"get", "fetch", "refresh"}, "draft": {"drafts"}, "drafts": {"draft"}, "trash": {"deleted", "bin"},
    "delete": {"trash", "remove"}, "remove": {"delete"}, "search": {"find", "look"}, "find": {"search"},
    "reply": {"respond", "answer"}, "subject": {"title"}, "sent": {"send"}, "send": {"sent"},
    "settings": {"preferences", "options"}, "preferences": {"settings"}, "close": {"dismiss"},
    "bold": {"strong"}, "back": {"previous"}, "next": {"forward"}, "play": {"resume"}, "pause": {"stop"},
    "home": {"start"}, "save": {"store"}, "favorite": {"favourite", "star", "like"}, "like": {"favorite", "heart"},
    "zip": {"postal", "postcode"}, "phone": {"mobile", "telephone"},
}
STOP = {"the", "a", "an", "to", "my", "this", "it", "me", "for", "of", "in", "on", "please", "go", "show",
        "open", "put", "start", "from", "cursor", "at", "what", "i", "can", "you", "and", "then", "that", "into",
        "click", "press", "tap", "select", "choose", "button", "is", "with", "turn", "make", "type"}
VERB_KIND = [  # first match wins
    (r"\b(open|show|select)\b.*\b(email|message|mail|file|item) (from|about|called|named)\b", "row"),
    (r"\b(type|put|enter|write|fill|cursor)\b", "field"),
    (r"\bsearch\b", "search"),
    (r"\b(go to|show|look at)\b", "row"),
    (r"\b(check|tick|enable|turn on)\b.*\bbox\b", "checkbox"),
    (r".", "button"),
]
# kinds that also satisfy a wanted kind
KIND_FITS: dict[str, set[str]] = {
    "row": {"row", "cell"}, "button": {"button", "menuitem", "link", "tab", "popup"}, "field": {"field", "search"},
    "search": {"search", "field"}, "checkbox": {"checkbox", "radio"}, "tab": {"tab", "radio", "button"},
    "menuitem": {"menuitem"}, "link": {"link", "button"}, "popup": {"popup"}, "radio": {"radio", "checkbox"},
}


@dataclass(frozen=True)
class Element:
    id: str
    kind: str            # button, field, search, row, cell, tab, menuitem, checkbox, radio, popup, link, slider, text
    label: str
    context: str = ""    # e.g. "Toolbar", "Sidebar", "Compose › Header", "Format › Font" (menus)
    role: str = ""
    value: str | None = None
    identifier: str | None = None
    actions: tuple[str, ...] = ()
    enabled: bool = True
    focused: bool = False
    checked: bool | None = None
    selected: bool | None = None
    shortcut: str | None = None

    def describe(self) -> str:
        """'button “Archive” in Toolbar' (used for questions and the decision log)."""
        kind = {"menuitem": "menu item"}.get(self.kind, self.kind)
        label = f"“{self.label}”" if self.label else "(no label)"
        return f"{kind} {label}" + (f" in {self.context}" if self.context else "")


@dataclass
class Ranking:
    order: list[int]     # element indexes, best first
    scores: list[float]
    evidence: list[float] | None = None   # per ranked element: word/context overlap + above-typical similarity

    @property
    def gap(self) -> float:
        return self.scores[0] - self.scores[1] if len(self.scores) > 1 else float("inf")

    def top(self, n: int) -> list[int]:
        return self.order[:n]


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def _stem(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def wanted_kind(request: str) -> str:
    r = request.lower()
    return next(kind for pattern, kind in VERB_KIND if re.search(pattern, r))


def target_words(request: str) -> set[str]:
    target = {_stem(w) for w in _words(request) if w not in STOP}
    return target | {_stem(s) for w in target for s in SYNONYMS.get(w, ())}


def embed_texts(request: str, elements: Sequence[Element]) -> list[str]:
    """What the encoder sees: the request, then one short string per element."""
    return [request] + [f"{e.kind} {e.label}" + (f" ({e.context})" if e.context else "") for e in elements]


def cosine(vectors: np.ndarray) -> np.ndarray:
    """Row 0 is the query; returns its cosine with every other row."""
    q, m = vectors[0], vectors[1:]
    return (m @ q) / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-9)


def rank(request: str, elements: Sequence[Element], embed: Callable[[list[str]], np.ndarray] | None = None,
         *, kind: str | None = None, similarity: Sequence[float] | None = None) -> Ranking:
    """`kind` pins the wanted element kind ("any": no preference; else guessed from the verb); `similarity` is a
    precomputed encoder cosine per element (else computed with `embed`, else 0)."""
    target = target_words(request)
    kind = kind or wanted_kind(request)
    fits_kinds = KIND_FITS.get(kind, {kind})
    low = request.lower()
    acts_on_current = bool(re.search(r"\b(this|it|current|open)\b", low))
    wants_menu = "menu" in low

    if similarity is not None:
        cos = np.asarray(similarity, dtype=float)
    elif embed is not None and elements:
        cos = cosine(embed(embed_texts(request, elements)))
    else:
        cos = np.zeros(len(elements))

    scores, evidence = [], []
    typical = float(np.median(cos)) if len(cos) else 0.0     # encoder cosines run high for anything
    for i, e in enumerate(elements):
        label_words = {_stem(w) for w in _words(e.label)}
        ctx_words = {_stem(w) for w in _words(e.context)}
        overlap = len(target & label_words) / max(1, len(target))
        ctx_overlap = len((target - label_words) & ctx_words) / max(1, len(target))
        exact = 0.4 if label_words and label_words <= target else 0.0          # the whole label was asked for
        if kind == "any":
            fits = 0.5 if e.kind != "text" else 0.0
        else:
            fits = 1.0 if e.kind == kind else (0.6 if e.kind in fits_kinds else 0.0)
        ctx = e.context.lower()
        if acts_on_current and "toolbar" in ctx and e.kind == "button":
            fits += 0.3                      # "archive this": the open item's toolbar
        if e.kind == "menuitem" and not wants_menu:
            fits -= 0.25                     # prefer what's on screen; menus are the fallback rung
        if not e.enabled:
            fits -= 0.5
        scores.append(2.0 * overlap + 0.6 * ctx_overlap + exact + 0.8 * fits + 1.0 * float(cos[i]))
        evidence.append(2.0 * overlap + 0.6 * ctx_overlap + exact + max(0.0, float(cos[i]) - typical))
    order = sorted(range(len(elements)), key=lambda i: -scores[i])
    return Ranking(order, [scores[i] for i in order], [evidence[i] for i in order])
