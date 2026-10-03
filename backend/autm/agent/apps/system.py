"""Mac-wide controls that work whatever app is in front."""

from __future__ import annotations

from .. import osa
from .base import AppAdapter, Ctx, Intent


async def volume(ctx: Ctx) -> str:
    if level := ctx.group("level"):
        await osa.run(f"set volume output volume {max(0, min(100, int(level)))}")
        return f"Volume {level}%"
    up = ctx.group("dir") in ("up", "louder")
    await osa.run(f"set volume output volume ((output volume of (get volume settings)) {'+' if up else '-'} 12)")
    return "Turned it up" if up else "Turned it down"


async def mute(ctx: Ctx) -> str:
    on = ctx.group("un") is None
    await osa.run(f"set volume output muted {'true' if on else 'false'}")
    return "Muted" if on else "Unmuted"


async def dark_mode(ctx: Ctx) -> str:
    state = ctx.group("state")
    value = {"on": "true", "off": "false"}.get(state or "", "not dark mode")
    await osa.run(f'tell application "System Events" to tell appearance preferences to set dark mode to {value}')
    return "Switched the appearance"


async def shortcut(ctx: Ctx) -> str:
    name = await ctx.param("name", "the name of the Shortcut to run")
    if not name:
        return "Which shortcut?"
    await osa.run(f'tell application "Shortcuts Events" to run shortcut {osa.quote(name)}', timeout=30)
    return f"Ran the {name} shortcut"


SYSTEM = AppAdapter(
    name="Mac",
    bundle_ids=(),
    always=True,
    intents=[
        Intent("volume", "change the Mac's volume", volume,
               [r"\b(?:mac |system )?volume (?:to )?(?P<level>\d{1,3})\b", r"\b(?:turn|volume) (?:it |the volume )?(?P<dir>up|down)\b"]),
        Intent("mute", "mute or unmute the Mac", mute, [r"^(?P<un>un)?mute( (the )?(mac|sound|audio))?$"]),
        Intent("dark_mode", "switch dark mode", dark_mode, [r"\bdark mode(?: (?P<state>on|off))?\b"]),
        # a Shortcut can do anything (send messages, delete files), so it always asks first
        Intent("shortcut", "run one of my Shortcuts", shortcut, [r"\brun (?:the |my )?(?P<name>.+?) shortcut\b"],
               risky=True),
    ],
)
