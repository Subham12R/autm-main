"""Spotify through its AppleScript dictionary and spotify: URIs."""

from __future__ import annotations

from urllib.parse import quote as urlquote

from .. import osa
from .base import AppAdapter, Ctx, Intent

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
    level = ctx.group("level")
    if level is None:
        direction = "+ 15" if ctx.group("dir") in ("up", "louder") else "- 15"
        await osa.run(f"{APP} to set sound volume to (sound volume {direction})")
        return "Turned it up" if direction.startswith("+") else "Turned it down"
    await _tell(f"set sound volume to {max(0, min(100, int(level)))}")
    return f"Spotify volume {level}%"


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
        Intent("volume", "change the volume", volume,
               [r"\bvolume (to )?(?P<level>\d{1,3})\b", r"\b(turn it|volume) (?P<dir>up|down)\b", r"\b(?P<dir>louder|quieter)\b"]),
        Intent("shuffle", "turn shuffle on or off", shuffle, [r"\bshuffle( (?P<state>on|off))?\b"]),
        Intent("search", "play a particular song, artist, album or playlist", search_and_play,
               [r"\bplay (?P<query>(?!my liked|liked|music\b|spotify\b|a song\b|songs?\b|some(?:thing| music)\b).+?)(?: on spotify)?$"]),
        Intent("play", "resume playing music", play, [r"^(play|resume)( (the )?(music|spotify))?$"]),
    ],
)
