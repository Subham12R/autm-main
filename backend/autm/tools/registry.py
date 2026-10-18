"""Every tool Autm has: the existing app actions and notch widgets, wrapped with typed parameters
and a risk level, plus the new domains (Mac, organize, content, agent skills, teleprompter).

Wrapped tools keep their trigger phrases and descriptions unchanged, so routing stays exactly as
it was and Clef reads the same notch descriptions.
"""

from __future__ import annotations

import re

from ..agent.apps import ADAPTERS
from ..agent.apps.base import AppAdapter, Intent
from ..agent.apps.notch import NOTCH, POLICY
from .domains import agent, connect, content, google, mac, media, more, organize, page, prompter, terminal, web
from .domains import browser as browser_tools
from .spec import Param, Tool

P = Param

# typed parameters for wrapped actions (what their run functions read through ctx.group / ctx.param)
PARAMS: dict[str, list[Param]] = {
    "spotify.search": [P("query", description="the song, artist, album or playlist to play", required=True),
                       P("kind", description="what the query is", enum=["song", "artist", "album", "playlist"])],
    "spotify.shuffle": [P("state", description="on or off", enum=["on", "off"])],
    "music.playlist": [P("name", description="the playlist's name", required=True)],
    "notes.new": [P("text", description="what the note says", required=True)],
    "whatsapp.message": [P("name", description="who to message, as named", required=True),
                         P("text", description="the message, as said", required=True)],
    "whatsapp.open_chat": [P("name", description="whose chat to open", required=True)],
    "whatsapp.message_open": [P("text", description="the message, as said", required=True)],
    "mac.shortcut": [P("name", description="the Shortcut's name", required=True)],
    "mac.dark_mode": [P("state", description="on or off", enum=["on", "off"])],
    "notch.add_event": [P("title", description="what the event is", required=True),
                        P("when", description="the date and time as said, e.g. 'tomorrow at 3pm'", required=True),
                        P("minutes", "integer", "length in minutes, if said")],
    "notch.add_todo": [P("text", description="the to-do", required=True)],
    "notch.complete_todo": [P("text", description="the to-do to check off", required=True)],
    "notch.add_reminder": [P("text", description="what to be reminded about", required=True),
                           P("when", description="when, as said, e.g. 'in 20 minutes', 'at 7pm'")],
    "notch.start_timer": [P("seconds", "integer", "the timer's length in seconds", required=True),
                          P("label", description="what the timer is for")],
}
for browser in ("safari", "google_chrome", "arc", "brave_browser", "microsoft_edge", "firefox"):
    PARAMS[f"{browser}.open"] = [P("url", description="the web address or site to open", required=True)]
    PARAMS[f"{browser}.search"] = [P("query", description="what to search the web for", required=True)]

# risk for wrapped actions; notch intents take theirs from apps/notch.POLICY
RISK: dict[str, tuple[str, str]] = {
    "whatsapp.message": ("external", "never"),          # the adapter itself asks before Send
    "whatsapp.message_open": ("external", "never"),
    "mac.shortcut": ("external", "always"),
}
READ_KEYS = {"now_playing", "current"}
NEEDS: dict[str, str] = {
    "mac.volume": r"\b(?:volume|louder|quieter|loud|quiet|sound|hear|audio)|\bturn (?:it|this|that|the music) (?:up|down)\b",
    "mac.mute": r"\b(?:mute|unmute|silence|sound off|sound on|kill the sound)",
    "mac.dark_mode": r"\b(?:dark|light) ?(?:mode|theme|appearance)|\btheme\b|\bappearance\b",
    "mac.shortcut": r"\bshortcut",
    # app actions Clef picks inside an app must say what they do ("create a playlist" isn't "play")
    "spotify.play": r"\b(?:play|resume|start|continue|unpause)\b", "music.play": r"\b(?:play|resume|start|continue|unpause)\b",
    "spotify.pause": r"\b(?:pause|stop|halt)\b", "music.pause": r"\b(?:pause|stop|halt)\b",
    "spotify.next": r"\b(?:next|skip)\b", "music.next": r"\b(?:next|skip)\b",
    "spotify.previous": r"\b(?:previous|back|last|before)\b", "spotify.shuffle": r"\bshuffle\b",
    "spotify.liked": r"\b(?:liked|likes|saved|favou?rite)", "music.favourites": r"\b(?:liked|loved|favou?rite)",
    "spotify.search": r"\b(?:play|put on|listen|search)\b", "spotify.volume": r"\b(?:volume|louder|quieter|turn)",
}
# actions that only read their regex groups (they can't parse a paraphrase themselves): when Clef
# picked them, Gemma fills the arguments first and anything still missing is asked for
PREFILL = {"whatsapp.message", "whatsapp.open_chat", "whatsapp.message_open"}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _join_args(intent: Intent, keys: tuple[str, ...]):
    """Notch intents parse one free-text field; typed args (title + when [+ minutes]) are joined into it."""
    async def run(ctx):
        if any(ctx.args.get(k) for k in keys):
            text = " ".join(str(ctx.args[k]) for k in keys if ctx.args.get(k))
            if ctx.args.get("minutes"):
                text += f" for {int(ctx.args['minutes'])} minutes"
            ctx.args["text"] = text
        return await intent.run(ctx)
    return run


def _wrap(a: AppAdapter, i: Intent) -> Tool:
    name = f"{'notch' if a is NOTCH else slug(a.name)}.{i.key}"
    if a is NOTCH:
        pol = POLICY[i.key]
        risk, confirm, needs = pol.risk, pol.confirm, pol.needs
        run = _join_args(i, ("title", "when")) if i.key == "add_event" else \
            _join_args(i, ("text", "when")) if i.key == "add_reminder" else i.run
    else:
        risk, confirm = RISK.get(name, ("read" if i.key in READ_KEYS else "local", "always" if i.risky else "never"))
        needs, run = NEEDS.get(name), i.run
    desc = i.description if a is NOTCH or a.always else f"{a.name}: {i.description}"
    return Tool(name, desc, run, PARAMS.get(name, []), risk=risk, confirm=confirm, needs=needs,
                triggers=list(i.triggers), app=None if a.always else a, named_only=i.named_only, spoken=i.spoken,
                domain="notch" if a is NOTCH else slug(a.name), prefill=name in PREFILL)


WRAPPED: list[Tool] = [_wrap(a, i) for a in [*ADAPTERS] for i in a.intents]
NEW: list[Tool] = [*browser_tools.TOOLS, *media.TOOLS, *mac.TOOLS, *organize.TOOLS, *content.TOOLS, *more.TOOLS, *web.TOOLS, *google.TOOLS, *page.TOOLS, *prompter.TOOLS, *agent.TOOLS, *terminal.TOOLS, *connect.TOOLS]
TOOLS: list[Tool] = WRAPPED + NEW
BY_NAME: dict[str, Tool] = {t.name: t for t in TOOLS}
BY_FN: dict[str, Tool] = {t.fn: t for t in TOOLS}
BY_INTENT: dict[int, Tool] = {id(i): BY_NAME[f"{'notch' if a is NOTCH else slug(a.name)}.{i.key}"]
                              for a in ADAPTERS for i in a.intents}

assert len(BY_NAME) == len(TOOLS), "tool names must be unique"

# new tools that belong to an app: offered in that app's own choice when it's named or in front
# ("where did I write the wifi password in notes" -> notes.find, not "new note")
APP_EXTRAS: dict[str, list[str]] = {"Notes": ["notes.append", "notes.find"],
                                    "Spotify": ["music.seek", "music.repeat", "music.lyrics"],
                                    "Music": ["music.seek", "music.repeat", "music.like", "music.lyrics"]}


def for_app(a: AppAdapter) -> list[Tool]:
    """The app's own actions as tools, then the new tools that work on it."""
    return [BY_INTENT[id(i)] for i in a.intents] + [BY_NAME[n] for n in APP_EXTRAS.get(a.name, [])]


def find(name: str) -> Tool | None:
    return BY_NAME.get(name) or BY_FN.get(name)


def for_intent(intent: Intent) -> Tool | None:
    return BY_INTENT.get(id(intent))
