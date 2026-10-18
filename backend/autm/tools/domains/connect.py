"""Your accounts: email (Gmail, Outlook, Apple Mail) and Slack, through Composio or this Mac.

Reading needs no OK. Sending always shows exactly what goes out (to, subject, text) on a confirm
card and only sends on Approve. When an app isn't connected yet, a card offers to connect it right
there (a sign-in page opens in your browser) instead of sending you to Settings.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from ...agent import osa
from ...connectors import mail, slack
from ...connectors.composio import CLIENT, TOOLKITS, ComposioError
from ...models.writer import NoModel
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, arg

log = logging.getLogger("autm.connect")

# MARK: which request is ours
#
# When Gmail, Outlook or Slack is connected, a request about it goes to these tools before a taught
# skill, the browser or the terminal: "check my emails and tell me if anything needs a deploy" once
# ran a taught browser skill that reported Done without answering, and "mark all my emails as read"
# became an osascript in the terminal.

MAIL = re.compile(r"\b(?:e-?mails?|mails?|inbox|gmail|outlook|hotmail)\b", re.I)
SLACK = re.compile(r"\bslack\b", re.I)
_THEM = re.compile(r"\b(?:him|her|them|it|that|this|the (?:last|latest|first|newest) one)\b", re.I)
_OPEN_ONLY = re.compile(r"^(?:open|launch|go to|switch to|show) (?:my |the )?(?:gmail|outlook|mail|apple mail|"
                        r"the mail app|slack)(?: app| website| tab)?$", re.I)
_MARK = re.compile(r"\bmark\b.*\b(?:as )?(?:read|red|reed|seen|done)\b|\bclear (?:my |the )?(?:unread|notifications)\b", re.I)
_ARCHIVE = re.compile(r"\barchive\b|\bclean (?:up )?(?:my |the )?inbox\b|\bclear (?:out )?(?:my |the )?inbox\b", re.I)
_LEAD = r"^(?:(?:okay|ok|so|hey|uh|um|can you|could you|please|now|and|then|also|just|i said you need to|i want you to)[,\s]+)*"
_REPLY = re.compile(_LEAD + r"(?:write |send |draft )?(?:a )?(?:reply|respond|answer(?! the)|write back|get back to)\b", re.I)
_SEND = re.compile(_LEAD + r"(?:send|write|draft|compose|shoot)\b"
                   r"|" + _LEAD + r"e-?mail\s+\w"
                   r"|\b(?:create|make|write|draft|compose|send|start)\s+(?:an?\s+|the\s+)?(?:new\s+|quick\s+)?(?:e-?mail|mail|draft)\b", re.I)
_READ = re.compile(r"\b(?:check|read|show|open|tell|what|whats|what's|any|anything|do i|did i|have i|is there|are there|"
                   r"summar\w*|go through|look|find|search|latest|newest|new|unread|backlogs?|important|urgent|got)\b", re.I)
_SLACK_READ = re.compile(r"\b(?:check|read|show|catch me up|what|whats|what's|any|latest|new)\b", re.I)


def intent(task: str, after_mail: bool = False) -> str | None:
    """The connector tool a request is for, or None. `after_mail`: the last request (a few minutes
    ago) was about email, so "write a reply to him" means that email."""
    t = task.strip().rstrip("?.!")
    if _OPEN_ONLY.match(t):
        return None                                    # "open gmail" opens it
    if SLACK.search(t):
        return "slack.read" if _SLACK_READ.search(t) and not re.search(r"\b(?:message|tell|ping|post|send|say)", t, re.I) \
            else "slack.send"
    mail_ = bool(MAIL.search(t)) or (after_mail and bool(_THEM.search(t) or _MARK.search(t) or _REPLY.search(t)))
    if not mail_:
        return None
    if _MARK.search(t):
        return "mail.mark_read"
    if _ARCHIVE.search(t):
        return "mail.archive"
    if _REPLY.search(t) or (after_mail and _THEM.search(t) and re.search(r"\breply\b", t, re.I)):
        return "mail.reply"                            # "reply…" leads; a "get back to me" inside the text doesn't count
    if _SEND.search(t):
        return "gmail.draft"
    if _READ.search(t):
        return "mail.check"
    return None


async def claims(task: str, after_mail: bool = False) -> str | None:
    """`intent()`, but only when the app it needs is connected through Composio (Apple Mail alone
    doesn't outrank a skill you taught)."""
    name = intent(task, after_mail)
    if name is None or not CLIENT.ready:
        return None
    named = mail.which(task)
    need = ["slack"] if name.startswith("slack") else [named] if named in TOOLKITS else ["gmail", "outlook"]
    try:
        for slug in need:
            if await asyncio.wait_for(CLIENT.connected(slug), 4):
                return name
    except asyncio.TimeoutError:
        log.info("composio didn't answer in time; not claiming %r", task)
    return None



async def offer_connect(ctx: Ctx, slug: str) -> str:
    """The inline connector card: connect `slug` now, or say what's missing."""
    name = TOOLKITS[slug].name
    if not CLIENT.ready:
        raise WidgetFailure(f"To use {name}, add a Composio key in Settings › Connectors")
    if not await ctx.confirm(f"Connect {name}?", "A sign-in page opens in your browser"):
        raise WidgetFailure(f"Okay, {name} stays off")
    try:
        await osa.open_url(await CLIENT.connect(slug))
    except ComposioError as e:
        raise WidgetFailure(str(e))
    raise WidgetFailure(f"Finish signing in to {name} in your browser, then ask me again")


# MARK: email

_LAST: dict = {}            # the messages last read out: {"source", "msgs", "at"}, for "reply to him", "mark them read"
LAST_S = 300
_ASKS = re.compile(r"\b(?:tell|whether|if (?:there|any|i)|anything|about|from|backlogs?|important|urgent|need|needs|"
                   r"deploy\w*|summar\w*|which|who|when|why|how many)\b", re.I)


def _remember(source: str, msgs: list[mail.Message]) -> None:
    _LAST.update(source=source, msgs=list(msgs), at=time.monotonic())


def recently_read() -> bool:
    return _recent() is not None


def _recent() -> tuple[str, list[mail.Message]] | None:
    if _LAST and time.monotonic() - _LAST["at"] <= LAST_S:
        return _LAST["source"], _LAST["msgs"]
    return None


async def _source(ctx: Ctx) -> str:
    named = mail.which(ctx.task)
    if named in TOOLKITS and not await CLIENT.connected(named):
        await offer_connect(ctx, named)
    return (await mail.sources(named))[0]


def _mail_error(e: Exception) -> WidgetFailure:
    if isinstance(e, osa.OsaError):
        return WidgetFailure("Allow Autm to control Mail in Privacy & Security › Automation" if e.not_allowed
                             else "Mail didn't answer. Is an account set up in Mail?")
    return WidgetFailure(str(e))


async def _read(source: str, limit: int = 5) -> tuple[int | None, list[mail.Message]]:
    try:
        return await mail.inbox(source, limit)
    except (ComposioError, osa.OsaError) as e:
        raise _mail_error(e)


async def _answer(ctx: Ctx, msgs: list[mail.Message], where: str) -> str | None:
    """Answer the request about these emails with the writer ("any backlogs to deploy?")."""
    listing = "\n".join(f"- From {m.sender}: {m.subject}" + (f" — {m.preview}" if m.preview else "") for m in msgs)
    try:
        await ctx.progress("Reading them")
        g = await ctx.gemma.generate("chat", f"My unread email in {where}:\n{listing}\n\nRequest: {ctx.task}\n"
                                     "Answer the request from these emails in one or two short spoken sentences. "
                                     "Name the sender when it helps. No lists, no markdown.", max_tokens=160)
    except NoModel:
        return None
    return " ".join(g.text.split()) or None


async def check_mail(ctx: Ctx) -> str:
    ctx.speak = True
    source = await _source(ctx)
    asks = bool(_ASKS.search(ctx.task))
    await ctx.progress(f"Reading {mail.NAMES[source]}")
    total, msgs = await _read(source, 10 if asks else 5)
    _remember(source, msgs)
    if not msgs:
        return f"No unread email in {mail.NAMES[source]}"
    if asks and (said := await _answer(ctx, msgs, mail.NAMES[source])):
        return said
    head = f"{total} unread" if total else f"{len(msgs)} new"
    lines = "; ".join(f"{m.sender}: {m.subject}" for m in msgs[:3])
    return f"{head} in {mail.NAMES[source]}. {lines}"


def _listing(msgs: list[mail.Message], n: int = 6) -> str:
    out = "\n".join(f"{m.sender} · {m.subject}" for m in msgs[:n])
    return out + (f"\n…and {len(msgs) - n} more" if len(msgs) > n else "")


async def _targets(ctx: Ctx) -> tuple[str, list[mail.Message]]:
    """The emails a "mark them read" / "archive" means: the ones just read out, else all unread."""
    if (r := _recent()) and r[1] and not re.search(r"\ball\b", ctx.task, re.I):
        return r
    source = await _source(ctx)
    await ctx.progress(f"Reading {mail.NAMES[source]}")
    _total, msgs = await _read(source, 50)
    return source, msgs


async def mark_read(ctx: Ctx) -> str:
    source, msgs = await _targets(ctx)
    if not msgs:
        return f"Nothing unread in {mail.NAMES[source]}"
    n = len(msgs)
    if not await ctx.confirm(f"Mark {n} email{'s' * (n != 1)} as read?", _listing(msgs)):
        raise WidgetFailure("Okay, I left them unread")
    try:
        done = await mail.mark_read(source, msgs)
    except (ComposioError, osa.OsaError) as e:
        raise _mail_error(e)
    _LAST.clear()
    return f"Marked {done or n} as read in {mail.NAMES[source]}"


async def archive(ctx: Ctx) -> str:
    source, msgs = await _targets(ctx)
    if not msgs:
        return f"Nothing to archive in {mail.NAMES[source]}"
    n = len(msgs)
    if not await ctx.confirm(f"Archive {n} email{'s' * (n != 1)}?", _listing(msgs) + "\n\nThey leave the inbox; nothing is deleted."):
        raise WidgetFailure("Okay, I left them in the inbox")
    try:
        done = await mail.archive(source, msgs)
    except (ComposioError, osa.OsaError) as e:
        raise _mail_error(e)
    _LAST.clear()
    return f"Archived {done or n} in {mail.NAMES[source]}"


def _which_message(task: str, msgs: list[mail.Message]) -> mail.Message | None:
    """"reply to Priya's email" -> Priya's; "reply to him" / "reply to the latest" -> the newest."""
    words = {w for w in re.findall(r"[a-z]{3,}", task.lower())} - {"reply", "email", "mail", "the", "latest", "last",
                                                                       "write", "that", "saying", "and", "tell"}
    for m in msgs:
        if words & set(re.findall(r"[a-z]{3,}", m.sender.lower())):
            return m
    return msgs[0] if msgs else None


async def reply_mail(ctx: Ctx) -> str:
    if (r := _recent()) and r[1]:
        source, msgs = r
    else:
        source = await _source(ctx)
        await ctx.progress(f"Reading {mail.NAMES[source]}")
        _total, msgs = await _read(source, 10)
    msg = _which_message(ctx.task, msgs)
    if msg is None:
        raise WidgetFailure(f"There's no unread email in {mail.NAMES[source]} to reply to")
    said = ctx.args.get("body") or (m.group(1) if (m := re.search(r"\b(?:saying|that|tell(?:ing)? (?:him|her|them))\s+(.+)$",
                                                                  ctx.task, re.I)) else "")
    try:
        await ctx.progress(f"Writing a reply to {msg.sender}")
        g = await ctx.gemma.generate("compose", f"A reply to this email from {msg.sender}.\nSubject: {msg.subject}\n"
                                     f"It said: {msg.preview or '(not shown)'}\n\nMy request: {ctx.task}\n"
                                     "Write only the reply's text: short, friendly, signed off without a name.",
                                     max_tokens=300)
        body = g.text.strip()
    except NoModel:
        body = said[:1].upper() + said[1:] if said else ""
    if not body:
        raise WidgetFailure("What should the reply say?")
    to = msg.address or msg.sender
    if not await ctx.confirm(f"Reply to {msg.sender}?", f"To: {to}\nRe: {msg.subject}\n\n{body}"[:600]):
        raise WidgetFailure("Okay, I didn't send it")
    await ctx.progress(f"Sending with {mail.NAMES[source]}")
    try:
        await mail.reply(source, msg, body)
    except (ComposioError, osa.OsaError) as e:
        raise _mail_error(e)
    return f"Replied to {msg.sender}"


async def _write_email(ctx: Ctx, to: str, about: str) -> tuple[str, str]:
    """(subject, body): written by the writer from a short description, else used as said."""
    if len(about.split()) >= 40:
        return about.split(".")[0][:60], about
    try:
        await ctx.progress("Writing the email")
        out = (await ctx.gemma.generate("compose", f"An email to {to}: {about}. "
                                        "First line: Subject: <subject>. Then the email.", max_tokens=400)).text.strip()
    except NoModel:
        return " ".join(about.split()[:6]).capitalize(), about[:1].upper() + about[1:]
    subject = ""
    if m := re.match(r"subject:\s*(.+)\n+", out, re.I):
        subject, out = m.group(1).strip(), out[m.end():].strip()
    return subject or " ".join(about.split()[:6]).capitalize(), out or about


async def send_email(ctx: Ctx) -> str:
    """Connected (Gmail, Outlook, or Apple Mail when asked for): write it, show it, send on Approve.
    Nothing connected: a filled-in Gmail draft in your browser, as before."""
    from .google import gmail_draft

    named = mail.which(ctx.task)
    if named in TOOLKITS and not await CLIENT.connected(named):
        return await offer_connect(ctx, named)
    srcs = await mail.sources(named)
    if srcs == ["apple_mail"] and named != "apple_mail":
        return await gmail_draft(ctx)
    source = srcs[0]
    about = ctx.args.get("body") or ctx.args.get("about") or await arg(ctx, "body", "what the email should say") or ""
    who = ctx.args.get("to") or await arg(ctx, "to", "who it's for: an email address or name") or ""
    if not about or not who:
        raise WidgetFailure("Who's it for, and what should it say?")
    to = await mail.address_of(mail.spoken_address(who))
    if not to:
        to = (await ctx.ask(f"What's {who}'s email address?", None) or "").strip()
        if not mail.EMAIL.match(to):
            raise WidgetFailure(f"I need an email address for {who}")
    if ctx.how == "assistant" and ctx.args.get("body"):      # the assistant already wrote it, from the chat and screen
        body = about
        subject = ctx.args.get("subject") or " ".join(about.split()[:6]).rstrip(",.").capitalize()
    else:
        subject, body = await _write_email(ctx, who, about)
        subject = ctx.args.get("subject") or subject
    if not await ctx.confirm(f"Send this email to {who}?", f"To: {to}\nSubject: {subject}\n\n{body}"[:600]):
        raise WidgetFailure("Okay, I didn't send it")
    await ctx.progress(f"Sending with {mail.NAMES[source]}")
    try:
        await mail.send(source, to, subject, body)
    except ComposioError as e:
        raise WidgetFailure(str(e))
    except osa.OsaError as e:
        raise WidgetFailure("Allow Autm to control Mail in Privacy & Security › Automation" if e.not_allowed
                            else f"Mail couldn't send it: {e}"[:120])
    return f"Sent to {who} with {mail.NAMES[source]}"


# MARK: Slack

async def _slack_ready(ctx: Ctx) -> None:
    if not await CLIENT.connected("slack"):
        await offer_connect(ctx, "slack")


async def slack_send(ctx: Ctx) -> str:
    await _slack_ready(ctx)
    to = ctx.group("to") or await arg(ctx, "to", "the channel or person, as named")
    text = ctx.group("text") or await arg(ctx, "text", "the message, as said")
    if not to or not text:
        raise WidgetFailure("Who should I message on Slack, and what should it say?")
    try:
        await ctx.progress("Finding them in Slack")
        target, said = await slack.find(to)
        text = text[:1].upper() + text[1:]
        if not await ctx.confirm(f"Send to {said} on Slack?", text[:400]):
            raise WidgetFailure("Okay, I didn't send it")
        await slack.send(target, text)
    except ComposioError as e:
        raise WidgetFailure(str(e))
    return f"Sent to {said} on Slack"


async def slack_read(ctx: Ctx) -> str:
    ctx.speak = True
    await _slack_ready(ctx)
    channel = ctx.group("channel") or await arg(ctx, "channel", "the Slack channel, as named")
    if not channel:
        raise WidgetFailure("Which Slack channel?")
    try:
        target, said = await slack.find("#" + channel.lstrip("#"))
        msgs = await slack.history(target)
    except ComposioError as e:
        raise WidgetFailure(str(e))
    if not msgs:
        return f"Nothing new in {said}"
    return f"Latest in {said}: " + "; ".join(msgs[:3])


TOOLS = [
    Tool("mail.check", "read my newest unread email", check_mail, [], risk="read",
         needs=r"\b(?:e-?mails?|mails?|inbox|gmail|outlook)\b",
         triggers=[r"^(?:check|read|show|open)(?: me)? (?:my |the )?(?:new |unread |latest )?(?:e-?mails?|mails?|inbox|gmail|outlook)(?: inbox)?$",
                   r"^(?:can you |could you |please )?(?:check|read|go through|look at|scan|summari[sz]e)(?: me)? (?:my |the )?(?:new |unread |latest |recent )?(?:e-?mails?|mails?|inbox|gmail|outlook)\b.+$",
                   r"^(?:check|read)(?: me)? (?:my |the )?(?:new |unread |latest )?(?:e-?mails?|mails?) (?:in|on|from) (?:gmail|outlook|apple mail|the mail app)$",
                   r"^(?:do i have|have i got|any) (?:any )?(?:new |unread )?(?:e-?mails?|mails?)\b.*$",
                   r"^what(?:'s| is) (?:new )?in my (?:inbox|mail|e-?mail|gmail|outlook)\b.*$"],
         examples=(["check my mail", "read my emails", "do I have any new emails", "what's in my inbox",
                    "check my gmail", "any unread mail", "read my outlook inbox", "show me my latest emails"],
                   ["anything new in my email?"]), spoken=True),
    Tool("mail.mark_read", "mark my unread emails as read", mark_read, [], risk="account",
         needs=r"\bmark\b|\bclear\b",
         triggers=[r"^(?:can you |please )?mark (?:all )?(?:of )?(?:my |the |these |those )?(?:unread )?(?:e-?mails?|mails?|inbox|messages in gmail)(?: (?:in|on) (?:gmail|outlook|apple mail))? (?:as )?(?:read|red|seen)$",
                   ],   # "mark them as read" only right after reading mail (claims(), after_mail)
         examples=(["mark all my emails as read", "mark my inbox as read", "mark these emails read",
                    "mark them as read", "mark my unread mail as read", "mark all my gmail as read",
                    "mark my emails as seen", "mark every unread email as read"], ["clear my unread emails"])),
    Tool("mail.archive", "archive the emails in my inbox", archive, [], risk="account", needs=r"\barchive\b|\bclean\b|\bclear\b",
         triggers=[r"^(?:can you |please )?archive (?:all )?(?:of )?(?:my |the |these |those )?(?:unread )?(?:e-?mails?|mails?|inbox)$"],
         examples=(["archive my emails", "archive them", "archive these emails", "archive all my unread mail",
                    "archive my inbox", "archive those emails", "archive all of my gmail", "archive the unread emails"],
                   ["clean up my inbox"])),
    Tool("mail.reply", "reply to an email I just heard about", reply_mail,
         [Param("body", description="what the reply should say, as said")], risk="external",
         needs=r"\b(?:reply|respond|answer|write back|get back)\b",
         # "reply to him" only right after reading mail (claims(), after_mail): elsewhere it's WhatsApp's
         triggers=[r"^(?:can you |please )?(?:write |send |draft )?(?:a )?(?:reply|respond) (?:to )?(?:the (?:last|latest|first|newest) e-?mail|\w+'s e-?mail)\b.*$"],
         examples=(["reply to him", "write a reply to her saying thanks", "reply to the latest email",
                    "reply to priya's email saying I'll be there", "respond to that saying sounds good",
                    "reply to the last email saying got it", "send a reply to kabir's email", "answer that email saying yes"],
                   ["write back to him that I'm in"])),
    Tool("slack.send", "send a Slack message to a channel or person", slack_send,
         [Param("to", description="the channel or person, as named", required=True),
          Param("text", description="the message, as said", required=True)],
         risk="external", needs=r"\bslack\b", prefill=True,
         triggers=[r"^(?:send |post )?(?:a )?slack(?: message)? to (?P<to>#?[\w.-]+(?: [\w]+)?),? (?:saying|that) (?P<text>.+)$",
                   r"^(?:message|tell|ping|post to|send) (?P<to>#?[\w.-]+(?: [\w]+)?) (?:on|in|over|via) slack,? (?:saying |that |: ?)?(?P<text>.+)$",
                   r"^(?:on|in) slack,? (?:message|tell|ping|post to) (?P<to>#?[\w.-]+(?: [\w]+)?),? (?:saying |that |: ?)?(?P<text>.+)$"],
         examples=(["message priya on slack saying the build is green", "post to #general on slack that standup moved",
                    "send a slack to rahul saying I'm running late", "tell the design channel on slack the mockups are up",
                    "on slack, ping kabir that the PR is ready", "slack message to #random saying happy friday",
                    "message the team on slack: deploy at 5", "tell ananya on slack thanks for the review"],
                   ["let #eng know on slack that prod is fixed"])),
    Tool("slack.read", "read the latest messages in a Slack channel", slack_read,
         [Param("channel", description="the Slack channel, as named", required=True)],
         risk="read", needs=r"\bslack\b",
         triggers=[r"^(?:check|read|show|catch me up on)(?: me)? (?:the )?(?:latest |new )?(?:messages )?(?:in |on )?(?:slack )?#(?P<channel>[\w-]+)(?: on slack)?$",
                   r"^(?:check|read|show)(?: me)? (?:my )?slack(?: channel)? #?(?P<channel>[\w-]+)$",
                   r"^what(?:'s| is) new (?:in|on) #?(?P<channel>[\w-]+) (?:on|in) slack$"],
         examples=(["read #general on slack", "check slack general", "what's new in design on slack",
                    "catch me up on #eng", "show me the latest messages in #random", "read my slack channel standup",
                    "check #announcements on slack", "what is new in marketing on slack"],
                   ["anything new in #support?"]), spoken=True),
]
