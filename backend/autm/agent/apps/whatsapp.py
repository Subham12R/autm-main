"""WhatsApp (the native Mac app) through its accessibility tree: it has no scripting dictionary.

"message Archie that I'll be a bit late":
  open WhatsApp -> find the chat (fuzzy: "Archi" finds "Archie 🦋"; searches if it isn't listed)
  -> open it and check the header names that person -> type -> ask before sending -> Return.
Nothing is sent without your OK, and a refused message stays as a draft.
"""

from __future__ import annotations

import asyncio
import difflib
import re

import logging

from ...perception.snapshot import elements
from ..rules import sound_key
from .base import AppAdapter, Ctx, Intent

log = logging.getLogger("autm.whatsapp")

BUNDLE = "net.whatsapp.WhatsApp"
COMPOSER = "ChatBar_ComposerTextView"
HEADER = "NavigationBar_HeaderViewButton"

# "message/text/tell Archie that …", "send a message to Archie saying …", "send 'on my way' to Archie"
MESSAGE = [
    r"^(?:send\s+(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|text)\s+to|message|msg|text|tell|ping|whatsapp)\s+"
    r"(?!(?:him|her|them|me|it|this person)\b)(?P<name>.+?)(?:\s+on\s+whatsapp)?\s*[,:]?\s+(?:that|saying|to say|and say|and tell (?:him|her|them)(?: that)?)\s+"
    r"(?P<text>.+)$",
    r"^send\s+(?:a\s+)?(?:message\s+)?(?:saying\s+)?[\"“'](?P<text>.+?)[\"”']\s+to\s+(?!(?:him|her|them|me|it|this person)\b)(?P<name>.+?)(?:\s+on\s+whatsapp)?$",
    r"^(?:message|msg|text|tell|ping)\s+(?!(?:him|her|them|me|it|this person)\b)(?P<name>[\w .'-]{1,40}?)(?:\s+on\s+whatsapp)?\s*:\s*(?P<text>.+)$",
    # speech punctuates: "message Archie? It will be a bit late" / "text Sam. Running late"
    r"^(?:message|msg|text|tell|ping)\s+(?!(?:him|her|them|me|it|this person)\b)(?P<name>[\w'-]+(?:\s+[\w'-]+){0,2})(?:\s+on\s+whatsapp)?\s*[?.!,]\s+(?P<text>.+)$",
]
OPEN_CHAT = [r"^(?:open|go to|show)\s+(?:my\s+|the\s+)?(?:chat|conversation|messages)\s+with\s+(?!(?:him|her|them|me|it|this person)\b)(?P<name>.+?)(?:\s+on\s+whatsapp)?$",
             r"^(?:search|find|look)\s+(?:for\s+|up\s+)?(?!(?:him|her|them|me|it|this person)\b)(?P<name>[\w .'-]{1,40}?)(?:'s chat)?(?:\s+(?:on|in)\s+whatsapp)?$",
             r"^(?:open|go to)\s+(?!(?:him|her|them|me|it|this person)\b)(?P<name>[\w .'-]{1,40}?)(?:'s)?\s+chat$"]
# to whoever's chat is open: "message him that …", "send see you at 6", "type hi and send it"
MESSAGE_OPEN = [r"^(?:message|text|tell)\s+(?:him|her|them)\s+(?:that\s+|saying\s+)?(?P<text>.+)$",
                r"^(?:.*\bchat\b.*\bopen\b.*?,\s*)?(?:just\s+)?(?:write|type|send|say)\s+(?P<text>.+?)\s+(?:there|in (?:that|the|this) chat|to (?:them|him|her))$",
                r"^type\s+(?P<text>.+?)\s+and\s+send(?:\s+it)?$",
                r"^(?:send|say|reply|write back)\s+(?:him\s+|her\s+|them\s+)?(?:a message\s+)?(?:saying\s+|that\s+)?(?P<text>.+)$"]

_EMOJI = re.compile(r"[^\w\s'.-]", re.UNICODE)


def norm(name: str) -> str:
    return re.sub(r"\s+", " ", _EMOJI.sub(" ", name)).strip().lower()


def name_score(wanted: str, label: str) -> float:
    """1.0 exact; high for a first-name or sound-alike match ("archi" ~ "Archie 🦋"); 0 for unrelated."""
    w, l = norm(wanted), norm(label)
    if not w or not l:
        return 0.0
    if w == l:
        return 1.0
    words = l.split()
    if w == words[0] or w in words:
        return 0.92
    if l.startswith(w + " ") or w.startswith(l):
        return 0.85
    # sounds alike ("archi" ~ "archie"), only for names long enough that it means something:
    # "Ari" once matched "Arya" this way
    if len(w) >= 4 and len(sound_key(w)) >= 3 and sound_key(w) == sound_key(words[0]):
        return 0.82
    return max(difflib.SequenceMatcher(None, w, l).ratio(), difflib.SequenceMatcher(None, w, words[0]).ratio()) * 0.9


_TO_OPEN_CHAT = re.compile(
    r"\s+(?:to\s+(?:whoever|whomever|the person|the chat|the one)(?:'s|\s+is|\s+that's)?\s*(?:open|opened)?|"
    r"(?:in|to)\s+(?:the\s+)?(?:open|opened|current)\s+chat|in\s+(?:this|that|the)\s+chat|there|here)\s*$", re.I)


def message_text(raw: str) -> str:
    t = re.sub(r"\s+(?:on|in)\s+whatsapp$", "", raw.strip(), flags=re.I)
    t = _TO_OPEN_CHAT.sub("", t).strip(" \"“”'")            # "hi to whoever is open" -> "hi"
    return t[:1].upper() + t[1:] if t else t


async def _elements(ctx: Ctx):
    return elements(await ctx.control.get_tree(BUNDLE, max_nodes=600), include_disabled=True)


async def _wait_for(ctx: Ctx, test, timeout: float = 5.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        els = await _elements(ctx)
        if found := test(els):
            return found
        if loop.time() > deadline:
            return None
        await asyncio.sleep(0.35)


def _chats(els) -> list:
    return [e for e in els if e.kind == "button" and "List of chats" in e.context and e.label
            and e.identifier is None and e.label not in ("All", "Unread", "Favourites", "Groups", "Archived")]


async def _search(ctx: Ctx, name: str) -> bool:
    """Type the name into the chat-list search, but only once that search bar really has focus.
    (WhatsApp has no ⌘F field: typing blind would land in whatever chat is open.)"""
    els = elements(await ctx.control.get_tree(BUNDLE, max_nodes=600), include_text=True, include_disabled=True)
    bar = next((e for e in els if e.identifier and "SearchBar" in e.identifier), None)
    if bar is None:
        log.info("no chat search bar on screen")
        return False
    await ctx.control.click(bar.id, anchor="leading")
    await asyncio.sleep(0.35)
    els = elements(await ctx.control.get_tree(BUNDLE, max_nodes=600), include_text=True, include_disabled=True)
    focused = next((e for e in els if e.focused), None)
    if focused is None or not focused.identifier or "Search" not in focused.identifier:
        log.info("search bar didn't take focus (%s); not typing", focused.identifier if focused else None)
        return False
    await ctx.control.type_text(name, app=BUNDLE)
    await asyncio.sleep(1.2)
    return True


async def _find_chat(ctx: Ctx, name: str):
    """The chat button for `name`: from the visible list, else after searching for it."""
    els = await _wait_for(ctx, lambda es: es if _chats(es) else None, timeout=6)
    if els is None:
        raise RuntimeError("WhatsApp didn't show its chats. Is it set up on this Mac?")
    scored = sorted(((name_score(name, e.label), e) for e in _chats(els)), key=lambda x: -x[0])
    log.info("chats for %r: %d listed, best %s", name, len(scored),
             [(round(sc, 2), len(e.label)) for sc, e in scored[:3]])          # lengths only: names are private
    if (not scored or scored[0][0] < 0.8) and await _search(ctx, name):
        els = await _elements(ctx)
        scored = sorted(((name_score(name, e.label), e) for e in _chats(els)), key=lambda x: -x[0])
    good = [(s, e) for s, e in scored if s >= 0.8]
    if not good:
        return None
    close = [e for s, e in good if s >= good[0][0] - 0.05]
    if len(close) > 1 and good[0][0] < 1.0:
        answer = await ctx.ask(f"Which {name}?", [e.label for e in close[:3]])
        pick = max(close, key=lambda e: name_score(answer, e.label)) if answer else None
        return pick
    return good[0][1]


async def _open_chat(ctx: Ctx, name: str):
    """Opens the chat and returns its exact title, checked against the header (or raises).
    A contact that isn't an exact or first-name match is confirmed before anything is opened."""
    chat = await _find_chat(ctx, name)
    if chat is None:
        raise LookupError(f"I couldn't find {name} in WhatsApp")
    if name_score(name, chat.label) < 0.9 and not await ctx.confirm(f"Did you mean {chat.label}?"[:80],
                                                                     f"You said “{name}”"):
        raise LookupError("Okay, I didn't open anyone's chat")
    await ctx.control.click(chat.id)
    title = chat.label
    header = await _wait_for(ctx, lambda es: next((e for e in es if e.identifier == HEADER
                                                     and name_score(title, e.label) >= 0.9), None))
    if header is None:
        raise LookupError(f"WhatsApp didn't open the chat with {title}, so I stopped")
    return title


async def message(ctx: Ctx) -> str:
    if ctx.control is None:
        return "I can't use WhatsApp from here"
    name = (ctx.group("name") or "").strip(" ,.")
    text = message_text(ctx.group("text") or "")
    if not name:
        name = (await ctx.ask("Who should I message?", None)).strip(" ?.!,")
        if not name:
            return "Okay, no message"
    if not text:
        text = message_text(await ctx.ask(f"What should I tell {name}?", None))
        if not text:
            return "Okay, no message"
    await ctx.control.launch(BUNDLE)
    await ctx.progress(f"Finding {name}"[:40])
    try:
        title = await _open_chat(ctx, name)
    except (LookupError, RuntimeError) as e:
        return str(e)
    composer = await _wait_for(ctx, lambda es: next((e for e in es if e.identifier == COMPOSER), None))
    if composer is None:
        return f"I opened {title}, but couldn't find where to type"
    return await _type_and_send(ctx, title, composer, text)


async def _clear(ctx: Ctx) -> None:
    """Remove what we typed, so a refused message doesn't sit in someone's chat as a draft."""
    composer = next((e for e in await _elements(ctx) if e.identifier == COMPOSER), None)
    if composer is not None and (composer.value or "").strip():
        await ctx.control.click(composer.id)
        await ctx.control.key("cmd+a", app=BUNDLE)
        await ctx.control.key("delete", app=BUNDLE)


async def message_open_chat(ctx: Ctx) -> str:
    """Write to the chat that's open (its name comes from the header, which you can see)."""
    if ctx.control is None:
        return "I can't use WhatsApp from here"
    els = await _elements(ctx)
    header = next((e for e in els if e.identifier == HEADER and e.label), None)
    composer = next((e for e in els if e.identifier == COMPOSER), None)
    if header is None or composer is None:
        return "Open a chat first, or tell me who to message"
    text = message_text(ctx.group("text") or "")
    if not text:
        return "What should I say?"
    return await _type_and_send(ctx, header.label, composer, text)


async def _type_and_send(ctx: Ctx, title: str, composer, text: str) -> str:
    await ctx.progress(f"Writing to {title}"[:40])
    await ctx.control.click(composer.id)
    await ctx.control.type_text(text, app=BUNDLE)
    if not await ctx.confirm(f"Send to {title}?"[:80], text[:120]):
        await _clear(ctx)
        return f"Okay, I didn't send it to {title}"
    await ctx.control.key("return", app=BUNDLE)
    sent = await _wait_for(ctx, lambda es: next((True for e in es if e.identifier == COMPOSER and not (e.value or "").strip()),
                                                None), timeout=3)
    return f"Sent to {title}" if sent else f"I pressed send for {title}; check it went through"


async def open_chat(ctx: Ctx) -> str:
    if ctx.control is None:
        return "I can't use WhatsApp from here"
    name = (ctx.group("name") or "").strip(" ,.")
    await ctx.control.launch(BUNDLE)
    try:
        return f"Opened your chat with {await _open_chat(ctx, name)}"
    except (LookupError, RuntimeError) as e:
        return str(e)


WHATSAPP = AppAdapter(
    name="WhatsApp",
    bundle_ids=(BUNDLE,),
    aliases=("whats app", "what's app", "whatsapp"),
    # "message Archie that …" means WhatsApp even when it isn't named or open (the send is confirmed)
    claims=tuple(MESSAGE),
    intents=[
        Intent("message", "send someone a message", message, MESSAGE),
        Intent("open_chat", "open the chat with someone", open_chat, OPEN_CHAT),
        Intent("message_open", "send a message in the chat that's open", message_open_chat, MESSAGE_OPEN),
    ],
)
