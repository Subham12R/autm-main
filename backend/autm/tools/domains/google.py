"""Companion flows on the web: Google Sheets, Docs, Gmail drafts, Maps, and search, in your browser.

Code where code works, the screen where it has to (cua's "Computer-Use 2.0"): a new sheet or doc
opens by URL (sheets.new, docs.new), Gemma turns what you said into the table or text, and it goes
in with one paste (a grid of cells for Sheets) instead of clicking around. Your clipboard is put
back afterwards. Gmail only ever opens a filled-in draft: you press Send.
"""

from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import quote, quote_plus

from ...agent import osa
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, arg
from .web import _browser, _open


async def _pb(text: str | None = None) -> str:
    """pbpaste (text None) or pbcopy."""
    p = await asyncio.create_subprocess_exec("pbcopy" if text is not None else "pbpaste",
                                             stdin=asyncio.subprocess.PIPE if text is not None else None,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await p.communicate(text.encode() if text is not None else None)
    return out.decode(errors="replace")


async def _front_title() -> str:
    return await osa.run('tell application "System Events" to get name of front window of '
                         '(first process whose frontmost is true)')


async def _wait_for_title(pattern: str, timeout: float = 20) -> bool:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        try:
            if re.search(pattern, await _front_title(), re.I):
                return True
        except osa.OsaError:
            pass
        await asyncio.sleep(0.5)
    return False


async def _paste(ctx: Ctx, text: str) -> None:
    """Paste `text` where the cursor is, then restore the clipboard."""
    before = await _pb()
    await _pb(text)
    await asyncio.sleep(0.15)
    await ctx.control.key("cmd+v")
    await asyncio.sleep(0.6)
    await _pb(before)


async def _table(ctx: Ctx, request: str) -> tuple[str, list[list[str]]]:
    raw = (await ctx.gemma.generate("table", request, max_tokens=900)).text
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        d = json.loads(m.group(0) if m else raw)
        rows = [[str(c) for c in r] for r in d.get("rows", []) if isinstance(r, list)]
    except (json.JSONDecodeError, AttributeError):
        rows, d = [], {}
    if not rows:
        raise WidgetFailure("I couldn't work out what goes in the sheet")
    return str(d.get("title") or "").strip(), rows[:200]


def _tsv(rows: list[list[str]]) -> str:
    return "\n".join("\t".join(c.replace("\t", " ").replace("\n", " ") for c in r) for r in rows)


_BLANK = re.compile(r"\b(?:blank|empty|new)\b", re.I)
_CONTENT = re.compile(r"[:\d]|\b(?:of|for|with|tracking|track|listing|list|about|budget|expense|expanse|plan)\b", re.I)


async def _rename(ctx: Ctx, name: str) -> bool:
    """Click the file's title ("Untitled spreadsheet" / "Untitled document") and type the new one."""
    tree = await ctx.control.get_tree("frontmost", max_depth=40, max_nodes=900)
    found = []

    def walk(nodes):
        for n in nodes:
            label = " ".join(x for x in (n.label, n.title, n.value) if x)
            if re.search(r"untitled (?:spreadsheet|document)|^rename$", label, re.I) and n.kind in ("field", "text", "button", None):
                found.append(n)
            walk(n.children)
    walk(tree.nodes)
    if not found:
        return False
    await ctx.control.click(found[0].id)
    await asyncio.sleep(0.4)
    await ctx.control.key("cmd+a")
    await ctx.control.type_text(name)
    await ctx.control.key("return")
    return True


async def sheets_create(ctx: Ctx) -> str:
    what = ctx.args.get("contents") or ctx.task
    if _BLANK.search(ctx.task) and not _CONTENT.search(re.sub(r"\b(?:blank|empty|new|google|sheets?|spreadsheet)\b", "", ctx.task, flags=re.I)):
        await _open("https://sheets.new", await _browser(ctx.args.get("browser")))
        return "Opened a blank spreadsheet"
    await ctx.progress("Working out the table")
    title, rows = await _table(ctx, what)
    await ctx.progress("Opening a new sheet")
    await _open("https://sheets.new", await _browser(ctx.args.get("browser")))
    if not await _wait_for_title(r"sheets|spreadsheet"):
        raise WidgetFailure("Google Sheets didn't open. Are you signed in to Google in your browser?")
    await asyncio.sleep(1.5)                                   # the grid takes a moment after the title
    await ctx.progress("Filling it in")
    await _paste(ctx, _tsv(rows))
    await ctx.control.key("escape")
    if title and await _rename(ctx, title):
        return f"Made “{title}” with {len(rows)} rows"
    return f"Made a sheet with {len(rows)} rows" + (f": {title}" if title else "")


async def rename_file(ctx: Ctx) -> str:
    name = await arg(ctx, "name", "the new name")
    if not name:
        raise WidgetFailure("What should it be called?")
    if not re.search(r"sheets|docs|spreadsheet|document", await _front_title(), re.I):
        raise WidgetFailure("Open the sheet or doc first")
    if not await _rename(ctx, name.strip(" .\"'")):
        raise WidgetFailure("I couldn't find its title to rename")
    return f"Renamed it {name}"


async def sheets_fill(ctx: Ctx) -> str:
    """Fill the sheet that's open, from the selected cell."""
    if not re.search(r"sheets|spreadsheet|excel|numbers", await _front_title(), re.I):
        raise WidgetFailure("Open the sheet and select where it should start, then ask again")
    await ctx.progress("Working out what goes in")
    _, rows = await _table(ctx, ctx.args.get("contents") or ctx.task)
    await _paste(ctx, _tsv(rows))
    return f"Filled {len(rows)} rows"


async def docs_write(ctx: Ctx) -> str:
    topic = await arg(ctx, "about", "what the document should say")
    if not topic:
        raise WidgetFailure("What should the doc be about?")
    await ctx.progress("Writing it")
    text = (await ctx.gemma.generate("document", f"Write a document: {topic}", max_tokens=900)).text.strip()
    if not text:
        raise WidgetFailure("I couldn't write that")
    await _open("https://docs.new", await _browser(ctx.args.get("browser")))
    if not await _wait_for_title(r"docs|document"):
        raise WidgetFailure("Google Docs didn't open. Are you signed in to Google in your browser?")
    await asyncio.sleep(1.5)
    await _paste(ctx, text)
    return f"Wrote a doc: {len(text.split())} words"


async def gmail_draft(ctx: Ctx) -> str:
    to = ctx.args.get("to") or ""
    about = ctx.args.get("body") or ctx.args.get("about") or ""
    if not about:
        about = await arg(ctx, "body", "what the email should say") or ""
    subject = ctx.args.get("subject") or ""
    body = about
    if about and len(about.split()) < 40:                     # a description, not the email itself: write it
        await ctx.progress("Writing the email")
        out = (await ctx.gemma.generate("compose", f"An email{f' to {to}' if to else ''}: {about}. "
                                        "First line: Subject: <subject>. Then the email.", max_tokens=400)).text.strip()
        if m := re.match(r"subject:\s*(.+)\n+", out, re.I):
            subject = subject or m.group(1).strip()
            out = out[m.end():].strip()
        body = out or about
    url = (f"https://mail.google.com/mail/?view=cm&fs=1&to={quote(to)}&su={quote(subject)}&body={quote(body)}")
    await _open(url, await _browser(ctx.args.get("browser")))
    return "Your draft is open in Gmail. Check it and press Send"


async def _send_email(ctx: Ctx) -> str:
    """Connected mail sends after your OK; with nothing connected it's a Gmail draft, as above."""
    from .connect import send_email
    return await send_email(ctx)


async def maps_directions(ctx: Ctx) -> str:
    dest = await arg(ctx, "destination", "where to")
    if not dest:
        raise WidgetFailure("Directions to where?")
    origin = ctx.args.get("origin")
    url = f"https://www.google.com/maps/dir/?api=1&destination={quote_plus(dest)}" + \
          (f"&origin={quote_plus(origin)}" if origin else "")
    await _open(url, await _browser(None))
    return f"Directions to {dest}"


TOOLS = [
    Tool("sheets.create", "make a new Google Sheet with a table", sheets_create,
         [Param("contents", description="what goes in the sheet, as said (columns, rows, values)", required=True),
          Param("browser", description="the browser, if named")], risk="local",
         needs=r"\b(?:sheet|sheets|spreadsheet|table|excel)",
         triggers=[r"^(?:make|create|start|open|build|set up)(?: me)? (?:a |an )?(?:new )?(?:google )?(?:sheet|sheets|spreadsheet|excel sheet|table)\b.+$",
                   r"^(?:make|create|start|build|set up)(?: me)? (?:a |an )?(?:new |blank |empty )?(?P<contents>[\w' -]{2,40}?) (?:google )?(?:sheet|spreadsheet|tracker)(?: in google sheets)?$",
                   r"^(?:open|go to) (?:google )?sheets? (?:and|then|,) (?:just )?(?:make|create|start|build) .+$",
                   r"^(?:make|create|open) (?:a |an )?(?:new |blank |empty )(?:google )?(?:sheet|spreadsheet)$"],
         examples=(["make a google sheet of my expenses: rent 20000, food 8000, travel 3000",
                    "create a spreadsheet with the 12 months and a column for savings",
                    "make a sheet tracking my workouts this week", "create a google sheet for the team's tasks with owner and due date",
                    "build a table of my subscriptions and their prices", "make a budget spreadsheet for october",
                    "start a new sheet listing the countries in europe and their capitals",
                    "create a spreadsheet of my reading list"],
                   ["put my monthly bills into a google sheet", "I need a sheet to track job applications"]), spoken=True),
    Tool("sheets.fill", "fill the open spreadsheet from the selected cell", sheets_fill,
         [Param("contents", description="what to fill in, as said", required=True)], risk="local",
         needs=r"\b(?:fill|put|add|enter|type|write)\b.*\b(?:sheet|spreadsheet|cells?|column|rows?)",
         triggers=[r"^(?:fill|populate) (?:this|the|my) (?:sheet|spreadsheet|table|column|cells?)\b.+$",
                   r"^.*\b(?:in|into|on) (?:the |this |my )?(?:current |open |opened |untitled |new )+(?:google )?(?:sheet|spreadsheet)\b.*$",
                   r"^(?:put|enter|add|type) .+ (?:in|into) (?:this|the) (?:sheet|spreadsheet|column|cells?)$"],
         examples=(["fill this sheet with the 12 months", "populate the column with the days of the week",
                    "fill the sheet with my expenses: rent 20000, food 8000", "put the numbers 1 to 10 in this column",
                    "fill this table with five sample customers", "enter the planets in this column",
                    "add the team names into this sheet", "fill this spreadsheet with a weekly schedule"],
                   ["drop the quarter totals into the cells I selected"]), spoken=True),
    Tool("files.rename", "rename the Google Sheet or Doc that's open", rename_file,
         [Param("name", description="the new name", required=True)], risk="local", needs=r"\b(?:name|rename|call|title)",
         triggers=[r"^(?:name|rename|call|title|retitle) (?:the |this |my )?(?:spread)?(?:sheet|doc|document|file)(?: to| as)? (?P<name>.+)$",
                   r"^(?:change|set) (?:the |this )?(?:spread)?(?:sheet|doc|document|file)(?:'s)? (?:name|title) to (?P<name>.+)$"],
         examples=(["name the spreadsheet expenses", "rename this sheet to october budget", "call the doc launch plan",
                    "rename the document to meeting notes", "title the sheet job tracker", "change the sheet name to expenses",
                    "rename the file to q4 report", "name this doc trip plan"], ["the sheet should be called groceries"])),
    Tool("docs.write", "write a new Google Doc about something", docs_write,
         [Param("about", description="what the document is about, as said", required=True),
          Param("browser", description="the browser, if named")], risk="local", needs=r"\b(?:doc|docs|document)",
         triggers=[r"^(?:write|make|create|draft|start|open)(?: me)? (?:a |an )?(?:new )?(?:google )?(?:doc|document)\b (?:about|on|for|with|that says) (?P<about>.+)$"],
         examples=(["write a google doc about our launch plan", "create a document with meeting notes from today",
                    "draft a doc about the trip itinerary", "make a new google doc on the hackathon rules",
                    "write a document about how notch apps work", "start a doc for the project proposal",
                    "create a google doc with a weekly report template", "write me a doc on the product roadmap"],
                   ["put together a write-up on the new feature in google docs"]), spoken=True),
    Tool("gmail.draft", "write an email and send it after you OK it (Gmail, Outlook or Apple Mail)", _send_email,
         [Param("to", description="who it's for: an email address or name, as said"),
          Param("subject", description="the subject, if said"),
          Param("body", description="what the email should say, as said", required=True)],
         risk="local", needs=r"\b(?:email|e-mail|mail|gmail)",
         triggers=[r"^(?:email|mail) (?P<to>[\w.+-]+@[\w.-]+|[\w]+(?: [\w]+)?) (?:that|saying|about) (?P<body>.+)$",
                   # "write an email about X" with no one named stays with compose (types into the app in front)
                   r"^(?:write|draft|compose|send) (?:an? )?(?:email|mail) to (?P<to>[\w.+@-]+(?: [\w]+)?) (?:that|saying|about) (?P<body>.+)$",
                   r"^(?:write|draft|compose|send) (?:an? )?(?:gmail|(?:email|mail) (?:in|on|with|using) gmail)(?: to (?P<to>[\w.+@-]+(?: [\w]+)?))? (?:that|saying|about) (?P<body>.+)$"],
         examples=(["email priya that the report is ready", "draft an email to my manager about taking friday off",
                    "write a gmail to rahul saying the meeting moved to 4", "compose an email about the invoice to accounts@acme.com",
                    "email mom that I'll be home late", "draft a mail to the team about the release",
                    "send an email to kabir saying thanks for the help", "write an email asking for a refund"],
                   ["let the landlord know by email that rent is paid"]), spoken=True),
    Tool("maps.directions", "get directions in Google Maps", maps_directions,
         [Param("destination", description="where to", required=True), Param("origin", description="from where, if said")],
         risk="read", needs=r"\b(?:directions?|route|how (?:do i|to) get|navigate|way to|maps?)\b",
         triggers=[r"^(?:get |show )?(?:me )?directions? (?:to|for) (?P<destination>.+?)(?: from (?P<origin>.+))?$",
                   r"^(?:how do i get|navigate|take me) to (?!(?:my |the )?(?:gmail|youtube|google|github|reddit|docs|sheets|drive)\b)"
                   r"(?P<destination>.+?)(?: from (?P<origin>.+))?$"],
         examples=(["directions to the airport", "how do I get to connaught place", "navigate to the nearest metro station",
                    "show me the route to work", "directions to blue tokai from home", "get directions to the stadium",
                    "how do i get to mumbai central from andheri", "maps to the mall"], ["what's the way to the hospital"]), spoken=True),
]
