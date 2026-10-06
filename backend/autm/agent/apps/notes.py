"""Notes: create a note (Gemma writes it if you don't dictate the text)."""

from __future__ import annotations

import html

from .. import osa
from .base import AppAdapter, Ctx, Intent


async def new_note(ctx: Ctx) -> str:
    body = ctx.group("text")
    if not body:
        await ctx.progress("Writing the note")
        body = await ctx.gemma.compose(ctx.task, "a new note in Apple Notes")
    title, _, rest = body.partition("\n")
    note_html = f"<h1>{html.escape(title)}</h1>" + "".join(f"<div>{html.escape(l)}</div>" for l in rest.splitlines())
    await osa.run(f'tell application "Notes"\nactivate\nmake new note with properties {{body:{osa.quote(note_html)}}}\nend tell')
    return f"Added a note: {title[:40]}"


NOTES = AppAdapter(
    name="Notes",
    bundle_ids=("com.apple.Notes",),
    # only explicit phrasings: "write a thank-you note" means typing it here, not the Notes app
    aliases=("new note", "make a note", "create a note", "add a note", "note down", "note that"),
    intents=[
        Intent("new", "make a new note", new_note,
               [r"\b(?:create|make|add|start|new) (?:a |an )?(?:new |empty |blank )?note,?(?: and)? (?:name|call|title)d?(?: it)? (?P<text>.+)$",
                r"\b(?:new|make a|create a|add a|write a)(?: new)? note(?: (?:saying|that says|with)\s+(?P<text>.+))?$",
                r"\bnote (?:down|that)\s+(?P<text>.+)$"]),
    ],
)
