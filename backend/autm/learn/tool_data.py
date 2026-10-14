"""Synthetic training data for tool picking: "This request asks to <tool>." for every tool Laya
may pick (the widgets, the Mac, timers, calendar, clipboard, files, the teleprompter...).

Each tool brings its own phrasings (`Tool.examples`: train and held-out; the widget tools keep
the phrasings in notch_data.PHRASES). A request is a yes for its tool and a no for the tools it is
most easily confused with (same domain, the widget for the same thing) plus a few at random.
Held-out requests are asked about every tool, as the selector does at worst.

Requests that belong to other parts of the agent (open an app, write a reply, message someone,
click something) are a no for every tool, so Laya learns to leave them alone.
"""

from __future__ import annotations

import logging
import random
import re

from .. import prompts
from .data import Example, noul
from .notch_data import FAMILIES, NEGATIVES, PHRASES, POLITE, _fill

log = logging.getLogger(__name__)

# tools in different domains that are easy to mix up
RELATED: dict[str, set[str]] = {
    "timer": {"notch.start_timer", "notch.stop_timers", "notch.show_timers"},
    "calendar": {"notch.show_calendar", "notch.add_event", "notch.delete"},
    "reminders": {"notch.show_reminders", "notch.add_reminder", "notch.complete_todo"},
    "todos": {"notch.show_todos", "notch.add_todo", "notch.complete_todo"},
    "music": {"notch.show_music"},
    "mac": {"notch.show_system", "notch.show_batteries"},
    "clipboard": {"files.find"},
    "files": {"notes.find", "clipboard.get"},
    "notes": {"files.find"},
    "prompter": {"timer.pause"},
}


# Long tasks on a website or in an app are Autopilot's (agent/autopilot.py), never a tool's: a cab isn't a
# calendar event, an order isn't a to-do. Held-out phrasings check it carries over to new shops and rides.
AUTOPILOT_GOALS = ([
    "book an uber to the airport", "get me a cab to koramangala", "book an ola to the railway station",
    "order a phone case on amazon", "buy a 65 watt charger on amazon", "add a usb c hub to my amazon cart",
    "order biryani from swiggy", "order a pizza from dominos for dinner", "get milk and bread from blinkit",
    "find headphones under 2000 on flipkart and add the cheapest to cart", "book two tickets for dune tonight",
    "reserve a table for four at olive tomorrow", "book a hotel in goa for next weekend",
    "call an uber to my office", "order paneer tikka on zomato", "buy running shoes on myntra",
    "check out my amazon cart", "track my flipkart order", "cancel my swiggy order",
    "autopilot: find the cheapest flight to delhi on friday",
], [
    "book a rapido bike to mg road", "get me an auto to the metro station", "order a laptop stand from amazon",
    "buy noise cancelling earbuds on croma", "order sushi from zomato for two", "get onions and eggs from zepto",
    "book a cab to the bus stand", "add a yoga mat to my flipkart cart", "book train tickets to pune on irctc",
    "order dosa from swiggy to my office",
])


# tools that were renamed or folded into another; old label files still say the old name
RENAMED = {"browser.close_tab": "browser.close_current_tab", "browser.scroll_down": "browser.scroll",
           "spotify.liked": "media.play", "spotify.search": "none", "browser.back": "none", "answer.chat": "none"}


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", text.lower())).strip()


def labeled() -> list[tuple[str, str]]:
    """(request, tool name or "none") from <data>/labels/*.jsonl, once each.

    What you actually said stays held out (benchmark "your session"): its paraphrases train, but a
    paraphrase or flow line that's word for word a held-out sentence doesn't, or the benchmark would
    be grading Laya on its own training data."""
    import json

    from ..actor.log import data_dir
    rows = []
    for f in sorted((data_dir() / "labels").glob("*.jsonl")):
        for line in f.read_text().splitlines():
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("request") and d.get("expect"):
                rows.append(d)
    held = {_key(d["request"]) for d in rows if d.get("source") == "session"}
    out, seen = [], set()
    for d in rows:
        k = _key(d["request"])
        if d.get("source") == "session" or k in held or k in seen:
            continue
        seen.add(k)
        out.append((d["request"], RENAMED.get(d["expect"], d["expect"])))
    return out


def laya_tools():
    from ..agent.loop import LAYA_TOOLS
    return LAYA_TOOLS


# Mac-wide actions wrapped from apps/system.py (no examples of their own)
WRAPPED_PHRASES: dict[str, tuple[list[str], list[str]]] = {
    "mac.volume": (["turn the volume up", "volume down", "set the volume to 30", "make it louder", "it's too loud",
                    "lower the volume a bit", "volume to 50 percent", "turn it down"], ["I can barely hear anything"]),
    "mac.mute": (["mute", "mute the mac", "unmute", "turn the sound off", "silence the speakers", "mute audio",
                  "unmute the sound", "sound off"], ["kill the sound for a second"]),
    "mac.dark_mode": (["turn on dark mode", "dark mode off", "switch to light mode", "enable dark mode",
                       "toggle dark mode", "light mode please", "go dark mode", "make the screen dark mode"],
                      ["my eyes hurt, switch the theme"]),
    "mac.shortcut": (["run my morning shortcut", "run the shortcut called focus", "start the commute shortcut",
                      "run shortcut log water", "trigger my home shortcut", "run the leaving work shortcut",
                      "run shortcut daily summary", "execute the backup shortcut"], ["kick off my bedtime routine shortcut"]),
}


def phrasings(t) -> tuple[list[str], list[str]]:
    if t.domain == "notch":
        return PHRASES.get(t.name.split(".", 1)[1], ([], []))
    if t.name in WRAPPED_PHRASES:
        return WRAPPED_PHRASES[t.name]
    return list(t.examples[0]), list(t.examples[1])


def confusable(t, tools) -> set[str]:
    names = {x.name for x in tools if x.domain == t.domain and x is not t}
    names |= RELATED.get(t.domain, set())
    if t.domain == "notch":
        key = t.name.split(".", 1)[1]
        names |= {f"notch.{k}" for f in FAMILIES if key in f for k in f}
        names |= {n for d, rel in RELATED.items() if t.name in rel
                  for n in (x.name for x in tools if x.domain == d)}
    return names - {t.name}


def examples(rng: random.Random, rounds: int = 3, others: int = 8) -> list[Example]:
    from ..agent.rules import clean
    from ..tools.domains import agent as agent_tools

    tools = laya_tools()
    by_name = {t.name: t for t in tools}
    out: list[Example] = []

    def ask(state, t, target: int, weight: float, src: str, group: str) -> None:
        out.append(Example(state, noul(prompts.laya_notch_does(t.description)), target, weight=weight,
                           source=src, group=group))

    def add(text: str, tool, split: str, group: str) -> None:
        req = (rng.choice(POLITE) + text).strip()
        state = {"request": clean(req) or req}
        src = f"synth-{split}"
        if tool is None or tool.domain == "notch":           # the widget gate, as notch_data asks it
            out.append(Example(state, noul(prompts.LAYA_IS_NOTCH), int(tool is not None), source=src, group=group))
        if tool is not None:
            ask(state, tool, 1, 2.0, src, group)
        if split == "heldout":
            for t in tools:
                if t is not tool:
                    ask(state, t, 0, 0.25, src, group)
            return
        close = confusable(tool, tools) if tool is not None else set()
        for n in close:
            if n in by_name:
                ask(state, by_name[n], 0, 0.6, src, group)
        rest = [t for t in tools if t is not tool and t.name not in close]
        for t in rng.sample(rest, min(others, len(rest))):
            ask(state, t, 0, 0.3, src, group)

    for t in tools:
        train, held = phrasings(t)
        for split, phrases in (("train", train), ("heldout", held)):
            for pi, p in enumerate(phrases):
                for _ in range(rounds if "{" in p else 1):
                    group = f"{'notch:' + t.name.split('.', 1)[1] if t.domain == 'notch' else 'tool:' + t.name}:{split}:{pi}"
                    add(_fill(p, rng), t, split, group)

    # requests from test sessions, labeled after review (learn/review.py): what they should have done
    unknown: dict[str, int] = {}
    for i, (req, want) in enumerate(labeled()):
        tool = by_name.get(want)
        if tool is not None:
            add(req, tool, "train", f"label:{want}:{i}")
        elif want == "none":
            add(req, None, "train", f"label:none:{i}")
        else:
            unknown[want] = unknown.get(want, 0) + 1
    for want, n in unknown.items():
        log.warning("%d labeled request(s) say %r, which isn't a tool Laya picks: skipped", n, want)

    # not a tool Laya picks: the agent's own skills, app actions, chatting
    other = [*NEGATIVES[0]]
    for t in agent_tools.TOOLS:
        other += list(t.examples[0])
    other += ["message mom that I'm on my way", "play arijit singh on spotify", "next song", "pause spotify",
              "send this to priya on whatsapp",
              "thanks!", "you're awesome", "good morning", "tell me a joke", "who are you"]
    other += AUTOPILOT_GOALS[0]
    held_other = [*NEGATIVES[1], "draft a reply to the landlord", "click the blue button", "what is a black hole",
                  *AUTOPILOT_GOALS[1]]
    for split, phrases in (("train", other), ("heldout", held_other)):
        for pi, p in enumerate(phrases):
            add(p, None, split, f"tool:none:{split}:{pi}")
    return out
