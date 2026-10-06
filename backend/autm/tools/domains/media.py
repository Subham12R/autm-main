"""Music and video, whichever player you use: "play some music", "stop the Spotify music", "pause the
video", "create a playlist". Spotify first when it's running (or named), then Music; a YouTube video
in the browser in front pauses / plays with its own shortcut (k)."""

from __future__ import annotations

import asyncio
import re

from ...agent import osa
from ..spec import Tool
from .common import Ctx, WidgetFailure

PLAYERS = ("Spotify", "Music")


async def _state(app: str) -> str:
    try:
        return await osa.run(f'if application "{app}" is running then tell application "{app}" to return player state as text')
    except osa.OsaError:
        return ""


async def _player(task: str, want_playing: bool = False) -> str | None:
    """The named player, else the one playing, else one that's running (Spotify first)."""
    if re.search(r"\bspotify\b", task, re.I):
        return "Spotify"
    if re.search(r"\b(?:apple music|music app|itunes)\b", task, re.I):
        return "Music"
    states = {p: await _state(p) for p in PLAYERS}
    for p in PLAYERS:
        if states[p] == "playing":
            return p
    if want_playing:
        return None
    for p in PLAYERS:
        if states[p] in ("paused", "stopped"):
            return p
    return None


async def _front_youtube() -> bool:
    try:
        title = await osa.run('tell application "System Events" to get name of front window of (first process whose frontmost is true)')
    except osa.OsaError:
        return False
    return "youtube" in title.lower()


async def play(ctx: Ctx) -> str:
    app = await _player(ctx.task)
    if app is None:                                         # nothing running: Spotify, from where you left off
        app = "Spotify"
        await osa.run('tell application "Spotify" to activate')
        await asyncio.sleep(2.5)
    await osa.run(f'tell application "{app}" to play')
    await asyncio.sleep(0.6)
    if await _state(app) != "playing" and app == "Spotify":   # nothing queued: your Liked Songs
        await osa.run('tell application "Spotify" to play track "spotify:collection:tracks"')
        return "Playing your Liked Songs"
    return f"Playing in {app}"


async def pause(ctx: Ctx) -> str:
    from .browser import pause_browser_media
    in_browser = bool(re.search(r"\b(?:youtube|video|browser|tab|dia|safari|chrome)\b", ctx.task, re.I))
    app = None if in_browser else await _player(ctx.task, want_playing=True)
    if app is not None:
        await osa.run(f'tell application "{app}" to pause')
        return f"Paused {app}"
    if await pause_browser_media():                         # a video or song in any tab, in front or not
        return "Paused the video" if in_browser else "Paused the browser"
    if await _front_youtube() and ctx.control is not None:
        await ctx.control.key("k")                          # YouTube's play / pause
        return "Paused the video"
    if in_browser and (app := await _player(ctx.task, want_playing=True)):
        await osa.run(f'tell application "{app}" to pause')
        return f"Paused {app}"
    raise WidgetFailure("Nothing is playing")


async def video_toggle(ctx: Ctx) -> str:
    if ctx.control is None or not await _front_youtube():
        raise WidgetFailure("Open the video first")
    await ctx.control.key("k")
    return "Done"


# "a playlist of dhh tracks", "a playlist with lo-fi songs", "a playlist called gym": more than an empty playlist
_PLAYLIST_OF = re.compile(r"\bplaylist\s+(?P<how>of|with|for|full of|called|named)\s+(?P<what>.{2,80}?)\s*(?:on|in)?\s*(?:spotify)?$", re.I)


def playlist_goal(task: str) -> str | None:
    """Autopilot's goal when the request says what goes in the playlist, else None."""
    m = _PLAYLIST_OF.search(task.strip(" .!?"))
    if not m:
        return None
    what = re.sub(r"\b(?:songs?|tracks?|music)$", "", m.group("what"), flags=re.I).strip() or m.group("what")
    name = what.upper() if len(what) <= 4 else what.title()          # "DHH", "Lo-Fi Beats"
    if m.group("how").lower() in ("called", "named"):
        return (f"In the Spotify app, make a new playlist (cmd+n) and rename it “{what}”. "
                "Stop with done once it has that name.")
    return (f"In the Spotify app, make a new playlist (cmd+n) and rename it “{name}”. Then search Spotify for "
            f"{what} songs and add 10 popular ones to that playlist (each song's ⋯ menu › Add to playlist › that "
            "playlist). Stop with done and how many songs it has.")


async def new_playlist(ctx: Ctx) -> str:
    if (goal := playlist_goal(ctx.task)) and ctx.skill is not None:   # it says what goes in: Autopilot fills it
        return await ctx.skill("autopilot", {"goal": goal})
    await osa.run('tell application "Spotify" to activate')
    await asyncio.sleep(1.2)
    if ctx.control is None:
        raise WidgetFailure("I can't use Spotify from here")
    await ctx.control.key("cmd+n", app="com.spotify.client")
    return "Made a new playlist in Spotify. Rename it there, then say “play <song>” to fill it"


_MUSIC = r"(?:the |my |some |a |any )?(?:spotify |apple |youtube )?(?:music|songs?|tracks?|playlist|playback|tunes)"
TOOLS = [
    Tool("media.play", "play or resume music in the player you use", play, risk="local",
         needs=r"\b(?:play|resume|start|continue|unpause|put on|turn on)",
         triggers=[rf"^(?:play|start|resume|continue|put on|turn on)(?: me)? {_MUSIC}(?: (?:in|on) (?:spotify|music|apple music))?(?: please)?$",
                   r"^(?:start|resume|play) (?:my )?spotify(?: music| songs?)?$",
                   r"^(?:play|start|resume) (?:the |my )?(?:song|music)s? (?:that )?i have (?:in|on) (?:my )?spotify.*$",
                   r"^play (?:my )?spotify songs?$"],
         examples=(["play some music", "play me a music", "start the music in spotify", "resume my music", "play my spotify songs",
                    "put on some tunes", "play the song that I have in my spotify", "continue the music"],
                   ["get some music going"]), spoken=False),
    Tool("media.pause", "stop or pause the music (or the YouTube video)", pause, risk="local",
         needs=r"\b(?:stop|pause|halt|turn off|kill|silence)",
         triggers=[rf"^(?:stop|pause|halt|turn off|kill)(?: the)? {_MUSIC}(?: (?:that'?s|which is) playing.*| in the background| please)?$",
                   r"^(?:stop|pause) (?:spotify|apple music)$", r"^(?:stop|pause|turn off) the (?:video|youtube video)$"],
         examples=(["stop the spotify music", "pause the music", "stop the music that's playing in the background", "stop spotify",
                    "turn off the music", "pause the song", "kill the music", "stop the youtube video"],
                   ["make the music stop"])),
    Tool("media.video", "play or pause the YouTube video in front", video_toggle, risk="local",
         needs=r"\bvideo\b", triggers=[r"^(?:play|resume|pause|unpause) (?:the |this )?(?:youtube )?video$"],
         examples=(["pause the video", "play the video", "resume the video", "pause this video", "unpause the video",
                    "play the youtube video", "pause the youtube video", "resume this video"], ["hold the video"])),
    Tool("media.new_playlist", "create a new playlist in Spotify", new_playlist, risk="local",
         needs=r"\bplaylist\b",
         triggers=[r"^(?:open spotify and )?(?:create|make|start|add) (?:me )?(?:a |an )?(?:new )?playlist\b.*$"],
         examples=(["create a playlist in spotify", "open spotify and create a playlist for me", "make a new playlist",
                    "start a playlist", "create a new spotify playlist", "add a playlist", "make me a playlist", "new playlist"],
                   ["set up a fresh playlist"])),
]
