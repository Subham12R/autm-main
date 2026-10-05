"""Music extras, Notes, the clipboard and files: things Autm reads or changes directly, no clicking."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from ...agent import osa
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, arg, widget


# MARK: music extras (whichever of Spotify / Music is playing)

async def _player() -> str:
    for app in ("Spotify", "Music"):
        state = await osa.run(f'if application "{app}" is running then tell application "{app}" to return player state as text')
        if state in ("playing", "paused"):
            return app
    raise WidgetFailure("Nothing is playing in Spotify or Music")


async def seek(ctx: Ctx) -> str:
    app = await _player()
    raw = str(ctx.args.get("position") or ctx.task)
    seconds = None
    if m := re.search(r"(\d{1,2}):(\d{2})", raw):
        seconds, relative = int(m.group(1)) * 60 + int(m.group(2)), 0
    else:
        from ...agent.apps.notch import parse_duration
        seconds = parse_duration(raw)
        relative = -1 if re.search(r"\b(?:back|rewind|behind)\b", raw, re.I) else 1 if re.search(r"\b(?:forward|ahead|skip|fast)", raw, re.I) else 0
    if seconds is None:
        raise WidgetFailure("To where? Say a time like 1:30, or “forward 30 seconds”")
    if relative:
        await osa.run(f'tell application "{app}" to set player position to (player position + ({relative * seconds}))')
        return f"{'Back' if relative < 0 else 'Forward'} {int(seconds)} seconds"
    await osa.run(f'tell application "{app}" to set player position to {seconds}')
    return f"Jumped to {int(seconds) // 60}:{int(seconds) % 60:02d}"


async def repeat(ctx: Ctx) -> str:
    app = await _player()
    on = not re.search(r"\b(?:off|stop|disable|no)\b", ctx.task, re.I)
    set_ = f"set repeating to {str(on).lower()}" if app == "Spotify" else f"set song repeat to {'all' if on else 'off'}"
    await osa.run(f'tell application "{app}" to {set_}')
    return "Repeat on" if on else "Repeat off"


# MARK: Notes

async def notes_append(ctx: Ctx) -> str:
    title = await arg(ctx, "title", "the note to add to")
    text = await arg(ctx, "text", "what to add")
    if not title or not text:
        raise WidgetFailure("Which note, and what should I add?")
    script = (f'tell application "Notes"\n set n to first note whose name contains {osa.quote(title)}\n'
              f' set body of n to (body of n) & "<div>" & {osa.quote(text)} & "</div>"\n return name of n\nend tell')
    try:
        name = await osa.run(script)
    except osa.OsaError:
        raise WidgetFailure(f"I couldn't find a note called “{title}”")
    return f"Added to “{name}”"


async def notes_find(ctx: Ctx) -> str:
    query = await arg(ctx, "query", "words to look for in your notes")
    if not query:
        raise WidgetFailure("What should I look for?")
    names = await osa.run(f'tell application "Notes" to get name of (every note whose body contains {osa.quote(query)})')
    found = [n.strip() for n in names.split(",") if n.strip()]
    if not found:
        return f"No notes mention “{query}”"
    return f"{len(found)} note{'s' if len(found) > 1 else ''}: " + ", ".join(found[:4])


# MARK: clipboard (pbpaste / pbcopy: the clipboard is the user's own, nothing leaves the Mac)

async def _run(*cmd: str, stdin: str | None = None) -> str:
    p = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE if stdin is not None else None,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await asyncio.wait_for(p.communicate(stdin.encode() if stdin is not None else None), 10)
    return out.decode(errors="replace")


async def clipboard_get(ctx: Ctx) -> str:
    text = (await _run("pbpaste")).strip()
    if not text:
        return "The clipboard is empty (or holds an image)"
    return f"On your clipboard: {text[:110]}" + ("…" if len(text) > 110 else "")


async def clipboard_set(ctx: Ctx) -> str:
    text = await arg(ctx, "text", "the exact text to copy")
    if not text:
        raise WidgetFailure("What should I copy?")
    await _run("pbcopy", stdin=text)
    return "Copied"


async def clipboard_transform(ctx: Ctx) -> str:
    how = await arg(ctx, "how", "what to do to the copied text: summarize, translate to <language>, fix grammar, shorten, make formal")
    text = (await _run("pbpaste")).strip()
    if not text:
        raise WidgetFailure("The clipboard is empty")
    out = (await ctx.gemma.generate("transform", f"{how or 'Improve it'}\n<text>\n{text[:3000]}\n</text>",
                                     max_tokens=400)).text.strip()
    if not out:
        raise WidgetFailure("I couldn't do that to the clipboard")
    await _run("pbcopy", stdin=out)
    return f"Done, it's on your clipboard: {out[:80]}" + ("…" if len(out) > 80 else "")


# MARK: files (Spotlight)

_KINDS = {"pdf": "kMDItemContentType == 'com.adobe.pdf'", "image": "kMDItemContentTypeTree == 'public.image'",
          "document": "kMDItemContentTypeTree == 'public.content'", "folder": "kMDItemContentType == 'public.folder'",
          "presentation": "kMDItemContentTypeTree == 'public.presentation'", "spreadsheet": "kMDItemContentTypeTree == 'public.spreadsheet'"}


async def _find(query: str, kind: str | None, days: int | None) -> list[str]:
    parts = []
    if query:
        safe = query.replace("'", "").replace('"', "")
        parts.append(f"kMDItemDisplayName == '*{safe}*'cd")
    if kind and kind in _KINDS:
        parts.append(_KINDS[kind])
    if days:
        parts.append(f"kMDItemFSContentChangeDate >= $time.today(-{int(days)})")
    if not parts:
        return []
    out = await _run("mdfind", "-onlyin", str(Path.home()), " && ".join(parts))
    paths = [p for p in out.splitlines() if p and "/Library/" not in p and "/." not in p]
    paths.sort(key=lambda p: Path(p).stat().st_mtime if Path(p).exists() else 0, reverse=True)
    return paths[:8]


def _kind_and_days(ctx: Ctx) -> tuple[str | None, int | None]:
    t = ctx.task.lower()
    kind = ctx.args.get("kind") or next((k for k in _KINDS if k in t), None)
    days = 1 if "yesterday" in t or "today" in t else 7 if "this week" in t or "recent" in t else None
    return kind, int(ctx.args["days"]) if ctx.args.get("days") else days


async def files_find(ctx: Ctx) -> str:
    query = await arg(ctx, "query", "words in the file's name")
    kind, days = _kind_and_days(ctx)
    found = await _find(query or "", kind, days)
    if not found:
        return "I couldn't find a file like that"
    names = [Path(p).name for p in found[:3]]
    return f"Found {len(found)}: " + ", ".join(names)


async def files_open(ctx: Ctx) -> str:
    query = await arg(ctx, "query", "words in the file's name")
    kind, days = _kind_and_days(ctx)
    found = await _find(query or "", kind, days)
    if not found:
        raise WidgetFailure("I couldn't find a file like that")
    reveal = bool(re.search(r"\b(?:reveal|show (?:it )?in finder|where is)\b", ctx.task, re.I))
    await _run("open", *(["-R"] if reveal else []), found[0])
    return f"{'Showing' if reveal else 'Opened'} {Path(found[0]).name}"


KINDS = list(_KINDS)

TOOLS = [
    Tool("music.seek", "jump to a point in the song, or skip forward or back", seek,
         [Param("position", description="a time like 1:30, or 'forward 30 seconds' / 'back 10 seconds'")],
         risk="local", needs=r"\b(?:second|seconds|sec|secs|minute|minutes|min|mins|\d:\d\d)\b",   # a time, not "skip this song"
         # a real amount of time, so "go back a page" stays a click
         triggers=[r"^(?:skip|jump|go|fast) (?:forward|ahead|back) (?P<position>(?:\d+|a|an|one|five|ten|fifteen|twenty|thirty) ?(?:seconds?|secs?|minutes?|mins?))$",
                   r"^rewind (?P<position>(?:\d+|a|an|ten|fifteen|twenty|thirty) ?(?:seconds?|secs?|minutes?|mins?))$",
                   r"^(?:jump|go|skip) to (?P<position>\d{1,2}:\d{2})(?: in the song)?$"],
         examples=(["skip forward 30 seconds", "go back 10 seconds", "jump to 1:30", "rewind 15 seconds",
                    "fast forward a minute", "skip ahead 20 seconds", "go to 2:45 in the song", "back 30 seconds"],
                   ["replay the last bit", "jump to the chorus at 1:05"]), spoken=True),
    Tool("music.repeat", "turn repeat on or off", repeat, risk="local", needs=r"\b(?:repeat|loop)",
         triggers=[r"^(?:turn )?(?:repeat|loop)(?: (?:this|the) song)?(?: on| off)?$", r"^(?:turn )?(?:on|off) repeat$"],
         examples=(["repeat on", "loop this song", "turn off repeat", "repeat the song", "stop repeating",
                    "turn repeat on", "loop it", "repeat off"], ["play this one again and again"]), spoken=True),
    Tool("notes.append", "add text to one of my notes", notes_append,
         [Param("title", description="the note to add to", required=True),
          Param("text", description="what to add", required=True)],
         risk="local", needs=r"\b(?:add|append|put|write)",
         triggers=[r"^(?:add|append|put) (?P<text>.+?) to (?:my |the )?(?P<title>.+?) note$"],
         examples=(["add milk to my shopping note", "append call mom to the ideas note", "put eggs in my groceries note",
                    "add 'ship friday' to the launch note", "write 'renew passport' in my errands note",
                    "add bread to shopping list note", "append the wifi password note with guest", "add a line to my journal note"],
                   ["stick this in the trip planning note: book hotel"]), spoken=True),
    Tool("notes.find", "find which of my notes mention something", notes_find,
         [Param("query", description="words to look for", required=True)], risk="read",
         triggers=[r"^(?:find|search) (?:my )?notes (?:for|about|mentioning) (?P<query>.+)$",
                   r"^which notes? (?:mention|talks? about|has) (?P<query>.+)$"],
         examples=(["find notes about the launch", "search my notes for wifi", "which notes mention Priya",
                    "find my notes on taxes", "search notes for recipe", "which note has the address",
                    "notes about the trip", "search notes for passport"], ["where did I write down the router password"]),
         spoken=True),
    Tool("clipboard.get", "say what's on the clipboard", clipboard_get, risk="read",
         triggers=[r"^what(?:'s| is) (?:on |in )?(?:my |the )?clipboard$", r"^(?:read|show) (?:me )?(?:my |the )?clipboard$"],
         examples=(["what's on my clipboard", "read my clipboard", "what did I copy", "show the clipboard",
                    "what's in the clipboard", "what have I copied", "clipboard", "tell me what I copied"],
                   ["what was the last thing I copied"]), spoken=True),
    Tool("clipboard.set", "copy some text to the clipboard", clipboard_set,
         [Param("text", description="the exact text to copy", required=True)], risk="local", needs=r"\bcopy",
         triggers=[r"^copy (?P<text>.+?)(?: to (?:my |the )?clipboard)?$"],
         examples=(["copy hello world", "copy my email address to the clipboard", "copy 'see you at 5'",
                    "copy the word thanks", "copy this text: on my way", "put 'ok' on my clipboard",
                    "copy 42 to clipboard", "copy the link example.com"], ["stick 'on my way' on the clipboard"]),
         spoken=True),
    Tool("clipboard.transform", "rewrite what's on the clipboard (summarize, translate, fix grammar)", clipboard_transform,
         [Param("how", description="what to do: summarize, translate to <language>, fix grammar, shorten, make formal", required=True)],
         risk="local", needs=r"\b(?:clipboard|copied)",
         triggers=[r"^(?P<how>summari[sz]e|translate .+?|fix (?:the )?grammar (?:of|in|on)|shorten|rewrite) (?:what i copied|(?:my |the )?clipboard)$"],
         examples=(["summarize my clipboard", "translate the clipboard to hindi", "fix the grammar in what I copied",
                    "shorten my clipboard", "make the clipboard more formal", "rewrite what I copied politely",
                    "translate what I copied to spanish", "summarize what I copied"],
                   ["clean up the text I just copied"]), spoken=True),
    Tool("files.find", "find files on this Mac by name, kind or date", files_find,
         [Param("query", description="words in the file's name"),
          Param("kind", description="kind of file", enum=KINDS), Param("days", "integer", "changed in the last N days")],
         risk="read", needs=r"\b(?:find|where|search|look for|locate)",
         # needs a file word: "search for RG" in WhatsApp is the app's search, not Spotlight
         triggers=[r"^(?:find|search for|look for|locate|where(?:'s| is)) (?:the |my )?(?P<query>.+?) (?:file|files|document|pdf|spreadsheet|presentation|deck|folder|photo|image)s?(?: i (?:downloaded|made|saved|got).*)?$",
                   r"^(?:find|show me) (?:my )?(?:files|documents|pdfs|downloads) (?:from|i (?:downloaded|made|saved)) .+$"],
         examples=(["find the invoice pdf", "where's my resume", "search for the budget spreadsheet",
                    "find files from yesterday", "locate the tax document", "find the pdf I downloaded yesterday",
                    "look for the keynote presentation", "where is the contract file"],
                   ["dig up that deck I made last week"]), spoken=True),
    Tool("files.open", "open or reveal a file on this Mac", files_open,
         [Param("query", description="words in the file's name", required=True), Param("kind", description="kind of file", enum=KINDS)],
         risk="local", needs=r"\b(?:open|reveal|show)",
         triggers=[r"^(?:open|reveal) (?:the |my )?(?P<query>.+?) (?:file|document|pdf|folder)$",
                   r"^(?:show|reveal) (?:the |my )?(?P<query>.+?) (?:file )?in finder$"],
         examples=(["open the invoice pdf", "reveal my resume in finder", "open the budget spreadsheet",
                    "show the contract in finder", "open the tax document", "open my notes folder",
                    "reveal the keynote file", "open the latest pdf"], ["pull up the deck from last week"]), spoken=True),
]
