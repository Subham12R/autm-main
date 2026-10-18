"""Your accounts: email (Gmail, Outlook, Apple Mail) and Slack, through Composio or this Mac.

Reading needs no OK. Sending always shows exactly what goes out (to, subject, text) on a confirm
card and only sends on Approve. When an app isn't connected yet, a card offers to connect it right
there (a sign-in page opens in your browser) instead of sending you to Settings.
"""

from __future__ import annotations

import re

from ...agent import osa
from ...connectors import mail, slack
from ...connectors.composio import CLIENT, TOOLKITS, ComposioError
from ...models.writer import NoModel
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, arg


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

async def check_mail(ctx: Ctx) -> str:
    ctx.speak = True
    named = mail.which(ctx.task)
    if named in TOOLKITS and not await CLIENT.connected(named):
        return await offer_connect(ctx, named)
    source = (await mail.sources(named))[0]
    await ctx.progress(f"Reading {mail.NAMES[source]}")
    try:
        total, msgs = await mail.inbox(source)
    except ComposioError as e:
        raise WidgetFailure(str(e))
    except osa.OsaError as e:
        raise WidgetFailure("Allow Autm to control Mail in Privacy & Security › Automation" if e.not_allowed
                            else "Mail didn't answer. Is an account set up in Mail?")
    if not msgs:
        return f"No unread email in {mail.NAMES[source]}"
    head = f"{total} unread" if total else f"{len(msgs)} new"
    lines = "; ".join(f"{m.sender}: {m.subject}" for m in msgs[:3])
    return f"{head} in {mail.NAMES[source]}. {lines}"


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
    to = await mail.address_of(who)
    if not to:
        to = (await ctx.ask(f"What's {who}'s email address?", None) or "").strip()
        if not mail.EMAIL.match(to):
            raise WidgetFailure(f"I need an email address for {who}")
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
                   r"^(?:check|read)(?: me)? (?:my |the )?(?:new |unread |latest )?(?:e-?mails?|mails?) (?:in|on|from) (?:gmail|outlook|apple mail|the mail app)$",
                   r"^(?:do i have|have i got|any) (?:any )?(?:new |unread )?(?:e-?mails?|mails?)\b.*$",
                   r"^what(?:'s| is) (?:new )?in my (?:inbox|mail|e-?mail|gmail|outlook)\b.*$"],
         examples=(["check my mail", "read my emails", "do I have any new emails", "what's in my inbox",
                    "check my gmail", "any unread mail", "read my outlook inbox", "show me my latest emails"],
                   ["anything new in my email?"]), spoken=True),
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
