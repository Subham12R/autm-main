"""tools/grounding.py: a model-filled argument must come from what was said, shown or asked for; what
isn't is dropped and asked for; sends and deletes a model picked get a card first."""

import pytest

from autm.tools import grounding, registry
from autm.tools.spec import Param, Tool


async def _run(ctx):
    return "ran"


SEND = Tool("chat.send", "send a message to someone", _run,
            [Param("to", description="who", required=True), Param("text", description="the message", required=True)],
            risk="external")
TIMER = registry.BY_NAME["notch.start_timer"]


@pytest.mark.parametrize("p, value, said, ok", [
    (Param("to"), "Archie", "message archie that I'm late", True),
    (Param("to"), "Rahul Sharma", "send it to priya", False),
    (Param("to"), "dev@subham.me", "email dev at the rate subham dot me", True),
    (Param("to"), "john@gmail.com", "email john about lunch", False),           # an address is said exactly or not at all
    (Param("url"), "https://youtube.com", "open youtube", True),
    (Param("seconds", "integer"), 300, "five minute timer", True),
    (Param("seconds", "integer"), 300, "start a timer", False),                 # no number said: none invented
    (Param("when"), "tomorrow 9am", "remind me tomorrow morning", True),
    (Param("when"), "friday 3pm", "remind me to call mom", False),
    (Param("text"), "Running late, sorry!", "tell archie I'm running late", True),   # asked to write: composed text is fine
    (Param("text"), "Happy birthday!", "open whatsapp", False),
    (Param("state", enum=["on", "off"]), "on", "dark mode", True),
    (Param("query", source="screen"), "Q3 report.pdf", "open that file", False),
])
def test_each_kind_of_value_comes_from_its_source(p, value, said, ok):
    assert grounding.grounded(p, value, said) is ok


def test_a_name_on_screen_or_in_the_chat_counts():
    p = Param("to")
    assert grounding.grounded(p, "GDG Kolkata", "email them", screen="From: GDG Kolkata <gdg@x.org>")
    assert grounding.grounded(p, "GDG Kolkata", "just ask them", history="the GDG Kolkata thing from friday")


def test_settle_keeps_the_good_part_and_says_what_it_dropped():
    kept, missing, dropped = grounding.settle(SEND, {"to": "Rahul", "text": "on my way", "colour": "red"},
                                              "text archie I'm on my way")
    assert kept == {"text": "on my way"} and [p.name for p in missing] == ["to"] and "to" in dropped
    kept, missing, _ = grounding.settle(TIMER, {"seconds": "soon"}, "start the timer")
    assert kept == {} and "seconds" not in kept


def test_cards_for_what_a_model_picked_that_sends_or_deletes():
    assert grounding.needs_card(SEND, "assistant") and grounding.needs_card(SEND, "decider")
    assert not grounding.needs_card(SEND, "rule")                   # you said it in so many words
    assert not grounding.needs_card(registry.BY_NAME["whatsapp.message"], "assistant")   # it shows its own card
    assert grounding.needs_card(registry.BY_NAME["reminders.complete"], "decider")       # if_inferred
    assert not grounding.needs_card(registry.BY_NAME["reminders.complete"], "rule")
    assert not grounding.needs_card(TIMER, "decider")


def test_every_tool_that_sends_or_deletes_is_carded_somewhere():
    from autm.tools.domains import connect
    for t in list(registry.TOOLS) + list(connect.TOOLS):
        if t.risk in ("external", "destructive"):
            assert t.name in grounding.SELF_CONFIRMING or t.confirm == "always" or grounding.needs_card(t, "decider"), t.name


async def test_a_model_picked_send_asks_first_and_no_means_nothing_runs():
    from autm.actor.log import NullLog
    from autm.agent.loop import AgentLoop
    from autm.tools.select import Pick
    from tests.test_loop import APPS, FakeControl, FakeDecider, FakeSession, tree
    ran = []

    async def run(ctx):
        ran.append(dict(ctx.args))
        return "sent"
    t = Tool("chat.send", "send a message to someone", run,
             [Param("to", required=True), Param("text", required=True)], risk="external")
    for approve, want in ((False, []), (True, [{"to": "Archie", "text": "late"}])):
        s = FakeSession(approve=approve)
        loop = AgentLoop(s, FakeDecider(), None, APPS, control=FakeControl([tree("Chats")]), decisions=NullLog())
        loop.task = "tell archie I'm late"
        loop.trace = {"asks": [], "confirms": []}
        try:
            await loop._do_tool({"pick": Pick(t, None, "assistant", 1.0, args={"to": "Archie", "text": "late"})}, None)
        except Exception as e:
            assert "left it" in str(e)
        assert ran == want and any(k == "confirm" for k, _ in s.sent)
