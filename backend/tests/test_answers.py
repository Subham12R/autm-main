"""Spoken questions get answered: live rates and prices, web facts, screen questions, Gemma for the rest."""

import pytest

from autm.agent import answer as answers
from autm.agent.answer import Answerer, live_need
from autm.agent.loop import AgentLoop
from autm.actor.log import NullLog
from autm.models.writer import Generation

from .test_eyes import FakeEyes, SeeingControl, seen
from .test_loop import APPS, FakeControl, FakeGemma, FakeDecider, FakeSession, tree


class TalkingGemma(FakeGemma):
    def __init__(self, reply="Photosynthesis is how plants turn light into sugar."):
        super().__init__()
        self.reply, self.prompts = reply, []

    async def generate(self, skill, user, max_tokens=160):
        self.prompts.append((skill, user))
        return Generation(text=self.reply, ttft_ms=0, tokens=0, tps=0)


def rates(table):
    async def get(url):
        get.urls.append(url)
        base = url.rsplit("/", 1)[-1].split("?")[0]
        return {"result": "success", "base_code": base, "rates": table}
    get.urls = []
    return get


@pytest.fixture
def prefs(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTM_DATA_DIR", str(tmp_path))
    from autm import settings
    return settings


@pytest.mark.parametrize("q, kind, base, quote, amount", [
    ("What is the current dollar value in comparison with Indian rupee", "fx", "USD", "INR", 1),
    ("convert 100 euros to rupees", "fx", "EUR", "INR", 100),
    ("how much is 5 lakh rupees in dollars", "fx", "INR", "USD", 500000),
    ("what's the dollar at", "fx", "USD", "INR", 1),
    ("what's 20 canadian dollars in USD", "fx", "CAD", "USD", 20),
])
def test_exchange_rate_questions(q, kind, base, quote, amount):
    n = live_need(q, home="INR")
    assert (n.kind, n.base, n.quote, n.amount) == (kind, base, quote, amount)


@pytest.mark.parametrize("q, kind", [
    ("what's bitcoin at", "crypto"),
    ("who won the champions league final", "web"),
    ("what's the latest news on the election", "web"),
    ("what is photosynthesis", None),
    ("do I have meetings today", None),          # personal: the calendar's job, not the web's
])
def test_what_needs_a_live_lookup(q, kind):
    n = live_need(q)
    assert (n.kind if n else None) == kind


def test_home_currency_follows_the_macs_region():
    assert answers.home_currency("en_IN") == "INR"
    assert answers.home_currency("en_GB") == "GBP"
    assert answers.home_currency("fr_FR") == "EUR"
    assert answers.home_currency("") == "USD"


async def test_rate_is_said_from_the_number_not_by_gemma():
    g, get = TalkingGemma(), rates({"INR": 88.4512, "EUR": 0.86})
    a = Answerer()
    said = await a.answer("what's the dollar at in rupees", g, live=True, home="INR", get_json=get)
    assert said == "1 USD is 88.45 INR right now."
    assert g.prompts == []                                   # no model ever states the rate
    assert get.urls[0].endswith("/USD")


async def test_follow_up_keeps_the_currency():
    get = rates({"INR": 88.45, "EUR": 0.86})
    a = Answerer()
    await a.answer("what's the dollar at in rupees", TalkingGemma(), live=True, get_json=get)
    assert a.follows_on("and in euros?")
    said = await a.answer("and in euros?", TalkingGemma(), live=True, get_json=get)
    assert said == "1 USD is 0.86 EUR right now."


async def test_second_source_when_the_first_fails():
    calls = []

    async def get(url):
        calls.append(url)
        if "er-api" in url:
            raise OSError("down")
        return {"base": "USD", "rates": {"INR": 88.0}}
    said = await Answerer().answer("100 dollars in rupees", TalkingGemma(), live=True, get_json=get)
    assert said == "100 USD is 8,800 INR right now, at 88 each."
    assert "frankfurter" in calls[1]


async def test_no_guessing_when_the_lookup_fails():
    async def down(url):
        raise OSError("offline")
    g = TalkingGemma(reply="It's about 83 rupees.")
    said = await Answerer().answer("what's the dollar at in rupees", g, live=True, get_json=down)
    assert said == "I couldn't check that online right now."
    assert g.prompts == []


async def test_live_answers_off_never_goes_online():
    async def boom(url):
        raise AssertionError("went online")
    said = await Answerer().answer("what's the dollar at in rupees", TalkingGemma(), live=False,
                                   get_json=boom, get_text=boom)
    assert "Live answers are off" in said


async def test_news_is_summarised_from_search_results_as_data():
    page = ('<a class="result__a" href="x">Final <b>result</b></a> ... '
            '<a class="result__snippet" href="x">Real Madrid beat Dortmund 2-0 in the final.</a>')

    async def get_text(url):
        assert "duckduckgo" in url and "champions" in url
        return page
    g = TalkingGemma(reply="Real Madrid won, beating Dortmund 2-0.")
    said = await Answerer().answer("who won the champions league final", g, live=True, get_text=get_text)
    assert said == "Real Madrid won, beating Dortmund 2-0."
    skill, prompt = g.prompts[0]
    assert skill == "live" and "<output>" in prompt and "Dortmund 2-0" in prompt


async def test_everything_else_is_gemma_on_this_mac():
    g = TalkingGemma()
    said = await Answerer().answer("what is photosynthesis", g, live=True,
                                   get_json=None, get_text=None)
    assert said.startswith("Photosynthesis")
    assert g.prompts[0][0] == "chat"


# MARK: through the agent loop

def run(q, gemma, control=None, eyes=None, decider=None, source="voice"):
    s = FakeSession()
    loop = AgentLoop(s, decider or FakeDecider(route="terminal", conf=0.27), gemma, APPS,
                     control=control or FakeControl([tree()]), decisions=NullLog(), eyes=eyes)
    return s, loop, loop.run(q, source)


async def test_spoken_rate_question_is_answered_out_loud_not_run_in_the_terminal(prefs, monkeypatch):
    get = rates({"INR": 88.45})
    monkeypatch.setattr(answers, "http_json", get)
    monkeypatch.setattr(answers, "home_currency", lambda *_: "INR")
    g = TalkingGemma()
    s, loop, go = run("What is the current dollar value in comparison with Indian rupee", g)
    await go
    assert "command" not in g.calls
    assert s.finished().ok and s.finished().summary == "1 USD is 88.45 INR right now."
    assert [p.text for t, p in s.sent if t == "speak"] == ["1 USD is 88.45 INR right now."]


async def test_plain_question_goes_to_gemma_not_decider_routes(prefs):
    g = TalkingGemma()
    s, _, go = run("why is the sky blue", g)
    await go
    assert "command" not in g.calls
    assert s.finished().ok and [p for t, p in s.sent if t == "speak"]


async def test_live_answers_setting_is_respected(prefs, monkeypatch):
    prefs.save_prefs({"live_answers": False})

    async def boom(url):
        raise AssertionError("went online")
    monkeypatch.setattr(answers, "http_json", boom)
    s, _, go = run("what's the dollar at in rupees", TalkingGemma())
    await go
    assert "Live answers are off" in s.finished().summary


async def test_screen_question_with_and_stays_one_look():
    c = SeeingControl([tree()], seen("Lake Bled at dawn", path="/tmp/s.png"))
    e = FakeEyes(answer="That's Lake Bled in Slovenia.")
    s, _, go = run("what's this wallpaper and where is it", TalkingGemma(), control=c, eyes=e)
    await go
    assert s.finished().ok and s.finished().summary == "That's Lake Bled in Slovenia."
    assert ("screen_text", "screen", True) in c.calls        # the wallpaper is the desktop, not a window


async def test_no_front_window_falls_back_to_the_whole_screen():
    class DesktopOnly(SeeingControl):
        async def screen_text(self, target="window", keep_image=False):
            self.calls.append(("screen_text", target, keep_image))
            return seen(path=None) if target == "window" else self.screen
    c = DesktopOnly([tree()], seen("Settings", path="/tmp/s.png"))
    s, _, go = run("what's this error", TalkingGemma(), control=c, eyes=FakeEyes())
    await go
    assert [x[1] for x in c.calls if x[0] == "screen_text"] == ["window", "screen"]
    assert s.finished().ok


async def test_bad_json_from_gemma_fails_politely(monkeypatch):
    class Garbled(FakeGemma):
        async def command(self, task):
            raise ValueError("no JSON object")
    from autm.agent import loop as loop_mod
    monkeypatch.setattr(loop_mod.AgentLoop, "_visible_terminal", lambda self, p: _none())
    s = FakeSession()
    await AgentLoop(s, FakeDecider(route="terminal"), Garbled(), APPS, control=FakeControl([tree()]),
                    decisions=NullLog()).run("tidy up the temp files in downloads")
    assert s.finished().summary == "I couldn't work out a command for that"


async def _none():
    return None
