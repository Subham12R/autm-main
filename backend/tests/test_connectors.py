"""Connectors: Composio (Gmail, Outlook, Slack) and Apple Mail, with nothing sent before Approve."""

import re

import pytest

from autm.agent import rules
from autm.agent.apps.base import Ctx
from autm.agent.apps.notch import WidgetFailure
from autm.connectors import composio, mail, slack
from autm.connectors.composio import CLIENT, Composio, map_args
from autm.tools import select
from autm.tools.domains import connect


@pytest.mark.parametrize("said, tool", [
    ("check my mail", "mail.check"), ("read my emails", "mail.check"), ("do I have any new emails", "mail.check"),
    ("what's in my inbox", "mail.check"), ("check my gmail", "mail.check"),
    ("message priya on slack saying the build is green", "slack.send"),
    ("post to #general on slack that standup moved", "slack.send"),
    ("on slack, ping kabir that the PR is ready", "slack.send"),
    ("read #general on slack", "slack.read"), ("catch me up on #eng", "slack.read"),
    ("email priya that the report is ready", "gmail.draft"),
])
def test_phrases(said, tool):
    pick = select.by_rule(rules.clean(said))
    assert pick and pick.tool.name == tool, (said, pick and pick.tool.name)


def test_slack_phrases_keep_their_parts():
    pick = select.by_rule(rules.clean("message priya on slack saying the build is green"))
    assert pick.match.group("to") == "priya" and pick.match.group("text") == "the build is green"


def test_args_follow_the_tools_schema():
    gmail = {"properties": {"recipient_email": {"type": "string"}, "subject": {}, "body": {}}}
    outlook = {"properties": {"to_email": {}, "subject": {}, "body": {}}}
    listy = {"properties": {"to_recipients": {"type": "array"}, "message": {}}}
    f = {"to": "a@b.co", "subject": "Hi", "body": "Hello"}
    assert map_args(f, gmail) == {"recipient_email": "a@b.co", "subject": "Hi", "body": "Hello"}
    assert map_args(f, outlook) == {"to_email": "a@b.co", "subject": "Hi", "body": "Hello"}
    assert map_args(f, listy) == {"to_recipients": ["a@b.co"], "message": "Hello"}
    assert map_args({"to": "a@b.co", "count": None}, None) == {"recipient_email": "a@b.co"}


def test_messages_are_found_however_they_nest():
    gmail = {"messages": [{"sender": "Priya Rao <priya@x.in>", "subject": "Report", "preview": {"body": "Ready"}}]}
    outlook = {"response": {"value": [{"from": {"emailAddress": {"name": "Rahul", "address": "r@x"}},
                                       "subject": "Lunch?", "bodyPreview": "1pm"}]}}
    assert mail.messages_in(gmail)[0] == mail.Message("Priya Rao", "Report", "Ready", address="priya@x.in")
    assert mail.messages_in(outlook)[0] == mail.Message("Rahul", "Lunch?", "1pm", address="r@x")
    assert mail.messages_in({"nothing": 1}) == []


def test_slack_names_match_exact_first():
    items = [{"id": "C2", "name": "general-chat"}, {"id": "C1", "name": "general"},
             {"id": "U1", "name": "kp", "profile": {"real_name": "Kabir Puri"}}]
    assert slack._best(items, "#general")["id"] == "C1"
    assert slack._best(items, "kabir")["id"] == "U1"
    assert slack._best(items, "nobody") is None


def test_which_mail_was_named():
    assert mail.which("check my gmail") == "gmail"
    assert mail.which("read my outlook inbox") == "outlook"
    assert mail.which("check mail in apple mail") == "apple_mail"
    assert mail.which("check my mail") is None


# MARK: flows

class Fake:
    def __init__(self, approve=True, connected=("gmail",)):
        self.approve, self.connected, self.runs, self.confirms, self.opened = approve, set(connected), [], [], []


@pytest.fixture
def fake(monkeypatch):
    f = Fake()

    async def connected(slug):
        return slug in f.connected

    async def run(tool, **fields):
        f.runs.append((tool, {k: v for k, v in fields.items() if v is not None}))
        if tool == "SLACK_FIND_CHANNELS":
            return {"channels": [{"id": "C1", "name": "general"}]}
        if tool == "SLACK_FIND_USERS":
            return {"members": [{"id": "U9", "name": "priya", "real_name": "Priya Rao"}]}
        return {"ok": True}

    async def address_of(name):
        return "priya@x.in" if name.lower().startswith("priya") else None

    async def open_url(url):
        f.opened.append(url)

    monkeypatch.setattr(CLIENT, "api_key", "k")
    monkeypatch.setattr(CLIENT, "connected", connected)
    monkeypatch.setattr(CLIENT, "run", run)
    monkeypatch.setattr(mail, "address_of", address_of)
    monkeypatch.setattr(connect.osa, "open_url", open_url)
    return f


class NoWriter:
    async def generate(self, *a, **k):
        from autm.models.writer import NoModel
        raise NoModel("none")


def ctx_for(f: Fake, said: str, **args) -> Ctx:
    async def confirm(prompt, detail):
        f.confirms.append((prompt, detail))
        return f.approve

    async def ask(q, options):
        return ""

    async def progress(_):
        pass
    pick = select.by_rule(rules.clean(said))
    return Ctx(task=rules.clean(said), match=pick.match if pick else None, gemma=NoWriter(), ask=ask,
               confirm=confirm, progress=progress, args=args)


async def test_email_sends_only_after_approve(fake):
    out = await connect.send_email(ctx_for(fake, "email priya that the report is ready", to="priya",
                                           body="the report is ready"))
    assert out == "Sent to priya with Gmail"
    assert fake.confirms and "To: priya@x.in" in fake.confirms[0][1]
    assert fake.runs == [("GMAIL_SEND_EMAIL", {"to": "priya@x.in", "subject": "The report is ready",
                                               "body": "The report is ready"})]


async def test_a_declined_email_is_never_sent(fake):
    fake.approve = False
    with pytest.raises(WidgetFailure, match="didn't send"):
        await connect.send_email(ctx_for(fake, "email priya that the report is ready", to="priya",
                                         body="the report is ready"))
    assert fake.runs == []


async def test_slack_message_finds_the_person_and_asks(fake):
    fake.connected.add("slack")
    out = await connect.slack_send(ctx_for(fake, "message priya on slack saying the build is green"))
    assert out == "Sent to Priya Rao on Slack"
    assert fake.confirms[0] == ("Send to Priya Rao on Slack?", "The build is green")
    assert fake.runs[-1] == ("SLACK_SEND_MESSAGE", {"channel": "U9", "text": "The build is green"})


async def test_slack_not_connected_offers_to_connect_inline(fake, monkeypatch):
    async def link(slug):
        return f"https://connect.composio.dev/{slug}"
    monkeypatch.setattr(CLIENT, "connect", link)
    with pytest.raises(WidgetFailure, match="Finish signing in to Slack"):
        await connect.slack_send(ctx_for(fake, "message priya on slack saying hi"))
    assert fake.confirms[0][0] == "Connect Slack?" and fake.opened == ["https://connect.composio.dev/slack"]
    assert not any(t == "SLACK_SEND_MESSAGE" for t, _ in fake.runs)


async def test_without_a_key_it_says_where_to_add_one(fake, monkeypatch):
    monkeypatch.setattr(CLIENT, "api_key", None)
    with pytest.raises(WidgetFailure, match="Composio key in Settings › Connectors"):
        await connect.slack_send(ctx_for(fake, "message priya on slack saying hi"))


async def test_connecting_makes_a_managed_auth_config_once(monkeypatch):
    c = Composio()
    c.api_key = "k"
    calls = []

    async def call(method, path, **kw):
        calls.append((method, path, kw.get("json") or kw.get("params")))
        if (method, path) == ("GET", "/auth_configs"):
            return {"items": []}
        if (method, path) == ("POST", "/auth_configs"):
            return {"toolkit": {"slug": "gmail"}, "auth_config": {"id": "ac_1"}}
        if path == "/connected_accounts/link":
            return {"redirect_url": "https://x/link", "connected_account_id": "ca_1"}
        return {"status": "ACTIVE"}
    monkeypatch.setattr(c, "_call", call)
    assert await c.connect("gmail") == "https://x/link"
    assert ("POST", "/auth_configs", {"toolkit": {"slug": "gmail"},
                                      "auth_config": {"type": "use_composio_managed_auth"}}) in calls
    assert calls[2][2] == {"auth_config_id": "ac_1", "user_id": c.user_id}
    c._pending["gmail"].cancel()


async def test_a_failed_tool_says_what_the_app_said(monkeypatch):
    c = Composio()
    c.api_key = "k"

    async def call(method, path, **kw):
        if path.startswith("/tools/execute"):
            return {"successful": False, "error": "Invalid recipient"}
        return {"input_parameters": {"properties": {"recipient_email": {}}}}
    monkeypatch.setattr(c, "_call", call)
    with pytest.raises(composio.ComposioError, match=re.escape("Gmail said: Invalid recipient")):
        await c.run("GMAIL_SEND_EMAIL", to="x")


async def test_settings_lists_every_app(monkeypatch):
    from autm import settings
    monkeypatch.setattr(CLIENT, "api_key", None)
    rows = {c.slug: c.status for c in await settings.connectors()}
    assert rows == {"gmail": "needs_key", "outlook": "needs_key", "slack": "needs_key",
                    "apple_mail": "on_mac", "discord": "on_screen"}

    async def accounts(refresh=False):
        return {"gmail": "ACTIVE", "slack": "INITIATED"}
    monkeypatch.setattr(CLIENT, "api_key", "k")
    monkeypatch.setattr(CLIENT, "accounts", accounts)
    rows = {c.slug: c.status for c in await settings.connectors()}
    assert rows["gmail"] == "connected" and rows["slack"] == "connecting" and rows["outlook"] == "off"


# MARK: connected apps come first

@pytest.mark.parametrize("said, after_mail, tool", [
    ("Can you check my emails and tell if there are backlogs to deploy", False, "mail.check"),
    ("mark all my emails as red", False, "mail.mark_read"),
    ("mark them as read", True, "mail.mark_read"),
    ("mark them as read", False, None),
    ("write a reply to him", True, "mail.reply"),
    ("write a reply to him", False, None),
    ("archive my emails", False, "mail.archive"),
    ("email priya the report", False, "gmail.draft"),
    ("open gmail", False, None),
    ("message kustav on slack saying hi", False, "slack.send"),
    ("check slack general", False, "slack.read"),
    ("what's the weather", False, None),
])
def test_what_a_connector_claims(said, after_mail, tool):
    assert connect.intent(rules.clean(said) or said, after_mail) == tool


async def test_only_connected_apps_claim(fake):
    assert await connect.claims("check my emails and tell me what's urgent") == "mail.check"
    assert await connect.claims("message kustav on slack saying hi") is None      # Slack isn't connected
    fake.connected.add("slack")
    assert await connect.claims("message kustav on slack saying hi") == "slack.send"
    fake.connected.clear()
    assert await connect.claims("check my mail") is None                          # Apple Mail: a taught skill may win


class Writer:
    def __init__(self, text):
        self.text, self.prompts = text, []

    async def generate(self, skill, user, max_tokens=160):
        from autm.models.writer import Generation
        self.prompts.append(user)
        return Generation(self.text, 0.0, 0, 0.0)


@pytest.fixture
def inbox(fake, monkeypatch):
    msgs = [mail.Message("Kustav", "Deploy backlog", "3 PRs waiting for prod", "m1", "t1", "k@x.in"),
            mail.Message("Swiggy", "Your order", "", "m2", "t2", "no-reply@swiggy.in")]

    async def read(source, limit=5, query=None):
        return None, msgs
    monkeypatch.setattr(mail, "inbox", read)
    connect._LAST.clear()
    yield msgs
    connect._LAST.clear()


async def test_a_question_about_mail_is_answered(fake, inbox):
    ctx = ctx_for(fake, "check my emails and tell me if there are backlogs to deploy")
    ctx.gemma = Writer("Yes, Kustav says 3 PRs are waiting for prod.")
    assert await connect.check_mail(ctx) == "Yes, Kustav says 3 PRs are waiting for prod."
    assert "Deploy backlog" in ctx.gemma.prompts[0]
    assert connect.recently_read()


async def test_mark_read_asks_then_marks_those_emails(fake, inbox):
    await connect.check_mail(ctx_for(fake, "check my mail"))
    out = await connect.mark_read(ctx_for(fake, "mark them as read"))
    assert fake.confirms[0][0] == "Mark 2 emails as read?" and "Kustav · Deploy backlog" in fake.confirms[0][1]
    assert fake.runs[-1] == ("GMAIL_BATCH_MODIFY_MESSAGES", {"messageIds": ["m1", "m2"], "removeLabelIds": ["UNREAD"]})
    assert out == "Marked 2 as read in Gmail"


async def test_declined_mark_read_changes_nothing(fake, inbox):
    fake.approve = False
    with pytest.raises(WidgetFailure, match="left them unread"):
        await connect.mark_read(ctx_for(fake, "mark all my emails as read"))
    assert not any(t == "GMAIL_BATCH_MODIFY_MESSAGES" for t, _ in fake.runs)


async def test_reply_goes_to_the_email_just_read(fake, inbox):
    await connect.check_mail(ctx_for(fake, "check my mail"))
    ctx = ctx_for(fake, "write a reply to kustav saying I'll deploy at 6")
    ctx.gemma = Writer("Thanks Kustav, I'll deploy them at 6.")
    assert await connect.reply_mail(ctx) == "Replied to Kustav"
    assert fake.confirms[-1] == ("Reply to Kustav?", "To: k@x.in\nRe: Deploy backlog\n\nThanks Kustav, I'll deploy them at 6.")
    assert fake.runs[-1] == ("GMAIL_REPLY_TO_THREAD", {"thread_id": "t1", "to": "k@x.in",
                                                       "body": "Thanks Kustav, I'll deploy them at 6."})


async def test_connected_gmail_beats_a_taught_skill(fake, inbox):
    import asyncio
    from tests.test_loop import FakeControl, FakeDecider, FakeGemma, FakeSession, loop, tree
    agent = loop(FakeSession(), FakeDecider(), FakeGemma(), FakeControl([tree()]))
    agent.skills.match = lambda task: pytest.fail("the taught skill ran instead of Gmail")
    agent.task = rules.clean("Can you check my emails and tell if there are backlogs to deploy")
    agent.advice = __import__("autm.memory", fromlist=["Advice"]).Advice()
    skill, args = await agent._route(asyncio.get_running_loop().create_future())
    assert skill == "tool" and args["pick"].tool.name == "mail.check"
