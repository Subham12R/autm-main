"""Spotify through its AppleScript dictionary and spotify: URIs."""

from __future__ import annotations

import asyncio
import difflib
import re
import time
from dataclasses import dataclass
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


# MARK: search -> play

BUNDLE = "com.spotify.client"
_LOUD = re.compile(r"\s+(?:in|at|on|with)\s+(?:full|max(?:imum)?)\s+(?:sound|volume)\b|\s+(?:really\s+)?loud(?:ly)?$", re.I)
_FILLER_WORDS = re.compile(r"^(?:the\s+)?(?:song|track|music)\s+(?:called\s+|named\s+)?|^(?:something|anything)\s+by\s+", re.I)
_ROW_TITLE = re.compile(r"\bPlay (?P<title>.+?) by (?P<artists>.+?)(?=\s+(?:Add to|More options|\d+:\d\d)|$)")


def clean_query(raw: str) -> tuple[str, bool]:
    """'rak lo tum chupake by arpit bala in full sound' -> ('rak lo tum chupake by arpit bala', loud=True)."""
    loud = bool(_LOUD.search(raw))
    q = _LOUD.sub("", raw)
    q = re.sub(r"\s+(?:on|in|from|using)\s+spotify$", "", q, flags=re.I)
    q = _FILLER_WORDS.sub("", q.strip())
    return q.strip(" .!?\"'“”"), loud


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


_VARIANT = re.compile(r"\b(?:instrumental|karaoke|remix|cover|lo-?fi|slowed|reverb|sped up|acoustic|live|version)\b", re.I)


@dataclass
class Result:
    row_id: str
    title: str
    artists: str = ""
    episode: bool = False          # a podcast episode listed among the songs


def _score(query: str, r: Result) -> float:
    """How well a result fits what was said (speech spells names its own way, so fuzzy). Songs beat
    podcast episodes; instrumental/remix/cover versions only win if you asked for one."""
    q_title, _, q_artist = query.lower().partition(" by ")
    s = difflib.SequenceMatcher(None, _squash(q_title), _squash(r.title)).ratio()
    if q_artist and r.artists:
        s += 0.5 * max((difflib.SequenceMatcher(None, _squash(q_artist), _squash(a)).ratio()
                        for a in r.artists.split(",")), default=0)
    if r.episode:
        s -= 0.6
    if _VARIANT.search(r.title) and not _VARIANT.search(query):
        s -= 0.3
    return s


def read_results(els) -> list[Result]:
    """Song rows of the search page. A row is labelled with its title; its cells (context
    "… › Search results › <title>") hold the artist links and the episode/liked-songs buttons."""
    results: list[Result] = []
    for e in els:
        if e.kind != "row" or "Search results" not in e.context or not e.label:
            continue
        if m := _ROW_TITLE.search(e.label):                  # older layout: "Play X by Y …"
            title = m["title"].strip()
            results.append(Result(e.id, title, m["artists"].split(f" {title}")[0].strip()))
        else:
            results.append(Result(e.id, re.sub(r"^\d+\s+", "", e.label).strip()))
    for r in results:
        inside = [e for e in els if e.context.endswith(f"› {r.title}") or e.context.endswith(f"› {r.title[:40]}")]
        r.artists = r.artists or ", ".join(dict.fromkeys(e.label for e in inside if e.kind == "link" and e.label
                                                         and e.label != r.title))
        r.episode = any(e.label == "Add to Your Episodes" for e in inside)
    return results


async def _results(ctx: Ctx, wait: float = 6.0) -> list[Result]:
    from ...perception.snapshot import elements
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait
    while True:
        tree = await ctx.control.get_tree(BUNDLE, max_nodes=800)
        rows = read_results(elements(tree, include_text=True, include_disabled=True))
        if rows or loop.time() > deadline:
            return rows
        await asyncio.sleep(0.4)


async def _now_playing() -> str:
    return await osa.run(f'{APP}\nif player state is playing then return name of current track\nreturn ""\nend tell')


async def _play_row(ctx: Ctx, row_id: str, title: str) -> bool:
    """Double-click the row near its left edge (its middle is the album link), then check that
    Spotify really is playing that title; one fallback: select it and press Return."""
    before = await _now_playing()
    await ctx.control.click(row_id, count=2, anchor="leading")
    for attempt in range(2):
        for _ in range(8):
            await asyncio.sleep(0.35)
            now = await _now_playing()
            if _squash(title)[:12] and _squash(title)[:12] in _squash(now):
                return True
            if now and now != before:              # a playlist or album row starts its first song, not "title"
                return True
        if attempt == 0:
            await ctx.control.click(row_id)
            await ctx.control.key("return", app=BUNDLE)
    return False


# the last search, so "play it" right after picks from the same results (or searches again); 3 minutes, like
# the other follow-ups
_last_query = ""
_last_at = 0.0


def search_text(query: str) -> str:
    """What goes in Spotify's search box: "4 khapeetar by gargi" -> "4 khapeetar gargi". Spotify matches words,
    and a literal "by" can leave the Songs section empty; scoring still splits title and artist on " by "."""
    return re.sub(r"\s+by\s+", " ", query, flags=re.I).strip()


async def _search(query: str) -> None:
    await osa.open_url(f"spotify:search:{urlquote(search_text(query))}")


async def _play_best(ctx: Ctx, query: str) -> str:
    rows = await _results(ctx)
    title = query.lower().partition(" by ")[0].strip()
    if not rows and query and title and title != search_text(query).lower():
        await _search(title)                                # the song's name alone, then pick by artist
        rows = await _results(ctx)
    if not rows:
        return f"Searched Spotify for {query}, but no songs showed up" if query else \
            "I don't see any songs on Spotify's search page. Say “play” and the song's name"
    # Spotify ranks its best match first: a small penalty per position breaks near-ties its way
    best = max(rows[:8], key=lambda r: _score(query, r) - 0.03 * rows.index(r)) if query else \
        next((r for r in rows if not r.episode), rows[0])
    await ctx.progress(f"Playing {best.title}"[:40])
    if await _play_row(ctx, best.row_id, best.title):
        by = f" by {best.artists.split(',')[0]}" if best.artists else ""
        return f"Playing {best.title}{by}"
    return f"Found {best.title}, but Spotify didn't start it. Try double-clicking it"


async def search_and_play(ctx: Ctx) -> str:
    """Spotify's AppleScript can't search: open the search page, then play the best-matching song."""
    raw = await ctx.param("query", "the song, artist, album or playlist to play")
    if not raw:
        raw = await ctx.ask("What should I play?", None)
        if not raw:
            return "Okay, nothing then"
    query, loud = clean_query(raw)
    global _last_query, _last_at
    _last_query, _last_at = query, time.monotonic()
    await _search(query)
    if ctx.control is None:
        return f"Searching Spotify for {query}"
    await ctx.progress(f"Finding {query}"[:40])
    result = await _play_best(ctx, query)
    if loud and result.startswith("Playing"):
        await _tell("set sound volume to 100")
        result += ", at full volume"
    return result


async def play_result(ctx: Ctx) -> str:
    """'play it' / 'play the song' after a search: the top song on the search page."""
    if ctx.control is None:
        return await play(ctx)
    if _last_query and time.monotonic() - _last_at < 180:   # the search you just made: same query, fresh look
        rows = await _results(ctx, wait=1.5)
        if not rows:
            await _search(_last_query)
        return await _play_best(ctx, _last_query)
    return await _play_best(ctx, "")


SPOTIFY = AppAdapter(
    name="Spotify",
    bundle_ids=("com.spotify.client",),
    # "play <a song>" means Spotify unless another app is named or in front
    claims=(r"^play\s+(?!(?:the\s+)?(?:video|movie|game|it|this|that)\b)(?!.*\b(?:youtube|videos?|shorts|shots|tab|browser)\b)\S.{2,}$",),
    intents=[
        Intent("liked", "play my liked songs", liked, [r"\b(liked|saved|favou?rite) songs\b", r"\bmy likes\b"]),
        Intent("pause", "pause the music", pause, [r"^(pause|stop)( (the )?(music|song|spotify|playback))?$"]),
        Intent("next", "skip to the next song", next_track, [r"\b(next|skip)( (song|track))?\b"]),
        Intent("previous", "go back to the previous song", previous_track, [r"\b(previous|last|go back a) (song|track)\b"]),
        Intent("now_playing", "say what song is playing", now_playing, [r"\bwhat('?s| is) (playing|this song)\b"]),
        Intent("shuffle", "turn shuffle on or off", shuffle, [r"\bshuffle( (?P<state>on|off))?\b"]),
        Intent("play_result", "play the song in the search results", play_result,
               [r"\bplay the (?:top|first) (?:search )?result\b"]),
        Intent("search", "play a particular song, artist, album or playlist", search_and_play,
               [r"\bplay (?P<query>(?!.*\b(?:youtube|videos?|shorts|shots|browser|tab)\b)(?!my liked|liked|music\b|spotify\b|a song\b|songs?\b|some(?:thing| music)\b"
                r"|it$|this$|that$|the (?:song|track|music)$|(?:this|that) (?:song|track)$).+?)(?: on spotify)?$",
                # "put on arijit singh (in spotify)": same as play, never "put on dark mode" (needs a name after it)
                r"^put on (?!(?:dark|light|do not|dnd|focus|a timer|the timer|my |the )\b)(?P<query>[\w'&.-]+(?: [\w'&.-]+){0,6}?)"
                r"(?: (?:on|in) spotify)?$"]),
        # after "play …", so "play X in full sound" plays X. Only when you say "Spotify": plain
        # "volume up" is the Mac's volume, even with Spotify in front
        Intent("volume", "change Spotify's own volume", volume, [VOLUME_TRIGGER], named_only=True),
        Intent("play", "resume playing music", play,
               [r"^(play|resume|unpause|continue)( (the )?(music|spotify|song|track|playback))?$", r"^(play|resume) it$"]),
    ],
)
