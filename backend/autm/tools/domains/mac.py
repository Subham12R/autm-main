"""The Mac itself: brightness, Do Not Disturb, lock, sleep, which app is in front."""

from __future__ import annotations

import re

from ...agent import osa
from ...agent.apps.notch import own_level
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure

_UP = re.compile(r"\b(?:up|brighter|increase|raise|more|max(?:imum)?|full)\b", re.I)
_DOWN = re.compile(r"\b(?:down|dimmer|dim|darker|decrease|lower|less|min(?:imum)?)\b", re.I)


async def _key(code: int, times: int) -> None:
    """Press a hardware key (brightness up 144 / down 145) through System Events."""
    for _ in range(max(1, min(times, 16))):
        await osa.run(f'tell application "System Events" to key code {code}')


def _brightness_target(ctx: Ctx, level) -> str:
    """The change as Autm's own control takes it: "40" (percent) or "+19" / "-19"."""
    if re.search(r"\b(?:full|max(?:imum)?|all the way up|completely)\b", ctx.task, re.I) and not _DOWN.search(ctx.task):
        return "100"
    if re.search(r"\b(?:min(?:imum)?|lowest|all the way down)\b", ctx.task, re.I):
        return "0"
    if level is not None:
        return str(max(0, min(100, int(level))))
    return "-19" if _DOWN.search(ctx.task) and not _UP.search(ctx.task) else "+19"


async def brightness(ctx: Ctx) -> str:
    """Autm sets the built-in display itself and shows its bar in the notch; when it can't (an
    external display), the brightness keys, which work everywhere (with the macOS overlay)."""
    level = ctx.args.get("level") if re.search(r"\d", ctx.task) else None    # a number Gemma made up isn't one
    if level is None and (m := re.search(r"\b(\d{1,3})\s*(?:%|percent)", ctx.task)):
        level = int(m.group(1))
    if done := await own_level(ctx, "brightness", _brightness_target(ctx, level)):
        return done
    if re.search(r"\b(?:full|max(?:imum)?|all the way up|completely)\b", ctx.task, re.I) and not _DOWN.search(ctx.task):
        await _key(144, 16)
        return "Brightness full"
    if re.search(r"\b(?:min(?:imum)?|lowest|all the way down)\b", ctx.task, re.I):
        await _key(145, 16)
        return "Brightness lowest"
    if level is not None:
        steps = round(max(0, min(100, int(level))) / 6.25)        # 16 steps on the keys
        await _key(145, 16)
        await _key(144, steps) if steps else None
        return f"Brightness about {int(level)}%"
    if _DOWN.search(ctx.task) and not _UP.search(ctx.task):
        await _key(145, 3)
        return "Dimmer"
    await _key(144, 3)
    return "Brighter"


async def do_not_disturb(ctx: Ctx) -> str:
    """Focus has no scripting interface; a Shortcut named "Do Not Disturb On" / "Off" does it."""
    on = str(ctx.args.get("on", "")).lower() not in ("false", "off", "0") and not re.search(r"\b(?:off|stop|end|disable)\b", ctx.task, re.I)
    name = f"Do Not Disturb {'On' if on else 'Off'}"
    names = await osa.run('tell application "Shortcuts Events" to get name of every shortcut')
    if name.lower() not in names.lower():
        raise WidgetFailure(f"Make a Shortcut called “{name}” with the Set Focus action once, and I'll use it")
    await osa.run(f'tell application "Shortcuts Events" to run shortcut {osa.quote(name)}', timeout=20)
    return "Do Not Disturb is on" if on else "Do Not Disturb is off"


async def lock_screen(ctx: Ctx) -> str:
    await osa.run('tell application "System Events" to keystroke "q" using {control down, command down}')
    return "Locked"


async def sleep_mac(ctx: Ctx) -> str:
    await osa.run('tell application "System Events" to sleep')
    return "Going to sleep"


async def frontmost(ctx: Ctx) -> str:
    name = await osa.run('tell application "System Events" to get name of first application process whose frontmost is true')
    return f"{name} is in front" if name else "I couldn't tell which app is in front"


async def clock(ctx: Ctx) -> str:
    """The time and the date, from this Mac's clock."""
    import datetime as dt
    now = dt.datetime.now()
    time_said = now.strftime("%-I:%M %p").replace("AM", "am").replace("PM", "pm")
    date_said = f"{now.strftime('%A')}, {now.day} {now.strftime('%B')}"
    if re.search(r"\b(?:date|day|today|month|year)\b", ctx.task, re.I) and not re.search(r"\btime\b", ctx.task, re.I):
        return f"It's {date_said}" + (f" {now.year}" if re.search(r"\byear\b", ctx.task, re.I) else "")
    return f"It's {time_said}" + (f", {date_said}" if re.search(r"\b(?:date|day)\b", ctx.task, re.I) else "")


async def empty_trash(ctx: Ctx) -> str:
    count = await osa.run('tell application "Finder" to return count of items of trash')
    if count.strip() in ("", "0"):
        return "The Trash is already empty"
    if not await ctx.confirm(f"Empty the Trash? {count} item{'s' if count != '1' else ''} will be gone for good", None):
        return "Okay, I left the Trash alone"
    await osa.run('tell application "Finder" to empty trash', timeout=60)
    return "Emptied the Trash"


_TILE = {"left": "Left", "right": "Right", "top": "Top", "bottom": "Bottom", "full": "Fill", "fill": "Fill",
         "center": "Center", "centre": "Center"}


async def tile_window(ctx: Ctx) -> str:
    """macOS window tiling (Window › Move & Resize): half the screen, left or right, or fill it.
    "split" puts the app in front on the left and the one before it on the right."""
    if ctx.control is None:
        raise WidgetFailure("I can't move windows from here")
    t = ctx.task.lower()
    side = next((v for k, v in _TILE.items() if re.search(rf"\b{k}\b", t)), None)
    if re.search(r"\b(?:full|whole|entire|maximi[sz]e|fill)\b", t):
        side = "Fill"
    split = bool(re.search(r"\bsplit\b|\bside by side\b", t))
    app = None
    if m := re.search(r"\b(?:make|put|move|snap|tile)\s+(?:my |the )?(?P<app>[\w ]+?)(?:\s+(?:app|window|session))?\s+"
                      r"(?:to |on |take |half|the |fill|full|left|right|side)", t):
        from ...agent.rules import AppIndex
        found = AppIndex().find(m.group("app"))
        if found:
            app = found[1]
            await osa.run(f"tell application id {osa.quote(app)} to activate")
    if split:
        await ctx.control.menu(["Window", "Move & Resize", "Left & Right"], bundle_id=app)
        return "Split the screen"
    side = side or "Left"
    await ctx.control.menu(["Window", "Move & Resize", side], bundle_id=app)
    return {"Fill": "Filled the screen", "Center": "Centred the window"}.get(side, f"Moved it to the {side.lower()} half")


TOOLS = [
    Tool("mac.clock", "say the time or today's date", clock, risk="read",
         triggers=[r"^what(?:'s| is) (?:the )?(?:current |exact )?time(?: (?:now|right now|it is))?$", r"^what time is it(?: now)?$",
                   r"^(?:tell me )?(?:the )?(?:current )?time(?: please)?$",
                   r"^what(?:'s| is) (?:the |today'?s )?(?:date|day)(?: today)?$", r"^what day is (?:it|today)$",
                   r"^what(?:'s| is) today$", r"^(?:what(?:'s| is) )?today'?s date$", r"^what(?:'s| is) the date and time$"],
         examples=(["what's the time", "what time is it", "what's the current time", "what's today's date", "what day is it",
                    "tell me the time", "what is the date today", "what's the date and time"], ["is it late already"]),
         spoken=True),
    Tool("finder.empty_trash", "empty the Trash", empty_trash, risk="destructive", confirm="never",
         needs=r"\b(?:empty|clear|clean|delete|wipe)\b", domain="mac",
         triggers=[r"^(?:empty|clear|clean(?: out)?|wipe)\s+(?:the |my )?(?:trash|bin|trash can|recycle bin|rubbish bin)$",
                   r"^(?:delete|remove) everything in (?:the |my )?(?:trash|bin)$"],
         examples=(["empty the trash", "clear my trash can", "empty my recycle bin", "clean out the trash", "empty the bin",
                    "wipe the trash", "clear the recycle bin", "delete everything in the trash"], ["get rid of the stuff in the bin"])),
    Tool("window.tile", "move or resize the window: half the screen, side by side, or fill it", tile_window, risk="local",
         needs=r"\b(?:half|left|right|split|side by side|fill|full ?screen|maximi[sz]e|tile|snap|layout|center|centre)\b",
         domain="mac",
         triggers=[r"^(?:make|put|move|snap|tile)\s+(?:my |the |this )?(?:[\w ]+?\s+)?(?:window|app|session|terminal)?\s*"
                   r"(?:to |on )?(?:the )?(?:be )?(?:half (?:of )?(?:my |the )?screen|(?:left|right) (?:half|side)(?: of the screen)?|left|right)$",
                   r"^(?:make|set up|do|give me) (?:a |my )?split(?: screen| layout| view)?(?: (?:on|in) (?:the |my )?screen)?$",
                   r"^(?:split|tile) (?:the |my )?(?:screen|windows)$", r"^(?:put|show) (?:the |my )?(?:two )?windows side by side$",
                   r"^(?:make|let) (?:the |this )?window (?:fill|take up) (?:the |my )?(?:whole |entire )?screen$"],
         examples=(["make my terminal half my screen", "make a split layout on the screen", "put this window on the left",
                    "move safari to the right half", "split the screen", "put the windows side by side", "snap xcode left",
                    "make the window fill the screen"], ["I want the terminal and browser next to each other"])),
    Tool("mac.brightness", "change the screen brightness", brightness,
         [Param("level", "integer", "brightness in percent, 0 to 100, if a number was said")],
         risk="local", needs=r"\b(?:bright|dim|darker|screen)",
         triggers=[r"^(?:turn |set |make )?(?:the )?(?:screen |display )?brightness\b.*$",
                   r"^(?:make (?:the )?screen |screen )?(?:brighter|dimmer|darker)$", r"^dim (?:the )?screen$"],
         examples=(["turn brightness up", "make the screen brighter", "dim the screen", "brightness to 50%",
                    "screen darker", "max brightness", "lower the brightness a bit", "set brightness to 30 percent"],
                   ["it's too bright in here", "I can't see the screen, brighten it"]), spoken=True),
    Tool("mac.do_not_disturb", "turn Do Not Disturb on or off", do_not_disturb,
         [Param("on", "boolean", "true to turn it on, false to turn it off")],
         risk="local", needs=r"\b(?:disturb|focus|dnd|notifications?|silence)",
         triggers=[r"^(?:turn |switch )?(?:on |off )?(?:do not disturb|dnd|focus mode)(?: on| off)?$",
                   r"^(?:silence|mute) (?:my )?notifications$"],
         examples=(["turn on do not disturb", "do not disturb off", "enable focus mode", "silence notifications",
                    "dnd on", "stop notifications for a while", "turn off do not disturb", "focus mode on"],
                   ["I don't want any pings right now", "let notifications through again"]), spoken=True),
    Tool("mac.lock_screen", "lock the screen", lock_screen, risk="local", confirm="always",
         needs=r"\block",
         triggers=[r"^lock (?:the |my )?(?:screen|mac|computer|laptop)$"],
         examples=(["lock the screen", "lock my mac", "lock the computer", "lock my laptop", "lock screen now",
                    "lock it", "please lock my screen", "lock the mac"], ["I'm stepping away, lock up"])),
    Tool("mac.sleep", "put the Mac to sleep", sleep_mac, risk="local", confirm="always",
         needs=r"\bsleep",
         triggers=[r"^(?:put )?(?:the |my )?(?:mac|computer|laptop) to sleep$", r"^sleep (?:the |my )?(?:mac|computer)$"],
         examples=(["put the mac to sleep", "sleep the computer", "put my laptop to sleep", "go to sleep mac",
                    "sleep now", "put the computer to sleep", "make the mac sleep", "sleep my mac"],
                   ["I'm done for the night, put it to sleep"])),
    Tool("app.frontmost", "say which app is in front", frontmost, risk="read",
         triggers=[r"^(?:what|which) app (?:is|am i) (?:in front|open|using|on)\b.*$"],
         examples=(["which app is in front", "what app am I using", "which app is open", "what app is this",
                    "which application is active", "what's in front", "which app has focus", "what am I in"],
                   ["tell me the app I'm in"]), spoken=True),
]
