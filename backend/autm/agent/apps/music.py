"""Apple Music through its AppleScript dictionary."""

from __future__ import annotations

from .. import osa
from .base import AppAdapter, Ctx, Intent

APP = 'tell application "Music"'


async def _tell(command: str) -> str:
    return await osa.run(f"{APP} to {command}")


async def favourites(ctx: Ctx) -> str:
    # the smart playlist is "Favourite Songs" or "Favorite Songs" depending on region
    await osa.run(f'{APP}\nif exists playlist "Favorite Songs" then\nplay playlist "Favorite Songs"\n'
                  f'else\nplay playlist "Favourite Songs"\nend if\nend tell')
    return "Playing your favourite songs"


async def playlist(ctx: Ctx) -> str:
    name = await ctx.param("name", "the playlist name")
    if not name:
        return "Which playlist?"
    await _tell(f"play playlist {osa.quote(name)}")
    return f"Playing {name}"


async def play(ctx: Ctx) -> str:
    await _tell("play")
    return "Playing"


async def pause(ctx: Ctx) -> str:
    await _tell("pause")
    return "Paused"


async def next_track(ctx: Ctx) -> str:
    await _tell("next track")
    return "Skipped"


async def now_playing(ctx: Ctx) -> str:
    out = await osa.run(f'{APP}\nif player state is stopped then return ""\n'
                        'return (name of current track) & " by " & (artist of current track)\nend tell')
    return f"Now playing {out}" if out else "Nothing is playing"


MUSIC = AppAdapter(
    name="Music",
    bundle_ids=("com.apple.Music",),
    aliases=("apple music",),
    intents=[
        Intent("favourites", "play my favourite songs", favourites, [r"\b(liked|favou?rite|loved) songs\b"]),
        Intent("playlist", "play a playlist by name", playlist, [r"\bplay (?:the |my )?(?P<name>.+?) playlist\b",
                                                                  r"\bplaylist (?:called |named )?(?P<name>.+)$"]),
        Intent("pause", "pause the music", pause, [r"^(pause|stop)( (the )?music)?$"]),
        Intent("next", "skip to the next song", next_track, [r"\b(next|skip)( (song|track))?\b"]),
        Intent("now_playing", "say what song is playing", now_playing, [r"\bwhat('?s| is) (playing|this song)\b"]),
        Intent("play", "resume playing music", play, [r"^(play|resume)( (the )?music)?$"]),
    ],
)
