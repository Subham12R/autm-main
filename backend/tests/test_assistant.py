"""The general assistant: requests no exact phrase covers go to the writer with the chat and screen."""

import pytest

from autm.agent import assistant
from autm.connectors import mail
from autm.connectors.composio import CLIENT
from autm.tools.domains import connect
from tests.test_loop import APPS, FakeControl, FakeDecider, FakeGemma, FakeSession, tree
from autm.agent.loop import AgentLoop
from autm.actor.log import NullLog


class Writer(FakeGemma):
    """A writer that answers tool calls from a script and remembers what it was shown."""

    def __init__(self, *calls):
        super().__init__()
        self.script, self.seen = list(calls), []

    async def tool_calls(self, request, declarations, context="", max_tokens=220):
        self.seen.append((request, [d["function"]["name"] for d in declarations], context))
        return [self.script.pop(0)] if self.script else []


def agent(writer, session=None, decider=None, screen=("Inbox", "Reply")):
    return AgentLoop(session or FakeSession(), decider or FakeDecider(route="ui_action", conf=0.2), writer, APPS,
                     control=FakeControl([tree(*screen)]), decisions=NullLog())


async def test_talk_gets_an_answer_not_a_guessed_click():
    w = Writer(("assistant_say", {"text": "Sounds good, enjoy the break."}))
    s = FakeSession()
    await agent(w, s).run("ok I am going to take a little break now")
    assert s.finished().ok and s.finished().summary == "Sounds good, enjoy the break."
    request, tools, context = w.seen[0]
    assert "assistant_say" in tools and "assistant_on_screen" not in tools     # no Autopilot any more
    assert "On screen" in context and "Inbox" in context


def gmail(monkeypatch):
    sent = []

    async def connected(slug):
        return slug == "gmail"

    async def run(tool, **fields):
        sent.append((tool, fields))
        return {}
    monkeypatch.setattr(CLIENT, "api_key", "k")
    monkeypatch.setattr(CLIENT, "connected", connected)
    monkeypatch.setattr(CLIENT, "run", run)
    return sent


DRAFT = ("gmail_draft", {"to": "gdgkolkata25@gmail.com", "subject": "Following up on the MOU",
                         "body": "Hi, you asked us to ping on Friday. Any update on the MOU?"})


async def test_a_follow_up_uses_what_was_just_said_and_the_address_on_screen(monkeypatch):
    sent = gmail(monkeypatch)
    w = Writer(("assistant_say", {"text": "Who should I send it to?"}), DRAFT)
    a = agent(w, screen=("Inbox", "GDG Kolkata <gdgkolkata25@gmail.com>", "Reply"))
    await a.run("hmm the GDG Kolkata thing from friday")
    await a.run("just ask them about the MOU", source="voice")
    _, tools, context = w.seen[1]
    assert "the GDG Kolkata thing from friday" in context        # the chat so far went with it
    assert ("GMAIL_SEND_EMAIL", {"to": "gdgkolkata25@gmail.com", "subject": "Following up on the MOU",
                                 "body": "Hi, you asked us to ping on Friday. Any update on the MOU?"}) in sent


async def test_an_address_nobody_said_or_showed_is_asked_for_not_used(monkeypatch):
    sent = gmail(monkeypatch)
    s = FakeSession(answer="")                                      # you don't give one: nothing is sent
    a = agent(Writer(("assistant_say", {"text": "Who should I send it to?"}), DRAFT), session=s)
    await a.run("hmm the GDG Kolkata thing from friday")
    await a.run("just ask them about the MOU", source="voice")
    assert sent == [] and not s.finished().ok and "Who's it for" in s.finished().summary


async def test_an_email_without_a_clear_who_goes_through_the_assistant(monkeypatch):
    async def connected(slug):
        return slug == "gmail"
    monkeypatch.setattr(CLIENT, "api_key", "k")
    monkeypatch.setattr(CLIENT, "connected", connected)
    w = Writer()
    a = agent(w)
    a.task = "write a follow up regarding the email on my screen"
    a.advice = __import__("autm.memory", fromlist=["Advice"]).Advice()
    import asyncio
    skill, args = await a._route(asyncio.get_running_loop().create_future())
    assert skill == "assistant" and args["prefer"][0].name == "gmail.draft"


def test_spoken_addresses_become_addresses():
    assert mail.spoken_address("gdgkolkata twenty five at the red gmail dot com") == "gdgkolkata25@gmail.com"
    assert mail.spoken_address("dev at the rate subham dot me") == "dev@subham.me"
    assert mail.spoken_address("Priya") == "Priya"


@pytest.mark.parametrize("said, tool", [
    ("write an email to gdg at gmail dot com that hey, can you get back to me on the MOU", "gmail.draft"),
    ("open up Gmail and create a draft regarding the follow-up of MOU", "gmail.draft"),
    ("reply to the latest email saying ok", "mail.reply"),
])
def test_writing_isnt_mistaken_for_replying(said, tool):
    assert connect.intent(said) == tool


def test_screen_text_reads_titles_and_values_once():
    t = tree("Send", "Send", focused_text="Hi Priya")
    text = assistant.screen_text(t)
    assert text.count("Send") == 1 and "Hi Priya" in text
