"""The rest of the everyday catalog: liking the song, lyrics, free time, clipboard history,
screenshots, keeping the Mac awake."""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

from ...agent import osa
from ...agent.apps.notch import parse_duration
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, widget


async def like(ctx: Ctx) -> str:
    """Music can favorite the current song; Spotify has no scripting for Like, so say so."""
    if await osa.run('if application "Music" is running then tell application "Music" to return player state as text') in ("playing", "paused"):
        name = await osa.run('tell application "Music"\n set favorited of current track to true\n return name of current track\nend tell')
        return f"Added “{name}” to your favourites"
    if await osa.run('if application "Spotify" is running then tell application "Spotify" to return player state as text') in ("playing", "paused"):
        raise WidgetFailure("Spotify doesn't let other apps like songs. Tap the ♡ in Spotify")
    raise WidgetFailure("Nothing is playing")


async def lyrics(ctx: Ctx) -> str:
    return await widget(ctx, "music", "show", value="lyrics")


async def free_time(ctx: Ctx) -> str:
    from ...agent.apps.notch import parse_event
    ev = parse_event(f"x {ctx.args.get('day') or ctx.task}")
    at = ev.start.timestamp() if ev.start else time.time()
    minutes = ctx.args.get("minutes") or ((parse_duration(ctx.task) or 0) / 60) or None
    return await widget(ctx, "calendar", "show", at=at, minutes=minutes, value="free")


async def clipboard_history(ctx: Ctx) -> str:
    return await widget(ctx, "clipboard", "show", seconds=ctx.args.get("count"))


async def clipboard_restore(ctx: Ctx) -> str:
    n = ctx.args.get("index")
    if n is None and (m := re.search(r"\b(\d+|second|third|fourth|fifth|previous|last)\b", ctx.task, re.I)):
        n = {"previous": 2, "last": 2, "second": 2, "third": 3, "fourth": 4, "fifth": 5}.get(m.group(1).lower()) or int(m.group(1))
    return await widget(ctx, "clipboard", "set", seconds=float(n or 2))


async def screenshot(ctx: Ctx) -> str:
    """The whole screen to the Desktop (or the clipboard if asked), with no sound."""
    to_clipboard = bool(re.search(r"\bclipboard|copy\b", ctx.task, re.I))
    out = Path.home() / "Desktop" / time.strftime("Screenshot %Y-%m-%d at %H.%M.%S.png")
    args = ["-x", "-c"] if to_clipboard else ["-x", str(out)]
    p = await asyncio.create_subprocess_exec("/usr/sbin/screencapture", *args,
                                             stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await asyncio.wait_for(p.communicate(), 15)
    if p.returncode != 0:
        raise WidgetFailure("Allow Screen Recording for Autm to take screenshots")
    return "Screenshot copied" if to_clipboard else "Screenshot saved to your Desktop"


_awake: asyncio.subprocess.Process | None = None


async def keep_awake(ctx: Ctx) -> str:
    """`caffeinate` for a while (an hour if not said); "let it sleep" ends it."""
    global _awake
    if _awake and _awake.returncode is None:
        _awake.terminate()
        _awake = None
    if re.search(r"\b(?:stop|off|let (?:it|the mac) sleep|allow sleep)\b", ctx.task, re.I):
        return "Your Mac can sleep again"
    seconds = ctx.args.get("minutes") and int(ctx.args["minutes"]) * 60 or parse_duration(ctx.task) or 3600
    _awake = await asyncio.create_subprocess_exec("/usr/bin/caffeinate", "-di", "-t", str(int(seconds)),
                                                  stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    minutes = int(seconds) // 60
    return f"Keeping your Mac awake for {minutes // 60} hour{'s' if minutes >= 120 else ''}" if minutes % 60 == 0 \
        else f"Keeping your Mac awake for {minutes} minutes"


TOOLS = [
    Tool("music.like", "like or favourite the song that's playing", like, risk="account",
         needs=r"\b(?:like|love|favou?rite|heart|save)",
         triggers=[r"^(?:like|love|heart|favou?rite|save) (?:this|the|that) (?:song|track)$", r"^i (?:like|love) this song$",
                   r"^add (?:this|the) song to (?:my )?(?:favou?rites|liked songs)$"],
         examples=(["like this song", "favourite this track", "I love this song", "heart this song", "save this song",
                    "add this song to my favourites", "love this track", "like the song that's playing"],
                   ["this one's a keeper, mark it"]), spoken=True),
    Tool("music.lyrics", "show the lyrics of the song that's playing", lyrics, risk="read",
         triggers=[r"^(?:show|open|display)(?: me)? (?:the )?lyrics\b.*$", r"^(?:what are )?the lyrics(?: of this song)?$",
                   r"^lyrics$"],
         examples=(["show the lyrics", "lyrics", "show me the lyrics of this song", "open lyrics", "what are the lyrics",
                    "display the lyrics", "the lyrics please", "lyrics for this song"], ["I want to sing along"])),
    Tool("calendar.free_time", "find when I'm free on a day", free_time,
         [Param("day", description="the day as said, today if not said"),
          Param("minutes", "integer", "how long a gap is needed, if said")], risk="read",
         needs=r"\b(?:free|open|available|gap|slot|squeeze|fit in|busy|room)",
         triggers=[r"^when (?:am i|are we) (?:free|available)\b.*$", r"^(?:do i have|find(?: me)?) (?:any )?(?:free time|a free slot|an? (?:\d+ minute |hour )?(?:gap|slot))\b.*$",
                   r"^(?:am i|are we) free (?:today|tomorrow|on \w+|at .+)$"],
         examples=(["when am I free today", "do I have free time tomorrow", "find me a 30 minute slot on friday",
                    "am I free at 3", "when am I available tomorrow", "find a free hour today", "do I have a gap this afternoon",
                    "any free time on monday"], ["can I squeeze in a call today"]), spoken=True),
    Tool("clipboard.history", "show what I copied recently", clipboard_history,
         [Param("count", "integer", "how many recent copies")], risk="read",
         triggers=[r"^(?:show|list)(?: me)? (?:my )?(?:clipboard history|recent(?:ly)? cop(?:ies|ied))\b.*$",
                   r"^what (?:did|have) i copy(?: before| earlier| recently)\b.*$"],
         examples=(["show my clipboard history", "what did I copy earlier", "recent copies", "list my clipboard history",
                    "show me what I copied recently", "clipboard history", "what have I copied before", "my last few copies"],
                   ["I copied a link an hour ago, where is it"]), spoken=True),
    Tool("clipboard.restore", "put something I copied earlier back on the clipboard", clipboard_restore,
         [Param("index", "integer", "which copy: 2 for the one before the latest")], risk="local",
         needs=r"\b(?:copy|clipboard|copied|paste|back)",
         triggers=[r"^(?:copy|put) (?:back )?(?:the )?(?:previous|second|third|\d+(?:st|nd|rd|th)?) (?:thing i copied|copy|clipboard item)(?: back)?$",
                   r"^(?:restore|bring back) (?:my |the )?(?:previous|last) (?:copy|clipboard)$"],
         examples=(["copy the previous thing I copied", "restore my previous clipboard", "put the second copy back",
                    "bring back the last clipboard", "copy the third clipboard item", "restore the previous copy",
                    "put the previous thing I copied back", "get my last copy back"], ["I need what I copied before this"])),
    Tool("mac.screenshot", "take a screenshot", screenshot, risk="local",
         needs=r"\b(?:screenshot|screen ?shot|capture|grab|snap)",
         triggers=[r"^(?:take|grab|capture) (?:a )?(?:screenshot|screen shot|screen capture)(?: to (?:the |my )?clipboard)?$",
                   r"^screenshot(?: (?:this|it|the screen))?$", r"^(?:capture|grab) (?:the|my) screen$"],
         examples=(["take a screenshot", "screenshot", "grab a screenshot", "capture the screen", "take a screenshot to the clipboard",
                    "screenshot this", "take a screen capture", "grab my screen"], ["snap what's on my screen"])),
    Tool("mac.keep_awake", "keep the Mac awake for a while (or let it sleep again)", keep_awake,
         [Param("minutes", "integer", "how long, if said")], risk="local", needs=r"\b(?:awake|sleep|caffeinate|on)",
         triggers=[r"^(?:keep|stay) (?:the |my )?(?:mac|computer|laptop|screen)? ?awake\b.*$", r"^(?:don't|do not) (?:let (?:the |my )?(?:mac|computer|screen) )?sleep\b.*$",
                   r"^caffeinate\b.*$", r"^(?:let (?:it|the mac|my mac) sleep|allow sleep|stop keeping (?:it|the mac) awake)$"],
         examples=(["keep my mac awake", "keep the screen awake for 2 hours", "don't let the mac sleep", "caffeinate for 30 minutes",
                    "stay awake", "keep the laptop awake during the download", "let my mac sleep", "stop keeping it awake"],
                   ["I'm presenting, don't let the screen go dark"])),
]
