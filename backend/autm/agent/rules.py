"""Zero-latency fast paths: common commands handled without any model.

Order matters: rules first (~0 ms), then Clef (~0.5 s), then Gemma (only to write words).
"""

from __future__ import annotations

import difflib
import plistlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..perception.snapshot import clean_label
from ..protocol import RISK_WORDS as RISK_WORDS_SHARED
from ..protocol import RISKY_KEYS

APP_DIRS = [Path("/Applications"), Path("/System/Applications"), Path("/System/Applications/Utilities"),
            Path.home() / "Applications", Path("/Applications/Utilities")]

# words that make the next step need your approval (spec 11): one list, shared with Swift, which
# enforces it independently (protocol/messages.schema.json -> x-guardrails)
RISK_WORDS = RISK_WORDS_SHARED

COMPOSE_VERBS = ("write", "draft", "compose", "reply", "rewrite", "rephrase", "summarize", "summarise",
                 "translate", "fix the grammar", "make it", "shorten", "expand")
TERMINAL_HINTS = ("terminal", "shell", "command", "ghostty", "iterm", "how big", "disk space", "folder size", "file size",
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


def default_browser() -> str:
    """The bundle id that opens https links (System Settings › Desktop & Dock › Default web browser)."""
    p = Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    try:
        with open(p, "rb") as f:
            for h in plistlib.load(f).get("LSHandlers", []):
                if h.get("LSHandlerURLScheme") == "https" and h.get("LSHandlerRoleAll"):
                    return h["LSHandlerRoleAll"]
    except Exception:
        pass
    return "com.apple.safari"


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
                    # WhatsApp's display name starts with an invisible U+200E: "\u200ewhatsapp" never matches
                    name = clean_label(name) if isinstance(name, str) else None
                    if name:
                        apps.setdefault(name.lower(), bid)
        apps.setdefault("finder", "com.apple.finder")         # lives in CoreServices, outside APP_DIRS
        return apps

    def find(self, name: str) -> tuple[str, str] | None:
        """(display name, bundle id): exact, unambiguous prefix, then fuzzy, because speech gets
        names slightly wrong ("ghostie terminal" -> Ghostty, "whats app" -> WhatsApp)."""
        key = re.sub(r"^(?:the|my)\s+", "", name.lower().strip())
        key = re.sub(r"\s+(?:app|application)$", "", key).strip(" .!?")
        if not key:
            return None
        key = APP_ALIASES.get(key, key)                       # "gallery" is Photos
        if key in ("browser", "web browser", "internet", "default browser"):     # "open my browser"
            bid = default_browser()
            name = next((n for n, b in self.apps.items() if b == bid), "browser")
            return name, bid
        if key.endswith(" browser") and (found := self.find(key[: -len(" browser")])):   # "dia browser"
            return found
        if key in self.apps:
            return key, self.apps[key]
        squashed = {n.replace(" ", "").replace("'", ""): n for n in self.apps}
        if (k := key.replace(" ", "").replace("'", "")) in squashed:
            return squashed[k], self.apps[squashed[k]]
        starts = [n for n in self.apps if n.startswith(key)]
        if len(starts) == 1:
            return starts[0], self.apps[starts[0]]
        named = [n for n in self.apps if len(n) >= 4 and re.search(rf"\b{re.escape(n)}\b", key)]
        if named:                                             # "the music in spotify" -> Spotify
            best = max(named, key=len)
            return best, self.apps[best]
        return self._fuzzy(key)

    def _fuzzy(self, key: str) -> tuple[str, str] | None:
        """Closest app name to the whole phrase or any run of its words (longest first)."""
        words = key.split()
        # a run of the words may name the app only if what's left is generic: "ghostie terminal" is
        # Ghostty, but "the chat with subham on whatsapp" is not "open WhatsApp"
        spans = [" ".join(words[i:i + n]) for n in range(len(words), 0, -1) for i in range(len(words) - n + 1)
                 if all(w in GENERIC_APP_WORDS or w in _FILLER_WORDS for w in words[:i] + words[i + n:])]
        for span in spans:
            if len(span.replace(" ", "")) < 4 or span in GENERIC_APP_WORDS:
                continue
            close = difflib.get_close_matches(span, list(self.apps), n=2, cutoff=0.8)
            if len(close) == 1 or (len(close) == 2 and difflib.SequenceMatcher(None, span, close[0]).ratio()
                                   - difflib.SequenceMatcher(None, span, close[1]).ratio() > 0.08):
                return close[0], self.apps[close[0]]
        for span in spans:                                   # sounds alike: "ghostie" ~ "ghostty"
            sk = sound_key(span)
            if len(sk) < 3 or span in GENERIC_APP_WORDS:
                continue
            same = [n for n in self.apps if sound_key(n) == sk]
            if len({self.apps[n] for n in same}) == 1:
                return same[0], self.apps[same[0]]
        return None

    def names(self) -> list[str]:
        return sorted(self.apps)


_FILLER = re.compile(r"^(?:(?:hey|hi)\s+autm[,.!]?\s+)?(?:(?:ok(?:ay)?|so|um+|uh+|well|alright|right|hey|now|and|"
                     r"please|can you|could you|would you|will you|can u|i want you to|i'd like you to|"
                     r"go ahead and|just|i(?:'m| am) saying|i mean)[,.!]?\s+)*", re.I)
_TRAILING = re.compile(r"[,\s]+(?:for me|please|now|right now|thanks|thank you)[.!?]*$", re.I)
# what people call an app that isn't its name
APP_ALIASES = {"gallery": "photos", "photo gallery": "photos", "pictures": "photos", "camera roll": "photos",
               "settings": "system settings", "system preferences": "system settings", "app store": "app store",
               "file manager": "finder", "files": "finder", "recycle bin": "finder", "trash": "finder",
               "clock code": "claude", "claude code": "claude", "calculator app": "calculator"}
GENERIC_APP_WORDS = {"app", "application", "window", "terminal", "browser", "the app", "this app", "client", "editor"}
_FILLER_WORDS = {"a", "an", "the", "my", "new", "up"}
_OPEN = re.compile(r"^(?:open|launch|start|switch to|go to|bring up|pull up|fire up|open up|show)\s+(?:up\s+)?(?:the\s+|a\s+|an\s+|my\s+)?"
                   r"(?P<app>[\w .&'+-]{2,40}?)(?:\s+app(?:lication)?)?[.!]?$", re.I)
# app lifecycle: never let "close Spotify" fall through to an app's own actions (it used to pause)
_QUIT = re.compile(r"^(?:close|quit|exit|kill|shut down|force quit)\s+(?:up\s+)?(?:the\s+|my\s+)?"
                   r"(?P<app>[\w .&'+-]{2,40}?)(?:\s+app(?:lication)?)?[.!]?$", re.I)
_QUIT_FRONT = re.compile(r"^(?:close|quit|exit|kill)\s+(?:the|this|that|current)\s+app(?:lication)?"
                         r"(?:[, ]+(?P<app>[\w .&'+-]{2,40}))?$", re.I)
_QUIT_RUNNING = re.compile(r"^(?P<app>[\w .&'+-]{2,30}?) is (?:still )?(?:running|open)(?: in the background)?[.,]?\s+"
                           r"(?:close|quit|kill|end|stop) (?:it|that|the (?:process|app)|its process)$", re.I)
# "close my browser", "close Safari and all its tabs": the whole app, not the tab in front
_QUIT_BROWSER = re.compile(r"^(?:close|quit|exit|kill|shut(?: down)?)\s+(?:the\s+|my\s+)?(?P<app>(?:web\s+)?browser|[\w .&'+-]{2,30}?)"
                           r"(?:\s+(?:and|with)\s+(?:all\s+)?(?:of\s+)?(?:its|the|my|their)?\s*(?:tabs|windows))?$", re.I)
_HIDE = re.compile(r"^(?:hide|minimi[sz]e)\s+(?:the\s+|my\s+)?(?P<app>[\w .&'+-]{2,40}?)(?:\s+app)?$", re.I)
_WINDOW_KEYS = [
    (re.compile(r"^(?:close|shut)\s+(?:this|the|that|current)\s+(?:window)$", re.I), "cmd+w"),
    (re.compile(r"^(?:close|shut)\s+(?:this|the|that|current)\s+tab$", re.I), "cmd+w"),
    (re.compile(r"^(?:minimi[sz]e)\s+(?:this|the|that|current)?\s*window$", re.I), "cmd+m"),
    (re.compile(r"^(?:make (?:it|this|the window) )?full ?screen$|^(?:enter|exit|toggle) full ?screen$", re.I), "ctrl+cmd+f"),
    (re.compile(r"^(?:new|open a new) tab$", re.I), "cmd+t"),
    (re.compile(r"^(?:new|open a new) window$", re.I), "cmd+n"),
]
# "open WhatsApp and message Archie...", "launch Spotify then play Kill Chori"
_COMPOUND = re.compile(r"^(?:open|launch|start|switch to|go to)\s+(?:the\s+)?(?P<app>[\w .&'+-]{2,30}?)"
                       r"(?:\s+app)?\s*(?:,\s*)?(?:and(?: then)?|then|,)\s+(?P<rest>.+)$", re.I)
# requests about the app in front, not a named one
_FRONT_WORDS = {"it", "this", "that", "the app", "this app", "that app", "current app"}
_PRESS = re.compile(r"^(?:press|hit|tap)\s+(?P<combo>[\w ⌘⇧⌥⌃+-]{1,40}?)[.!]?$", re.I)
_TYPE_QUOTED = re.compile(r"^type\s+[\"“'‘](?P<text>.+?)[\"”'’][.!]?$", re.I | re.S)
_TYPE_PLAIN = re.compile(r"^type\s+(?P<text>.+?)[.!]?$", re.I | re.S)

_MODS = {"command": "cmd", "cmd": "cmd", "⌘": "cmd", "shift": "shift", "⇧": "shift", "option": "opt",
         "opt": "opt", "alt": "opt", "⌥": "opt", "control": "ctrl", "ctrl": "ctrl", "⌃": "ctrl", "fn": "fn"}
_KEYS = {"enter": "return", "return": "return", "escape": "escape", "esc": "escape", "tab": "tab",
         "space": "space", "spacebar": "space", "delete": "delete", "backspace": "delete",
         "up": "up", "down": "down", "left": "left", "right": "right", "home": "home", "end": "end",
         "page up": "pageup", "page down": "pagedown"}


def sound_key(s: str) -> str:
    """Consonant skeleton, for names speech recognition spells its own way: ghostie/ghostty -> ghst."""
    s = re.sub(r"[^a-z]", "", s.lower())
    if not s:
        return ""
    s = re.sub(r"(.)\1+", r"\1", s.replace("ph", "f").replace("ck", "k").replace("q", "k"))
    return s[0] + re.sub(r"[aeiouy]", "", s[1:])


# "a to do", "my to do list", "new to do": speech writes the noun as two words ("I have to do X" stays)
_TODO_SPOKEN = re.compile(r"\b(an?|my|the|new|your|this|that|first|next)\s+to\s+do\b", re.I)


def clean(text: str) -> str:
    """Drop wake words, fillers and politeness so rules see the command itself:
    'Okay, so can you open a ghostie terminal for me' -> 'open a ghostie terminal'."""
    t = _FILLER.sub("", text.strip()).strip()
    t = re.sub(r"(?<=\s)(?:uh+|um+|erm)[,.]?\s+", "", t, flags=re.I)   # "open uh, incognito mode"
    t = re.sub(r"\byt\b", "YouTube", t, flags=re.I)             # people say "YT"
    t = _TRAILING.sub("", t).strip()
    t = _TODO_SPOKEN.sub(lambda m: m.group(1) + " to-do", t)       # dictation writes "to do"
    return t.rstrip(".!?").strip() if t.endswith((".", "!", "?")) and not t.endswith("...") else t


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


def quit_browser(text: str, apps: AppIndex) -> RuleMatch | None:
    """Quitting a browser by name ("close my browser", "quit Dia and all its tabs"). Checked before the
    tab tools, which used to close one tab and leave the browser running."""
    t = clean(text)
    m = _QUIT_BROWSER.match(t)
    if not m:
        return None
    said = m["app"].lower().strip()
    found = apps.find(said)
    if not found:
        return None
    from ..tools.domains.web import BROWSERS
    if not (said.endswith("browser") or found[1].lower() in BROWSERS or "tabs" in t.lower() or "windows" in t.lower()):
        return None
    return RuleMatch("quit_app", {"bundle_id": found[1], "name": found[0]})


def match(text: str, apps: AppIndex) -> RuleMatch | None:
    t = clean(text)
    if m := _COMPOUND.match(t):
        if found := apps.find(m["app"]):
            name, bid = found
            return RuleMatch("compound", {"bundle_id": bid, "name": name, "rest": m["rest"].strip()})
    for pattern, combo in _WINDOW_KEYS:
        if pattern.match(t):
            return RuleMatch("key", {"combo": combo})
    if m := _QUIT_RUNNING.match(t):
        if found := apps.find(m["app"]):
            name, bid = found
            return RuleMatch("quit_app", {"bundle_id": bid, "name": name})
    if m := _QUIT_FRONT.match(t):
        found = apps.find(m["app"]) if m["app"] else None
        return RuleMatch("quit_app", {"bundle_id": found[1], "name": found[0]} if found else {})
    if m := _QUIT.match(t):
        if m["app"].lower() in _FRONT_WORDS:
            return RuleMatch("quit_app", {})
        if found := apps.find(m["app"]):
            name, bid = found
            return RuleMatch("quit_app", {"bundle_id": bid, "name": name})
    if m := _HIDE.match(t):
        if m["app"].lower() in _FRONT_WORDS:
            return RuleMatch("hide_app", {})
        if found := apps.find(m["app"]):
            name, bid = found
            return RuleMatch("hide_app", {"bundle_id": bid, "name": name})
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
    """Deterministic skill from keywords; checked before Clef, which only sees what's left."""
    t = clean(text).lower()
    padded = f" {t} "
    if literal_command(clean(text)):
        return "terminal"
    if any(v in t for v in TERMINAL_HINTS):
        return "terminal"
    if any(v in padded for v in FORM_HINTS):
        return "form_fill"
    if any(t.startswith(v) or f" {v} " in padded for v in COMPOSE_VERBS):
        return "compose_text"
    if any(t.startswith(v) or f" {v}" in padded for v in UI_VERBS) or re.search(
            r"\bopen the \w+ (tab|menu|panel|page|view|section|settings)\b|\b(?:chat|conversation|thread) with\b", t):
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


SHELL_WORDS = {"ls", "cd", "pwd", "cat", "echo", "git", "du", "df", "grep", "find", "brew", "npm", "pnpm", "yarn",
                "python", "python3", "pip", "uv", "node", "make", "docker", "kubectl", "top", "ps", "open", "mkdir",
                "touch", "cp", "mv", "rm", "curl", "wget", "ssh", "code", "head", "tail", "wc", "which", "say"}


def literal_command(task: str) -> str | None:
    """'run `npm test`' / 'run the command ls -la in the terminal' / 'execute git status' -> the command."""
    m = re.search(r"[`\"“](?P<cmd>[^`\"”]{2,200})[`\"”]", task)
    if m and re.match(r"^(?:run|execute|type)\b", task, re.I):
        return m["cmd"].strip()
    m = re.match(r"^(?:run|execute)\s+(?:the\s+)?(?:command\s+)?(?P<cmd>.+?)"
                 r"(?:\s+(?:in|into|on|using)\s+(?:the\s+|a\s+|my\s+)?(?:terminal|ghostty|iterm|warp))?$", task, re.I)
    if m and m["cmd"].split()[0].lower() in SHELL_WORDS:
        return m["cmd"].strip()
    return None
