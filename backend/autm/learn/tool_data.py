"""Phrasings for the tools Clef may pick (the widgets, the Mac, timers, calendar, clipboard, files,
the teleprompter...): what learn/benchmark.py and voice/eval.py ask it.

Each tool brings its own phrasings (`Tool.examples`: train and held-out; the widget tools keep
the phrasings in notch_data.PHRASES, the wrapped Mac actions in WRAPPED_PHRASES below).
"""

from __future__ import annotations

from .notch_data import PHRASES

# tools that were renamed or folded into another; old label files still say the old name
RENAMED = {"browser.close_tab": "browser.close_current_tab", "browser.scroll_down": "browser.scroll",
           "spotify.liked": "media.play", "spotify.search": "none", "browser.back": "none", "answer.chat": "none"}


def decider_tools():
    from ..agent.loop import DECIDER_TOOLS
    return DECIDER_TOOLS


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
