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


TOOLS = [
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
