"""Mac-wide controls that work whatever app is in front."""

from __future__ import annotations

from .. import osa
from .base import VOLUME_TRIGGER, AppAdapter, Ctx, Intent, volume_change
from .notch import own_level

STEP = 12


async def volume(ctx: Ctx) -> str:
    change = await volume_change(ctx)
    if change is None:
        return "Okay, I left the volume as it was"
    value = str(change.level) if change.level is not None else \
        f"{'+' if change.direction > 0 else '-'}{change.step or STEP}"
    if done := await own_level(ctx, "volume", value):         # Autm's own bar in the notch
        return done
    if change.level is not None:                              # fallback: macOS (shows its own overlay)
        target = change.level
    else:
        current = int(await osa.run("output volume of (get volume settings)") or 50)
        target = max(0, min(100, current + change.direction * (change.step or STEP)))
    await osa.run(f"set volume output volume {target}" + (" without output muted" if target > 0 else ""))
    return f"Volume {target}%"


async def mute(ctx: Ctx) -> str:
    on = ctx.group("un") is None
    if done := await own_level(ctx, "volume", "mute" if on else "unmute"):
        return done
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
        Intent("volume", "change the Mac's volume", volume, [VOLUME_TRIGGER]),
        Intent("mute", "mute or unmute the Mac", mute, [r"^(?P<un>un)?mute(?: (?:the |my |all (?:the )?)?(?:mac|sound|audio|volume|speakers?|computer|laptop|everything))?$"]),
        Intent("dark_mode", "switch dark mode", dark_mode, [r"\bdark mode(?: (?P<state>on|off))?\b"]),
        # a Shortcut can do anything (send messages, delete files), so it always asks first
        Intent("shortcut", "run one of my Shortcuts", shortcut, [r"\brun (?:the |my )?(?P<name>.+?) shortcut\b"],
               risky=True),
    ],
)
