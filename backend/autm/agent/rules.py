"""Zero-latency fast paths: common commands handled without any model.

Order matters: rules first (~0 ms), then Laya (~20 ms), then Gemma (only to write words).
"""

from __future__ import annotations

import plistlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..protocol import RISK_WORDS as RISK_WORDS_SHARED
from ..protocol import RISKY_KEYS

APP_DIRS = [Path("/Applications"), Path("/System/Applications"), Path("/System/Applications/Utilities"),
            Path.home() / "Applications", Path("/Applications/Utilities")]

# words that make the next step need your approval (spec 11): one list, shared with Swift, which
# enforces it independently (protocol/messages.schema.json -> x-guardrails)
RISK_WORDS = RISK_WORDS_SHARED

COMPOSE_VERBS = ("write", "draft", "compose", "reply", "rewrite", "rephrase", "summarize", "summarise",
                 "translate", "fix the grammar", "make it", "shorten", "expand")
TERMINAL_HINTS = ("terminal", "shell", "command", "how big", "disk space", "folder size", "file size",
                  "how many files", "list files", "list the files", "git ", "which process", "my ip",
                  "free space", "find all", "find files", "how much space", "largest files")
FORM_HINTS = ("fill in", "fill out", "fill the", "in the form", "into the form", " field")
UI_VERBS = ("click", "press the", "tap the", "select", "choose", "archive", "go back", "go forward", "close",
            "scroll", "toggle", "check the", "uncheck", "expand", "collapse", "switch tab", "make the text",
            "bold", "italic", "underline", "zoom", "minimize", "maximize", "refresh", "reload")


@dataclass
class RuleMatch:
    skill: str
    args: dict = field(default_factory=dict)


class AppIndex:
    """Installed apps: lowercase name -> bundle id. Built once at startup (~100 ms)."""

    def __init__(self, apps: dict[str, str] | None = None):
        self.apps = apps if apps is not None else self._scan()

    @staticmethod
    def _scan() -> dict[str, str]:
        apps: dict[str, str] = {}
        for d in APP_DIRS:
            if not d.is_dir():
                continue
            for app in d.glob("*.app"):
                try:
                    with open(app / "Contents" / "Info.plist", "rb") as f:
                        info = plistlib.load(f)
                except Exception:
                    continue
                bid = info.get("CFBundleIdentifier")
                if not bid:
                    continue
                for name in {app.stem, info.get("CFBundleName"), info.get("CFBundleDisplayName")}:
                    if name:
                        apps.setdefault(name.lower(), bid)
        return apps

    def find(self, name: str) -> tuple[str, str] | None:
        """(display name, bundle id) for an exact or unambiguous prefix match."""
        key = name.lower().strip().removesuffix(" app").strip()
        if key in self.apps:
            return key, self.apps[key]
        starts = [n for n in self.apps if n.startswith(key)]
        if len(starts) == 1:
            return starts[0], self.apps[starts[0]]
        return None

    def names(self) -> list[str]:
        return sorted(self.apps)


_FILLER = re.compile(r"^(?:(?:hey|ok|okay)\s+\w+[,.]?\s+)?(?:please\s+|can you\s+|could you\s+|would you\s+)*", re.I)
_OPEN = re.compile(r"^(?:open|launch|start|switch to|go to|bring up|show)\s+(?:the\s+)?(?P<app>[\w .&'+-]{2,40}?)"
                   r"(?:\s+app)?[.!]?$", re.I)
_PRESS = re.compile(r"^(?:press|hit|tap)\s+(?P<combo>[\w ⌘⇧⌥⌃+-]{1,40}?)[.!]?$", re.I)
_TYPE_QUOTED = re.compile(r"^type\s+[\"“'‘](?P<text>.+?)[\"”'’][.!]?$", re.I | re.S)
_TYPE_PLAIN = re.compile(r"^type\s+(?P<text>.+?)[.!]?$", re.I | re.S)

_MODS = {"command": "cmd", "cmd": "cmd", "⌘": "cmd", "shift": "shift", "⇧": "shift", "option": "opt",
         "opt": "opt", "alt": "opt", "⌥": "opt", "control": "ctrl", "ctrl": "ctrl", "⌃": "ctrl", "fn": "fn"}
_KEYS = {"enter": "return", "return": "return", "escape": "escape", "esc": "escape", "tab": "tab",
         "space": "space", "spacebar": "space", "delete": "delete", "backspace": "delete",
         "up": "up", "down": "down", "left": "left", "right": "right", "home": "home", "end": "end",
         "page up": "pageup", "page down": "pagedown"}


def clean(text: str) -> str:
    """Drop wake words and politeness so rules see the command itself."""
    return _FILLER.sub("", text.strip()).strip()


def parse_combo(text: str) -> str | None:
    """'command shift t' / 'cmd+T' / '⌘⇧T' -> 'cmd+shift+t'."""
    t = text.lower().replace("+", " ").replace("-", " ")
    for sym in "⌘⇧⌥⌃":
        t = t.replace(sym, f" {sym} ")
    words = t.split()
    mods: list[str] = []
    key: str | None = None
    i = 0
    while i < len(words):
        w = words[i]
        two = " ".join(words[i:i + 2])
        if two in _KEYS:
            key, i = _KEYS[two], i + 2
            continue
        if w in _MODS:
            if _MODS[w] not in mods:
                mods.append(_MODS[w])
        elif w in _KEYS:
            key = _KEYS[w]
        elif re.fullmatch(r"f\d{1,2}|[a-z0-9]|[=\-\[\];',./`\\]", w):
            key = w
        elif w in ("the", "key", "keys", "and"):
            pass
        else:
            return None
        i += 1
    return "+".join(mods + [key]) if key else None


def match(text: str, apps: AppIndex) -> RuleMatch | None:
    t = clean(text)
    if m := _OPEN.match(t):
        if found := apps.find(m["app"]):
            name, bid = found
            return RuleMatch("open_app", {"bundle_id": bid, "name": name})
    if m := _PRESS.match(t):
        if combo := parse_combo(m["combo"]):
            return RuleMatch("key", {"combo": combo})
    if m := _TYPE_QUOTED.match(t):
        return RuleMatch("type_text", {"text": m["text"]})
    if m := _TYPE_PLAIN.match(t):
        body = m["text"]
        # "type a reply saying..." is composing; "type hello world" is literal
        if not re.match(r"^(?:a|an|some|me|out|up)\b", body, re.I):
            return RuleMatch("type_text", {"text": body})
    return None


def hint(text: str) -> str | None:
    """Deterministic skill from keywords; checked before Laya, which only sees what's left."""
    t = clean(text).lower()
    padded = f" {t} "
    if any(v in t for v in TERMINAL_HINTS):
        return "terminal"
    if any(v in padded for v in FORM_HINTS):
        return "form_fill"
    if any(t.startswith(v) or f" {v} " in padded for v in COMPOSE_VERBS):
        return "compose_text"
    if any(t.startswith(v) or f" {v}" in padded for v in UI_VERBS) or re.search(r"\bopen the \w+ (tab|menu|panel|page)\b", t):
        return "ui_action"
    return None


def is_risky_label(label: str) -> bool:
    l = label.lower()
    return any(re.search(rf"\b{re.escape(w)}\b", l) for w in RISK_WORDS)


def canonical_combo(combo: str) -> str:
    """'Shift+Cmd+Delete' -> 'cmd+shift+delete' (modifier order fixed: ctrl, cmd, opt, shift)."""
    parts = [p.strip().lower() for p in combo.replace("-", "+").split("+") if p.strip()]
    alias = {"command": "cmd", "⌘": "cmd", "option": "opt", "alt": "opt", "⌥": "opt", "control": "ctrl",
             "⌃": "ctrl", "⇧": "shift", "backspace": "delete", "enter": "return"}
    parts = [alias.get(p, p) for p in parts]
    mods = [m for m in ("ctrl", "cmd", "opt", "shift") if m in parts]
    keys = [p for p in parts if p not in ("ctrl", "cmd", "opt", "shift")]
    return "+".join(mods + keys)


def is_risky_combo(combo: str) -> bool:
    return canonical_combo(combo) in {canonical_combo(k) for k in RISKY_KEYS}
