"""Grounded tool arguments: a value a model filled in has to come from somewhere real.

Kev picks the tool and Qwen fills its arguments when the request's own phrase didn't. A model can make
things up (an address, a name, a time nobody said), so every model-filled argument is checked against
where that kind of value may come from, its `source`:

  said    the request, or what was said or shown in the last few turns (fuzzy: a misheard name still
          counts when most of its letters are there)
  screen  the visible text of the window in front (or said)
  number  the request says a number (a digit or a number word); the model may convert units
  time    the request says a time or a day
  write   text the model composes (a message, a reply): only when the request asks for something to be
          written, sent, asked or said; otherwise it must be said
  any     a yes/no, an enum, anything the tool validates itself

What isn't grounded is dropped and, when the tool needs it, the notch asks for it. A call that was still
invalid after its retry never runs with no arguments: the valid, grounded part is kept, the rest asked.

Policy on top (`needs_card`): a model-picked tool that sends or deletes (risk external / destructive)
shows a confirm card with its exact arguments, unless the tool shows its own card with the final text;
`if_inferred` tools confirm whenever a model picked them.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from .spec import Param, Tool

SOURCES = ("said", "screen", "number", "time", "write", "any")

WRITE_PARAMS = {"text", "body", "contents", "message", "reply", "draft", "subject", "about", "topic", "tone",
                "audience"}
TIME_PARAMS = {"when", "day", "new_time", "time", "date"}
WRITING = re.compile(r"\b(?:write|draft|compose|reply|respond|answer|send|message|text|email|e-mail|mail|tell|"
                     r"ask|say|post|tweet|note|remind|summari[sz]e|describe|explain|thank|congratulate|invite|"
                     r"follow ?up|let (?:him|her|them|\w+) know)\b", re.I)
NUMBER = re.compile(r"\d|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|"
                    r"thirty|forty|fifty|sixty|hundred|half|quarter|double|max(?:imum)?|min(?:imum)?|full|"
                    r"an? (?:hour|minute|second|bit|little|lot))\b", re.I)
TIME = re.compile(r"\d|\b(?:today|tonight|tomorrow|yesterday|now|noon|midnight|morning|afternoon|evening|night|"
                  r"am|pm|next|this|last|week|weekend|month|year|mon|tue|wed|thu|fri|sat|sun|monday|tuesday|"
                  r"wednesday|thursday|friday|saturday|sunday|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|"
                  r"in an? (?:hour|minute)|later|soon|o'?clock)\b", re.I)
# the tools that show their own confirm card with the final text before they send or delete
SELF_CONFIRMING = {"whatsapp.message", "whatsapp.message_open", "slack.send", "mail.reply", "gmail.draft",
                   "notch.delete", "finder.empty_trash"}
_PLAIN = {"the", "a", "an", "to", "of", "and", "or", "for", "in", "on", "at", "my", "me", "is", "it", "this", "that",
          "with", "about", "from", "please", "your", "our"}


def source_of(p: Param) -> str:
    if getattr(p, "source", None):
        return p.source
    if p.type in ("integer", "number"):
        return "number"
    if p.type == "boolean" or p.enum:
        return "any"
    if p.name in WRITE_PARAMS:
        return "write"
    if p.name in TIME_PARAMS:
        return "time"
    return "said"


def _norm(s: str) -> str:
    """Lowercase words, spoken addresses written out ("dev at the rate subham dot me" -> dev@subham.me)."""
    s = s.lower()
    s = re.sub(r"\s+at\s+the\s+rate\s+(?:of\s+)?", "@", s)
    s = re.sub(r"(\w)\s+at\s+(\w+(?:\s+dot\s+\w+)+)", lambda m: m.group(1) + "@" + m.group(2), s)
    s = re.sub(r"\s+dot\s+(?=\w)", ".", s)
    return " ".join(re.findall(r"[\w@.+'-]+", s))


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"[\w@.+'-]+", s.lower()) if w not in _PLAIN and w not in ("http", "https", "www")]


def said_in(value: str, *texts: str) -> bool:
    """Most of the value's words are in one of the texts (each word exactly or nearly: a mishearing)."""
    v = _norm(str(value))
    if not v:
        return True
    words = _words(v)
    if not words:
        return True
    pool = " ".join(_norm(t) for t in texts if t)
    if v in pool or v.replace(" ", "") in pool.replace(" ", ""):
        return True
    if "@" in v or re.fullmatch(r"[+\d][\d ()-]{6,}", v):      # an address or a number is said exactly, or not at all
        return False
    have = set(_words(pool))
    have |= {part for w in have for part in _parts(w)}

    def hit(w: str) -> bool:      # the word, or its name part ("youtube.com" when "youtube" was said)
        return any(c in have or difflib.get_close_matches(c, have, n=1, cutoff=0.8) for c in [w, *_parts(w)])
    return sum(1 for w in words if hit(w)) / len(words) >= 0.6


_WEB_PARTS = {"www", "http", "https", "com", "org", "net", "io", "co", "in", "app", "dev", "html"}


def _parts(word: str) -> list[str]:
    return [p for p in re.split(r"[.@/:_-]+", word) if len(p) >= 3 and p not in _WEB_PARTS and p != word]


def grounded(p: Param, value: Any, request: str, history: str = "", screen: str = "") -> bool:
    src = source_of(p)
    if src == "any":
        return True
    if src == "number":
        return bool(NUMBER.search(request))
    if src == "time":
        return bool(TIME.search(request)) or said_in(str(value), request, history)
    if src == "write":
        return bool(WRITING.search(request)) or said_in(str(value), request, history, screen)
    if src == "screen":
        return said_in(str(value), request, history, screen)
    return said_in(str(value), request, history, screen)


def settle(t: Tool, raw: dict[str, Any], request: str, history: str = "", screen: str = "") -> tuple[dict, list[Param], dict[str, str]]:
    """(the valid, grounded arguments; required params still missing; why each dropped one was dropped).

    Each argument is validated on its own, so one bad value doesn't throw away the good ones."""
    kept: dict[str, Any] = {}
    dropped: dict[str, str] = {}
    by_name = {p.name: p for p in t.params}
    for k, v in (raw or {}).items():
        p = by_name.get(k)
        if p is None or v in (None, ""):
            continue
        try:
            value = t.validate({k: v}, require=False).get(k)
        except ValueError as e:
            dropped[k] = str(e)
            continue
        if value is None:
            continue
        if not grounded(p, value, request, history, screen):
            dropped[k] = f"not in what you said ({source_of(p)})"
            continue
        kept[k] = value
    missing = [p for p in t.params if p.required and p.name not in kept]
    return kept, missing, dropped


def needs_card(t: Tool, how: str) -> bool:
    """A confirm card before running: a model picked a tool that sends or deletes and doesn't show its own,
    or an `if_inferred` tool was picked by a model (the notch's own tools ask inside)."""
    if how == "rule":
        return t.confirm == "always"
    if t.confirm == "always":
        return True
    if t.confirm == "if_inferred" and t.domain != "notch":
        return True
    return t.risk in ("external", "destructive") and t.name not in SELF_CONFIRMING
