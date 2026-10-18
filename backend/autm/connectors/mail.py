"""Your email, wherever it lives: Gmail or Outlook through Composio when connected, else Apple Mail
on this Mac (AppleScript, nothing leaves the Mac but what Mail itself sends).

`inbox()` reads the newest unread messages (or a search); `send()`, `reply()`, `mark_read()` and
`archive()` act on messages you've already approved on a confirm card.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from ..agent import osa
from .composio import CLIENT, ComposioError

log = logging.getLogger("autm.mail")

EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$")
SEP = "␞"                  # between fields in AppleScript output (never in a subject line)

TOOLS = {   # source -> (read tool, send tool)
    "gmail": ("GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"),
    "outlook": ("OUTLOOK_QUERY_EMAILS", "OUTLOOK_SEND_EMAIL"),
}
NAMES = {"gmail": "Gmail", "outlook": "Outlook", "apple_mail": "Apple Mail"}


@dataclass
class Message:
    sender: str
    subject: str
    preview: str = ""
    id: str = ""            # the app's message id (Gmail/Outlook), for marking read, archiving, replying
    thread: str = ""
    address: str = ""       # the sender's email address


async def sources(named: str | None = None) -> list[str]:
    """Where mail can be read or sent from, best first. `named` ("gmail", "outlook", "apple_mail")
    puts that one first, or keeps only it when it's connected."""
    out = [s for s in ("gmail", "outlook") if CLIENT.ready and await CLIENT.connected(s)] + ["apple_mail"]
    if named in out:
        return [named]
    return out


def which(text: str) -> str | None:
    t = text.lower()
    if "gmail" in t or "google mail" in t:
        return "gmail"
    if "outlook" in t or "hotmail" in t:
        return "outlook"
    if re.search(r"\b(?:apple mail|mail app)\b", t):
        return "apple_mail"
    return None


# MARK: reading

def _who(v: Any) -> str:
    """A sender in whatever shape a mail API gives it: "Name <a@b>", {"name":..}, {"emailAddress":{..}}."""
    if isinstance(v, dict):
        v = v.get("emailAddress", v)
        return str(v.get("name") or v.get("address") or v.get("email") or "")
    s = str(v or "")
    m = re.match(r'\s*"?([^"<]+?)"?\s*<', s)
    return m.group(1).strip() if m else s.strip()


def _address(v: Any) -> str:
    if isinstance(v, dict):
        v = v.get("emailAddress", v)
        return str(v.get("address") or v.get("email") or "")
    m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", str(v or ""))
    return m.group(0) if m else ""


def messages_in(data: Any, limit: int = 5) -> list[Message]:
    """The messages in a Gmail/Outlook tool's reply, however it nests them: the first list of
    dicts that have a subject."""
    def walk(v: Any):
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and any("subject" in x for x in v):
            return v
        if isinstance(v, dict):
            for x in v.values():
                if (found := walk(x)) is not None:
                    return found
        return None
    out = []
    for m in (walk(data) or [])[:limit]:
        preview = m.get("preview") or m.get("bodyPreview") or m.get("snippet") or m.get("messageText") or ""
        if isinstance(preview, dict):
            preview = preview.get("body") or ""
        sender = m.get("sender") or m.get("from") or m.get("From")
        out.append(Message(_who(sender), str(m.get("subject") or "(no subject)").strip(),
                           " ".join(str(preview).split())[:160],
                           str(m.get("messageId") or m.get("id") or ""),
                           str(m.get("threadId") or m.get("conversationId") or ""), _address(sender)))
    return out


async def _apple_inbox(limit: int) -> tuple[int, list[Message]]:
    script = f'''tell application "Mail"
    set msgs to (messages of inbox whose read status is false)
    set total to count of msgs
    set n to total
    if n > {limit} then set n to {limit}
    set out to (total as text)
    repeat with i from 1 to n
        set m to item i of msgs
        set out to out & linefeed & (sender of m) & "{SEP}" & (subject of m)
    end repeat
    return out
end tell'''
    raw = await osa.run(script, timeout=25)
    lines = raw.splitlines()
    total = int(lines[0]) if lines and lines[0].strip().isdigit() else 0
    msgs = []
    for line in lines[1:]:
        sender, _, subject = line.partition(SEP)
        msgs.append(Message(_who(sender), subject.strip() or "(no subject)", address=_address(sender)))
    return total, msgs


async def inbox(source: str, limit: int = 5, query: str | None = None) -> tuple[int | None, list[Message]]:
    """(unread count if known, newest unread messages), or the messages matching `query` (Gmail
    search words, e.g. "from:priya invoice")."""
    if source == "apple_mail":
        return await _apple_inbox(limit)
    if source == "gmail":
        data = await CLIENT.run(TOOLS[source][0], query=query or "is:unread in:inbox", count=limit)
    else:
        data = await CLIENT.run(TOOLS[source][0], query=query, unread=None if query else True, count=limit)
    return None, messages_in(data, limit)


# MARK: changing

async def _apple_unread(action: str) -> int:
    """Mark read (`action` "read") or archive ("archive") every unread message in Apple Mail's inbox."""
    change = "set read status of m to true" if action == "read" else \
        "move m to mailbox \"Archive\" of account of mailbox of m"
    raw = await osa.run(f'''tell application "Mail"
    set msgs to (messages of inbox whose read status is false)
    repeat with m in msgs
        {change}
    end repeat
    return (count of msgs) as text
end tell''', timeout=60)
    return int(raw) if raw.strip().isdigit() else 0


async def mark_read(source: str, msgs: list[Message]) -> int:
    if source == "apple_mail":
        return await _apple_unread("read")
    if source != "gmail":
        raise ComposioError("Marking as read works with Gmail and Apple Mail for now")
    ids = [m.id for m in msgs if m.id]
    await CLIENT.run("GMAIL_BATCH_MODIFY_MESSAGES", messageIds=ids, removeLabelIds=["UNREAD"])
    return len(ids)


async def archive(source: str, msgs: list[Message]) -> int:
    if source == "apple_mail":
        return await _apple_unread("archive")
    if source != "gmail":
        raise ComposioError("Archiving works with Gmail and Apple Mail for now")
    ids = [m.id for m in msgs if m.id]
    await CLIENT.run("GMAIL_BATCH_MODIFY_MESSAGES", messageIds=ids, removeLabelIds=["INBOX"])
    return len(ids)


async def reply(source: str, msg: Message, body: str) -> None:
    if source == "gmail" and msg.thread:
        await CLIENT.run("GMAIL_REPLY_TO_THREAD", thread_id=msg.thread, to=msg.address or None, body=body)
        return
    if not msg.address:
        raise ComposioError(f"I don't have an address to reply to {msg.sender}")
    subject = msg.subject if msg.subject.lower().startswith("re:") else f"Re: {msg.subject}"
    await send(source, msg.address, subject, body)


# MARK: sending

_NUMBERS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
            "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
            "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19", "twenty": "20",
            "thirty": "30", "twenty five": "25"}


def spoken_address(said: str) -> str:
    """"dev at the rate subham dot me" / "gdg kolkata twenty five at gmail dot com" -> an address, when
    it was spelled out; anything else comes back as said (a name to look up)."""
    s = " " + said.lower().strip() + " "
    if not re.search(r" (?:at the rate|at the red|at rate|at) .+ dot ", s) and "@" not in s:
        return said
    s = re.sub(r" (?:at the rate(?: of)?|at the red|at rate|at) ", "@", s, count=1)
    s = re.sub(r" dot ", ".", s)
    s = re.sub(r" (?:underscore) ", "_", s)
    s = re.sub(r" (?:dash|hyphen) ", "-", s)
    for w, d in sorted(_NUMBERS.items(), key=lambda kv: -len(kv[0])):
        s = re.sub(rf"\b{w}\b", d, s)
    s = re.sub(r"\s+", "", s)
    return s if EMAIL.match(s) else said

async def address_of(name: str) -> str | None:
    """An email address for a name, from Contacts on this Mac."""
    if EMAIL.match(name):
        return name
    try:
        got = await osa.run(f'''tell application "Contacts"
    set ps to (people whose name contains {osa.quote(name)})
    repeat with p in ps
        if (count of emails of p) > 0 then return value of first email of p
    end repeat
    return ""
end tell''', timeout=15)
    except osa.OsaError as e:
        log.info("contacts lookup failed: %s", e)
        return None
    return got if EMAIL.match(got) else None


async def send(source: str, to: str, subject: str, body: str) -> None:
    if source == "apple_mail":
        await osa.run(f'''tell application "Mail"
    set m to make new outgoing message with properties {{subject:{osa.quote(subject)}, content:{osa.quote(body)}, visible:false}}
    tell m to make new to recipient at end of to recipients with properties {{address:{osa.quote(to)}}}
    send m
end tell''', timeout=30)
        return
    await CLIENT.run(TOOLS[source][1], to=to, subject=subject, body=body)


__all__ = ["Message", "sources", "which", "inbox", "send", "reply", "mark_read", "archive", "address_of",
           "messages_in", "NAMES", "ComposioError"]
