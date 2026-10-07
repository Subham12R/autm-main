"""Item 5 regressions, one per failure in the logs: invalid tool arguments dropped in silence, a cart
request filed as a to-do, an Autopilot reply cut off by the token limit."""

import json

import pytest

from autm.agent import autopilot
from autm.tools import registry
from autm.tools.calls import check, checked_call
from autm.tools.select import by_gemma
from tests.test_autopilot import FakeControl, hooks
from tests.test_autopilot import fast  # noqa: F401 (fixture)


class Model:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.contexts: list[str] = []

    async def tool_calls(self, request, declarations, context="", max_tokens=220):
        self.contexts.append(context)
        return self.replies.pop(0) if self.replies else []


TIMER = registry.BY_NAME["notch.start_timer"]
DARK = registry.BY_NAME["mac.dark_mode"]


async def test_invalid_arguments_get_one_retry_with_the_reason():
    m = Model([("notch_start_timer", {"seconds": "five minutes"})], [("notch_start_timer", {"seconds": 300})])
    got = await checked_call(m, "five minute timer", [TIMER])
    assert got.ok and got.args == {"seconds": 300} and got.tries == 2
    assert "seconds: expected integer" in m.contexts[1]


async def test_still_invalid_after_the_retry_is_reported_not_guessed():
    m = Model([("mac_dark_mode", {"state": "dim"})], [("mac_dark_mode", {"state": "sort of"})])
    got = await checked_call(m, "make it darkish", [DARK])
    assert not got.ok and "one of on, off" in got.error and got.tries == 2


async def test_a_tool_that_doesnt_exist_is_retried():
    m = Model([("make_it_dark", {})], [("mac_dark_mode", {"state": "on"})])
    got = await checked_call(m, "dark mode on", [DARK])
    assert got.ok and got.tool is DARK and "no tool called make_it_dark" in m.contexts[1]


def test_no_call_is_a_choice_not_an_error():
    assert check([], [DARK], require=False).error is None


async def test_the_selector_keeps_the_tool_but_not_bad_arguments():
    m = Model([("mac_dark_mode", {"state": "dim"})], [("mac_dark_mode", {"state": "dim"})])
    pick = await by_gemma(m, "switch the theme", [DARK], [DARK.description], {DARK.name: 0.4})
    assert pick.tool is DARK and pick.args == {}             # the tool asks for what it needs


def test_a_cart_request_is_autopilots_not_a_todo():
    # log 16:13:12: "add a one piece manga in my cart amazon" became a to-do with the whole sentence
    assert autopilot.wants("add a one piece manga in my cart amazon")
    assert autopilot.wants("can you add a item in my card in Amazon")    # "card": what speech heard


class RawSeer:
    loaded = True

    def __init__(self, *raw):
        self.raw = list(raw)

    async def see(self, image, system, prompt, max_tokens=300):
        return self.raw.pop(0) if self.raw else json.dumps({"action": "done", "summary": "ok"})


async def test_a_reply_cut_off_by_the_token_limit_still_acts():
    # log 05:42:19 and 16:14:26: valid JSON until the "thought" ran out of tokens -> "wasn't JSON", twice, stop
    cut = '```json\n{"step": "Add to cart", "action": "click", "mark": 2, "thought": "The goal is to add the hub to the cart and the button'
    ctl = FakeControl()
    h, _ = hooks()
    assert await autopilot.Autopilot(ctl, RawSeer(cut), None, h).run("add the usb hub to my cart") == "ok"
    assert any(c[0] == "click" for c in ctl.calls)


def test_a_cut_off_reply_without_an_action_is_not_invented():
    assert autopilot.salvage('{"thought": "The user wants to add an item to their cart. I need') == {}
