"""Item 5 regressions, one per failure in the logs: invalid tool arguments dropped in silence; and the
grounding that keeps a model's arguments to what was said."""

from autm.tools import registry
from autm.tools.calls import check, checked_call
from autm.tools.select import by_gemma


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


async def test_a_still_invalid_call_keeps_its_valid_grounded_part():
    m = Model([("notch_start_timer", {"seconds": "soon", "label": "pasta"})],
              [("notch_start_timer", {"seconds": "soon", "label": "pasta"})])
    pick = await by_gemma(m, "start the pasta timer", [TIMER], [TIMER.description], {TIMER.name: 0.4})
    assert pick.args == {"label": "pasta"}                   # never run on nothing, never on a made-up length
