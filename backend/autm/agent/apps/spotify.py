"""Spotify through its AppleScript dictionary and spotify: URIs."""

from __future__ import annotations

from urllib.parse import quote as urlquote

from .. import osa
from .base import VOLUME_TRIGGER, AppAdapter, Ctx, Intent, volume_change

APP = 'tell application "Spotify"'


async def _tell(command: str) -> str:
    return await osa.run(f"{APP} to {command}")


async def liked(ctx: Ctx) -> str:
    await _tell('play track "spotify:collection:tracks"')
    return "Playing your Liked Songs"


async def play(ctx: Ctx) -> str:
    await _tell("play")
    return "Playing"


async def pause(ctx: Ctx) -> str:
    await _tell("pause")
    return "Paused"


async def next_track(ctx: Ctx) -> str:
    await _tell("next track")
    return "Skipped"


async def previous_track(ctx: Ctx) -> str:
    await _tell("previous track")
    return "Went back a track"


async def now_playing(ctx: Ctx) -> str:
    out = await osa.run(f'{APP}\nif player state is stopped then return ""\n'
                        'return (name of current track) & " by " & (artist of current track)\nend tell')
    return f"Now playing {out}" if out else "Nothing is playing"


async def volume(ctx: Ctx) -> str:
    change = await volume_change(ctx)
    if change is None:
        return "Okay, I left Spotify's volume as it was"
    if change.level is not None:
        target = change.level
    else:
        current = int(await osa.run(f"{APP} to get sound volume") or 50)
        target = max(0, min(100, current + change.direction * (change.step or 15)))
    await _tell(f"set sound volume to {target}")
    return f"Spotify volume {target}%"


async def shuffle(ctx: Ctx) -> str:
    on = ctx.group("state") != "off"
    await _tell(f"set shuffling to {'true' if on else 'false'}")
    return f"Shuffle {'on' if on else 'off'}"


async def search_and_play(ctx: Ctx) -> str:
    """Spotify's AppleScript can't search, so open the search page; the click comes after."""
    query = await ctx.param("query", "the song, artist, album or playlist to play")
    if not query:
        query = await ctx.ask("What should I play?", None)
        if not query:
            return "Okay, nothing then"
    await osa.open_url(f"spotify:search:{urlquote(query)}")
    return f"Searching Spotify for {query}"


SPOTIFY = AppAdapter(
    name="Spotify",
    bundle_ids=("com.spotify.client",),
    intents=[
        Intent("liked", "play my liked songs", liked, [r"\b(liked|saved|favou?rite) songs\b", r"\bmy likes\b"]),
        Intent("pause", "pause the music", pause, [r"^(pause|stop)( (the )?(music|song|spotify|playback))?$"]),
        Intent("next", "skip to the next song", next_track, [r"\b(next|skip)( (song|track))?\b"]),
        Intent("previous", "go back to the previous song", previous_track, [r"\b(previous|last|go back a) (song|track)\b"]),
        Intent("now_playing", "say what song is playing", now_playing, [r"\bwhat('?s| is) (playing|this song)\b"]),
        # only when you say "Spotify": plain "volume up" is the Mac's volume, even with Spotify in front
        Intent("volume", "change Spotify's own volume", volume, [VOLUME_TRIGGER], named_only=True),
        Intent("shuffle", "turn shuffle on or off", shuffle, [r"\bshuffle( (?P<state>on|off))?\b"]),
        Intent("search", "play a particular song, artist, album or playlist", search_and_play,
               [r"\bplay (?P<query>(?!my liked|liked|music\b|spotify\b|a song\b|songs?\b|some(?:thing| music)\b).+?)(?: on spotify)?$"]),
        Intent("play", "resume playing music", play, [r"^(play|resume)( (the )?(music|spotify))?$"]),
    ],
)
