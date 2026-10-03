"""Rules that turn a request into what the actor needs: verb, target words, typed values, app,
and a short plan of steps. No model: ~0.1 ms.

"archive the email from Sam"        -> select row [sam] ; press [archive]
"search for flights to Rome"        -> type "flights to Rome" into search ; key return
"type 'hello' in the subject"       -> type "hello" into field [subject]
"turn on dark mode"                 -> check [dark mode]
"make the text bold"                -> press [bold]          (menus are ranked too: Format › Font › Bold)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import forms

# verb words -> normalized verb
VERBS: dict[str, str] = {
    "click": "press", "press": "press", "tap": "press", "hit": "press", "push": "press",
    "open": "open", "show": "open", "go to": "open", "view": "open", "look at": "open",
    "select": "select", "choose": "select", "pick": "select", "highlight": "select",
    "type": "type", "enter": "type", "put": "type", "write": "type", "fill": "fill",
    "search": "search", "find": "search", "look for": "search", "look up": "search",
    "check": "check", "tick": "check", "enable": "check", "turn on": "check", "switch on": "check",
    "uncheck": "uncheck", "untick": "uncheck", "disable": "uncheck", "turn off": "uncheck", "switch off": "uncheck",
    "toggle": "toggle", "expand": "expand", "collapse": "collapse", "scroll": "scroll",
    "close": "press", "archive": "press", "delete": "press", "reply": "press", "forward": "press", "send": "press",
    "flag": "press", "save": "press", "print": "press", "refresh": "press", "reload": "press", "play": "press",
    "pause": "press", "skip": "press", "like": "press", "share": "press", "copy": "press", "paste": "press",
    "undo": "press", "redo": "press", "move": "press", "mark": "press", "bold": "press", "italic": "press",
    "underline": "press", "zoom": "press", "minimize": "press", "download": "press", "upload": "press",
    "sign in": "press", "log in": "press", "submit": "press", "next": "press", "back": "press", "cancel": "press",
    "make": "press", "add": "press", "create": "press", "new": "press", "compose": "press",
}
# verbs whose own word is the button to press ("archive", "reply"...)
SELF_NAMED = {"archive", "delete", "reply", "forward", "send", "flag", "save", "print", "refresh", "reload",
              "play", "pause", "skip", "like", "share", "copy", "paste", "undo", "redo", "bold", "italic",
              "underline", "zoom", "minimize", "download", "upload", "submit", "cancel", "close", "next", "back",
              "compose", "sign in", "log in"}
# the item an action applies to: "the email from Sam", "the file called notes"
_ITEM = re.compile(r"\b(?:the\s+|my\s+|that\s+)?(?:(?:latest|last|first|newest|top)\s+)?"
                   r"(?P<noun>email|mail|message|file|folder|item|note|song|track|playlist|chat|conversation|"
                   r"thread|document|doc|event|task|contact|photo|row|tab|page)s?\s+"
                   r"(?P<rel>from|by|about|called|named|titled|with|to|in)\s+(?P<what>.+?)\s*$", re.I)
_THEN = re.compile(r"\s*(?:,\s*)?\b(?:and\s+then|then|after\s+that|and\s+(?=(?:click|press|open|select|type|"
                   r"search|archive|delete|reply|send|check|choose)\b))\s*", re.I)
_KEYISH = re.compile(r"^(?:(?:cmd|command|ctrl|control|opt|option|alt|shift|fn|⌘|⇧|⌥|⌃)\s*[+-]?\s*)*"
                     r"(?:return|enter|escape|esc|tab|space|delete|backspace|up|down|left|right|home|end|"
                     r"page up|page down|f\d{1,2}|[a-z0-9])(?:\s+key)?$", re.I)
_QUOTED = re.compile(r"[\"“‘'](.+?)[\"”’']")
_INTO = re.compile(r"^(?P<verb>type|enter|put|write)\s+(?P<text>.+?)\s+(?:in|into|on|in the|into the)\s+"
                   r"(?:the\s+)?(?P<target>[\w\s'\"“”.-]+?)(?:\s+(?:field|box|bar))?\s*$", re.I)
_SEARCH = re.compile(r"^(?:search|look)\s+(?:(?:for|up)\s+)?(?P<q>.+?)(?:\s+(?:in|on)\s+(?:the\s+)?(?P<where>[\w\s]+?))?\s*$",
                     re.I)
_APP = re.compile(r"\s+(?:in|on|using)\s+(?:the\s+)?(?P<app>[A-Z][\w.]*(?:\s+[A-Z][\w.]*)?)(?:\s+app)?\s*$")
_OPENS_COMPOSER = re.compile(r"^(?:a\s+|an\s+)?(?:short\s+|quick\s+|new\s+)?(?P<what>reply all|reply|response|email|"
                             r"e-mail|mail|message)\b", re.I)
STOP = {"the", "a", "an", "to", "my", "this", "that", "it", "me", "for", "of", "on", "please", "can", "you", "i",
        "button", "now", "just", "and", "some", "your", "its"}
DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|"
                  r"oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?|\d{1,2}(?:st|nd|rd|th)?\s+"
                  r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*(?:\s+\d{4})?|today|tomorrow|"
                  r"yesterday|next (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", re.I)
NUMBER = re.compile(r"(?<![\w@.+-])\d+(?:\.\d+)?(?![\w@])")


@dataclass
class Step:
    verb: str                          # press, open, select, type, search, check, uncheck, toggle, expand, key, ...
    target: str                        # words naming the element ("archive", "sam", "subject")
    text: str | None = None            # what to type, when known
    kind: str | None = None            # element kind wanted, if the step pins it
    combo: str | None = None           # for key steps
    needs_text: bool = False           # text must be written (Gemma via text_need)
    implied: bool = False              # no verb was said ("bit more"): only act on an exact label

    def describe(self) -> str:
        if self.verb == "key":
            return f"press {self.combo}"
        if self.verb == "type":
            what = f'"{self.text}"' if self.text else "text"
            return f"type {what} into {self.target}".strip()
        return f"{self.verb} {self.target}".strip()


@dataclass
class Intent:
    text: str
    verb: str
    target_words: list[str]
    values: dict[str, str] = field(default_factory=dict)
    app: str | None = None
    quoted: str | None = None
    steps: list[Step] = field(default_factory=list)


def words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", s.lower()) if w not in STOP]


def _verb_at_start(text: str) -> tuple[str | None, str, str]:
    """(normalized verb, the verb word(s), rest) for the longest verb phrase that starts `text`."""
    t = text.strip()
    low = t.lower()
    for phrase in sorted(VERBS, key=len, reverse=True):
        if low == phrase or low.startswith(phrase + " "):
            return VERBS[phrase], phrase, t[len(phrase):].strip()
    return None, "", t


def values(text: str) -> dict[str, str]:
    """Typed entities: quoted text, email, phone, url, name, date, number (+ the form extractor's)."""
    v = forms.extract(text)
    if m := _QUOTED.search(text):
        v["quoted"] = m.group(1)
    if m := DATE.search(text):
        v["date"] = m.group(0)
    if "phone" not in v:
        nums = [n for n in NUMBER.findall(text) if not (v.get("date") and n in v["date"])]
        if nums:
            v["number"] = nums[0]
    return v


def _clean_target(s: str) -> str:
    s = s.strip().strip("\"“”‘’'").strip()                 # click “New Chat” -> New Chat
    s = re.sub(r"^(?:on|at|the|a|an|my)\s+", "", s, flags=re.I)
    s = re.sub(r"\s+(?:button|link|tab|menu|option|item|checkbox|box|toggle|switch|field)$", "", s, flags=re.I)
    return s.strip(" .!?")


def _kind_hint(s: str) -> str | None:
    low = s.lower()
    for word, kind in (("tab", "tab"), ("checkbox", "checkbox"), ("check box", "checkbox"), ("link", "link"),
                       ("menu", "menuitem"), ("field", "field"), ("box", "field"), ("button", "button"),
                       ("toggle", "checkbox"), ("switch", "checkbox"), ("dropdown", "popup"), ("pop-up", "popup")):
        if re.search(rf"\b{word}\b", low):
            return kind
    return None


def plan_clause(clause: str) -> list[Step]:
    c = clause.strip(" .!?")
    if not c:
        return []
    if m := _INTO.match(c):
        text = m["text"]
        if re.fullmatch(r"(?:the\s+|my\s+)?cursor", text.strip(), re.I):     # "put the cursor in the subject"
            return [Step("focus", _clean_target(m["target"]), kind="field")]
        q = _QUOTED.fullmatch(text.strip())
        return [Step("type", _clean_target(m["target"]), text=q.group(1) if q else text, kind="field")]
    verb, word, rest = _verb_at_start(c)
    if verb == "press" and _KEYISH.match(rest.strip(" .")):
        from ..agent.rules import parse_combo                 # "press return" / "press cmd+f" are keys
        if combo := parse_combo(rest.strip(" .")):
            return [Step("key", "", combo=combo)]
    if verb == "search" and (m := _SEARCH.match(c)):
        q = m["q"]
        qm = _QUOTED.fullmatch(q.strip())
        return [Step("type", m["where"] or "search", text=qm.group(1) if qm else q, kind="search"),
                Step("key", "", combo="return")]
    if verb in ("type", "fill"):
        q = _QUOTED.search(rest)
        if q:
            return [Step("type", "", text=q.group(1))]
        # "write a reply saying..." -> press Reply first; "write an email" -> New Message first
        if m := _OPENS_COMPOSER.match(rest):
            button = "reply all" if m["what"].lower() == "reply all" else (
                "reply" if m["what"].lower().startswith(("reply", "response")) else "new message")
            return [Step("press", button, kind="button"), Step("type", "", needs_text=True)]
        # "type a short note" -> new words into whatever has focus
        return [Step("type", "", needs_text=True)]
    if verb is None:
        return [Step("press", _clean_target(c), kind=_kind_hint(c), implied=True)]

    steps: list[Step] = []
    if m := _ITEM.search(rest):
        # "archive the email from Sam": pick the item first, then act on it
        steps.append(Step("select", _clean_target(m["what"]), kind="row"))
        rest = rest[: m.start()].strip()
        if verb in ("open", "select") and not rest:
            return [Step("open" if verb == "open" else "select", steps[0].target, kind="row")]
    target = _clean_target(rest)
    if word in SELF_NAMED:
        target = f"{word} {target}".strip() if target and not steps else word
    kind = _kind_hint(rest)
    if verb in ("check", "uncheck", "toggle") and kind == "field":
        kind = "checkbox"                                    # "tick the box for…"
    if verb == "check" and (rest.lower().startswith(("for ", "my ", "if ", "whether ")) or kind not in (None, "checkbox")):
        verb, target = "press", f"check {target}"          # "check for new mail" is Get Mail, not a checkbox
    if verb in ("check", "uncheck", "toggle"):
        kind = kind or "checkbox"
    elif verb in ("open", "select") and not kind:
        kind = None
    if target or not steps:
        steps.append(Step(verb, target, kind=kind))
    return steps


def parse(text: str) -> Intent:
    t = text.strip()
    app = None
    if m := _APP.search(t):
        app = m["app"]
        t = t[: m.start()]
    clauses = [c for c in _THEN.split(t) if c and c.strip()]
    steps = [s for c in clauses for s in plan_clause(c)]
    first = steps[0] if steps else Step("press", t)
    return Intent(text=text, verb=first.verb, target_words=words(" ".join(s.target for s in steps)),
                  values=values(text), app=app, quoted=values(text).get("quoted"), steps=steps)
