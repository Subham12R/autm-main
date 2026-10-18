"""Your email, wherever it lives: Gmail or Outlook through Composio when connected, else Apple Mail
on this Mac (AppleScript, nothing leaves the Mac but what Mail itself sends).

`inbox()` reads the newest unread messages; `send()` sends one you've already approved.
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
        out.append(Message(_who(m.get("sender") or m.get("from") or m.get("From")),
                           str(m.get("subject") or "(no subject)").strip(), " ".join(str(preview).split())[:160]))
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
        msgs.append(Message(_who(sender), subject.strip() or "(no subject)"))
    return total, msgs


async def inbox(source: str, limit: int = 5) -> tuple[int | None, list[Message]]:
    """(unread count if known, newest unread messages)."""
    if source == "apple_mail":
        return await _apple_inbox(limit)
    data = await CLIENT.run(TOOLS[source][0], query="is:unread in:inbox" if source == "gmail" else None,
                            unread=True if source == "outlook" else None, count=limit)
    return None, messages_in(data, limit)


# MARK: sending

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


__all__ = ["Message", "sources", "which", "inbox", "send", "address_of", "messages_in", "NAMES", "ComposioError"]
