"""Tools: every capability typed and declared, exact phrases, Gemma's tool calls, chaining."""

import re

import pytest

from autm.actor.log import NullLog
from autm.agent import osa, rules
from autm.agent.loop import AgentLoop
from autm.protocol import WidgetResult
from autm.tools import registry, select
from autm.tools.spec import ArgError, Param, Tool, parse_calls
from tests.test_loop import APPS, FakeControl, FakeGemma, FakeDecider, FakeSession, tree


def test_every_tool_is_declared_properly():
    for t in registry.TOOLS:
        d = t.declaration()["function"]
        assert re.fullmatch(r"[a-z0-9_]+", d["name"]), t.name
        assert t.description and t.risk
        assert set(d["parameters"]["required"]) <= set(d["parameters"]["properties"]), t.name
    for t in registry.NEW:                        # new tools carry their own training phrasings
        if t.domain == "browser":                 # browser keys: picked only with a browser in front, by rule
            continue
        train, held = t.examples
        assert len(train) >= 8 and len(held) >= 1, t.name


def test_gemma_tool_call_syntax():
    # real outputs from Gemma 4 E2B with thinking off
    one = '<|tool_call>call:calendar_add_event{minutes:45,title:<|"|>design review with Priya<|"|>,when:<|"|>next tuesday at 11<|"|>}<tool_call|>'
    two = ('<|tool_call>call:music_play{kind:<|"|>artist<|"|>,query:<|"|>arijit singh<|"|>}<tool_call|>'
           '<|tool_call>call:timer_start{label:<|"|>pasta<|"|>,seconds:1200}<tool_call|>')
    assert parse_calls(one) == [("calendar_add_event", {"minutes": 45, "title": "design review with Priya",
                                                         "when": "next tuesday at 11"})]
    assert parse_calls(two) == [("music_play", {"kind": "artist", "query": "arijit singh"}),
                                ("timer_start", {"label": "pasta", "seconds": 1200})]
    assert parse_calls('<|tool_call>call:x{text:<|"|>a, b: c<|"|>,on:true}<tool_call|>') == [("x", {"text": "a, b: c", "on": True})]
    assert parse_calls("Sure, here you go.") == []
    # markers dropped in decoding
    assert parse_calls('whatsapp_message{name:<|"|>archie<|"|>,text:<|"|>I\'m late<|"|>}') == \
        [("whatsapp_message", {"name": "archie", "text": "I'm late"})]
    assert parse_calls('a{x:1}b{y:<|"|>z<|"|>}') == [("a", {"x": 1}), ("b", {"y": "z"})]


def test_validation_coerces_and_reports():
    async def run(ctx):
        return ""
    t = Tool("x.y", "do it", run, [Param("n", "integer", required=True), Param("k", enum=["a", "b"]), Param("on", "boolean")])
    assert t.validate({"n": "12", "k": "A", "on": "yes", "junk": 1}) == {"n": 12, "k": "A", "on": True}
    with pytest.raises(ArgError) as e:
        t.validate({"k": "c"})
    assert e.value.missing == ["n"] and "k" in e.value.invalid
    assert t.validate({}, require=False) == {}


@pytest.mark.parametrize("text, tool", [
    ("turn the brightness up", "mac.brightness"), ("dim the screen", "mac.brightness"),
    ("turn on do not disturb", "mac.do_not_disturb"), ("lock the screen", "mac.lock_screen"),
    ("start a pomodoro", "timer.pomodoro"), ("pause the timer", "timer.pause"), ("start a stopwatch", "timer.stopwatch"),
    ("move my dentist to friday at 3", "calendar.move_event"), ("what do I have tomorrow", "calendar.agenda"),
    ("skip forward 30 seconds", "music.seek"), ("jump to 1:30", "music.seek"), ("repeat on", "music.repeat"),
    ("add milk to my shopping note", "notes.append"), ("search my notes for wifi", "notes.find"),
    ("what's on my clipboard", "clipboard.get"), ("summarize my clipboard", "clipboard.transform"),
    ("find the invoice pdf", "files.find"), ("find the pdf I downloaded yesterday", "files.find"),
    ("reveal my resume in finder", "files.open"),
    ("write a 1 minute teleprompter script about Autm", "prompter.write"), ("start the teleprompter", "prompter.start"),
    ("make the teleprompter slower", "prompter.speed"),
    ("set a timer for 5 minutes", "notch.start_timer"), ("what's the weather", "notch.show_weather"),
    ("write a 30 second teleprompter script about Autm", "prompter.write"),
    ("check off the reminder to call the bank", "reminders.complete"), ("tick off buy milk", "notch.complete_todo"),
    ("when am I free today", "calendar.free_time"), ("like this song", "music.like"), ("show the lyrics", "music.lyrics"),
    ("take a screenshot", "mac.screenshot"), ("keep my mac awake for 2 hours", "mac.keep_awake"),
    ("what did I copy earlier", "clipboard.history"), ("restore my previous clipboard", "clipboard.restore"),
])
def test_exact_phrases(text, tool):
    pick = select.by_rule(rules.clean(text))
    assert pick and pick.tool.name == tool


@pytest.mark.parametrize("text", [
    "go back a page", "search for RG", "open safari", "click the send button", "faster",
    "message mom that the weather is nice", "write an email about my calendar",
])
def test_near_misses_stay_with_the_rest_of_the_agent(text):
    assert select.by_rule(rules.clean(text)) is None


def test_clauses():
    assert select.clauses("play lo-fi and set a 25 minute timer") == ["play lo-fi", "set a 25 minute timer"]
    assert select.clauses("what's the weather") == []


class ToolControl(FakeControl):
    def __init__(self):
        super().__init__([tree()])

    async def widget(self, widget, action="show", text=None, seconds=None, **kw):
        self.calls.append(("widget", widget, action, text, seconds))
        return WidgetResult(ok=True, summary=f"{widget} {action}")


async def test_compound_request_runs_each_part(monkeypatch):
    scripts = []

    async def fake_run(script, language="AppleScript", timeout=10):
        scripts.append(script)
        return ""

    monkeypatch.setattr(osa, "run", fake_run)
    s, c = FakeSession(), ToolControl()
    decider = FakeDecider()
    decider.route = None
    await AgentLoop(s, decider, FakeGemma(), APPS, control=c, decisions=NullLog()).run(
        "set a 25 minute timer and play my liked songs on spotify")
    assert ("widget", "timers", "start", None, 1500) in c.calls
    assert any("spotify:collection:tracks" in sc for sc in scripts)
    assert s.finished().ok and "timers start" in s.finished().summary and "Liked Songs" in s.finished().summary


class CallingGemma(FakeGemma):
    """Gemma's native tool call, canned."""
    def __init__(self, calls):
        super().__init__()
        self.canned, self.requests = calls, []

    async def tool_calls(self, request, declarations, context="", max_tokens=220):
        self.requests.append((request, [d["function"]["name"] for d in declarations]))
        return self.canned


class PickDecider(FakeDecider):
    def __init__(self, description):
        super().__init__()
        self.description, self.route = description, None

    async def choose(self, state, instructions, options):
        from autm.models.cloud import Decision
        hit = next((o for o in options if o.endswith(self.description)), "something else")
        return Decision(hit, 0.9)

    async def predict(self, state, questions):
        from tests.test_notch_widgets import answer
        return {"answers": {k: answer(q, self.description, 0.9, 0.05) for k, q in questions.items()}}


async def test_paraphrase_gets_its_arguments_from_gemma(monkeypatch):
    scripts = []

    async def fake_run(script, language="AppleScript", timeout=10):
        scripts.append(script)
        return "Song A, Song B"

    monkeypatch.setattr(osa, "run", fake_run)
    g = CallingGemma([("notes_find", {"query": "router password"})])
    s = FakeSession()
    await AgentLoop(s, PickDecider("find which of my notes mention something"), g, APPS, control=ToolControl(),
                    decisions=NullLog()).run("where did I write down the router password in notes")
    assert g.requests and g.requests[0][1] == ["notes_find"]
    assert any("router password" in sc for sc in scripts)
    assert s.finished().ok and s.finished().summary.startswith("2 notes")


def test_every_decider_tool_has_phrasings():
    from autm.learn.tool_data import decider_tools, phrasings
    for t in decider_tools():
        train, held = phrasings(t)
        assert len(train) >= 4 and held, t.name


class ChoosingDecider:
    """Clef as tools/select.py asks it: one choice question; `probs` by tool name (the rest share what's left)."""
    def __init__(self, probs):
        import asyncio
        from autm.memory import hashed_embed
        self.ready, self.probs, self.questions = asyncio.Event(), probs, []
        self.ready.set()
        self.embed = hashed_embed(384)                       # word overlap stands in for the encoder

    async def predict(self, state, questions):
        self.questions.append(questions)
        (qid, q), = questions.items()
        rest = [k for k in q["criteria"] if k not in self.probs]
        left = max(0.0, 1 - sum(self.probs.values()))
        p = {k: self.probs.get(k, left / max(1, len(rest))) for k in q["criteria"]}
        top = max(p, key=p.get)
        return {"answers": {qid: {"choice": top, "confidence": p[top], "answer_confidence": p[top], "probabilities": p}}}


async def test_tool_pick_is_one_choice_over_the_shortlist_plus_none():
    from autm import prompts
    from autm.agent.loop import DECIDER_TOOLS
    d = ChoosingDecider({"timer.pause": 0.8})
    pick = await select.by_decider(d, "hold the countdown timer for a sec", DECIDER_TOOLS)
    assert pick and pick.tool.name == "timer.pause" and pick.how == "decider" and pick.confidence == 0.8
    (q,) = d.questions[0].values()
    assert q["type"] == "choice" and q["instructions"] == prompts.DECIDER_WHICH_TOOL
    assert len(q["criteria"]) == select.SHORTLIST + 1 and q["criteria"][select.NONE] == prompts.DECIDER_NO_TOOL
    assert "timer.pause" in q["criteria"] and len(pick.options) == select.SHORTLIST


@pytest.mark.parametrize("probs", [
    {"none": 0.7, "timer.pause": 0.2},                    # none of these: left alone
    {"timer.pause": 0.4},                                 # below the floor
    {"timer.pause": 0.46, "none": 0.4},                   # not clearly ahead of the runner-up
])
async def test_unsure_or_none_tool_picks_are_left_alone(probs):
    from autm.agent.loop import DECIDER_TOOLS
    assert await select.by_decider(ChoosingDecider(probs), "hold the countdown timer for a sec", DECIDER_TOOLS) is None


async def test_unsure_tool_pick_goes_to_gemma_but_a_sure_none_does_not():
    from autm.agent.loop import DECIDER_TOOLS
    g = CallingGemma([("timer_pause", {})])
    pick = await select.by_decider(ChoosingDecider({"timer.pause": 0.4, "none": 0.3}), "hold the countdown timer",
                                   DECIDER_TOOLS, gemma=g)
    assert pick and pick.tool.name == "timer.pause" and pick.how == "gemma" and len(g.requests) == 1
    g2 = CallingGemma([("timer_pause", {})])
    assert await select.by_decider(ChoosingDecider({"none": 0.8}), "hold the countdown timer", DECIDER_TOOLS,
                                   gemma=g2) is None and g2.requests == []


@pytest.mark.parametrize("said, item", [
    ("Create a to do to buy milk.", "buy milk"), ("Add buy milk to my to do list.", "buy milk"),
    ("Add a todo, buy milk.", "buy milk"), ("add a task to email the landlord", "email the landlord"),
    ("Put pay rent on my to do list", "pay rent"), ("Create a new to do: pay rent", "pay rent"),
])
def test_dictated_todos(said, item):
    pick = select.by_rule(rules.clean(said))
    assert pick and pick.tool.name == "notch.add_todo" and pick.args["text"] == item


def test_have_to_do_is_not_a_todo():
    assert rules.clean("I have to do laundry") == "I have to do laundry"


@pytest.mark.parametrize("said, name", [
    ("enable teach mode", ""), ("teach mode", ""), ("Hey Autm, start teach mode.", ""), ("I want to teach you something", ""),
    ("learn a new skill", ""), ("teach you how to send an invoice", "send an invoice"), ("learn how to export a pdf", "export a pdf"),
])
def test_teach_phrases(said, name):
    from autm.learn import teach
    assert teach.is_teach(rules.clean(said) or said) == name


@pytest.mark.parametrize("said", ["teach me spanish", "what is teach mode", "the teacher mode setting"])
def test_not_teach(said):
    from autm.learn import teach
    assert teach.is_teach(rules.clean(said) or said) is None


@pytest.mark.parametrize("said", ["remove the event from my calendar today", "delete the exam event",
                                  "cancel my dentist appointment", "delete the reminder to call mom"])
def test_deletes_route_to_delete(said):
    pick = select.by_rule(rules.clean(said))
    assert pick and pick.tool.name == "notch.delete"


# from the 2026-10-05 test session

@pytest.mark.parametrize("said, tool", [
    ("can you open YT in my Safari", "web.open"), ("find me a good music in YT that I have open in Safari", "youtube.search"),
    ("search youtube for lo-fi", "youtube.search"), ("google pizza near me", "web.search"),
    ("can you turn off my Wi-Fi", "mac.wifi"), ("turn on my Wi-Fi", "mac.wifi"),
    ("Minimise all the apps that I have open currently", "mac.hide_all"), ("show the desktop", "mac.hide_all"),
])
def test_session_requests_have_tools(said, tool):
    pick = select.by_rule(rules.clean(said))
    assert pick and pick.tool.name == tool


@pytest.mark.parametrize("said", ["Move the brightness to full", "open calendar", "open notion", "open figma",
                                  "open safari", "search for RG", "how it's going"])
def test_session_near_misses(said):
    pick = select.by_rule(rules.clean(said))
    assert pick is None or pick.tool.name not in ("calendar.move_event", "web.open", "files.find")


def test_whatsapp_text_drops_who_it_is_for():
    from autm.agent.apps.whatsapp import message_text
    assert message_text("hi to whoever is open") == "Hi"
    assert message_text("see you soon in the open chat") == "See you soon"


def test_volume_to_full_is_max():
    from autm.agent.apps.base import parse_volume
    assert parse_volume("can you increase my mac volume to a full").level == 100


@pytest.mark.parametrize("said", ["it's done", "Done", "okay done", "that's all", "finish recording"])
def test_done_phrases(said):
    from autm.learn import teach
    assert teach.is_done(said)


def test_decider_pick_needs_its_words():
    t = registry.BY_NAME["mac.mute"]
    assert select.allowed(t, "minimise all the apps that I have open") is not None
    assert select.allowed(registry.BY_NAME["timer.pause"], "pause the music") is not None
    assert select.allowed(registry.BY_NAME["files.find"], "how it's going") is not None


def test_gemma_cant_invent_numbers():
    import re as _re
    assert not select._NUMBERISH.search("can you decrease the brightness")
    assert select._NUMBERISH.search("set the brightness to 40") and select._NUMBERISH.search("give me half an hour")


def test_default_browser_aliases():
    a = rules.AppIndex({"dia": "company.thebrowser.dia", "safari": "com.apple.Safari"})
    assert a.find("dia browser") == ("dia", "company.thebrowser.dia")
    assert a.find("my browser")[1] == rules.default_browser()


def test_clauses_never_split_message_text():
    assert select.clauses("open youtube and play the first song") == ["open youtube", "play the first song"]
    assert select.clauses("message mom that I'm late and tired") == []
    assert select.clauses("search lofi on youtube then play the second one") == ["search lofi on youtube", "play the second one"]


def _yt_tree():
    from autm.protocol import AXNode
    def link(i, label, y, x=300):
        return AXNode(id=f"l{i}", role="AXLink", kind="link", label=label, frame=[x, y, 360, 40], enabled=True,
                      focused=False, children=[])
    nav = [link(0, "Home", 120, 10), link(1, "Subscriptions", 160, 10)]
    top = [link(2, "YouTube Home", 20, 10)]
    results = [link(3, "Lo-fi beats to study and relax", 200), link(4, "Lo-fi beats to study and relax", 200, 40),
               link(5, "Rainy night jazz for focus", 420), link(6, "Chill hip hop mix 2026", 640)]
    from tests.test_loop import Tree
    return Tree(app="company.thebrowser.dia", nodes=top + nav + results)


class PageControl(ToolControl):
    def __init__(self):
        super().__init__()
        self.trees = [_yt_tree()] * 20

    async def get_tree(self, app="frontmost", **_):
        return _yt_tree()

    async def click(self, node_id=None, **kw):
        self.calls.append(("click", node_id))


async def test_play_the_first_song_on_the_open_page():
    s, c = FakeSession(), PageControl()
    decider = FakeDecider()
    decider.route = None
    await AgentLoop(s, decider, FakeGemma(), APPS, control=c, decisions=NullLog()).run("play the second song")
    assert ("click", "l5") in c.calls                       # second distinct result, not a new search
    assert s.finished().ok and "Rainy night jazz" in s.finished().summary


def test_flows_are_well_formed():
    from autm.learn.flows import FLOWS, labels
    assert len({f.id for f in FLOWS}) == len(FLOWS)
    for f in FLOWS:
        assert f.train and f.heldout, f.id
        for tool, _ in f.steps:
            assert tool in registry.BY_NAME, (f.id, tool)
    rows = labels()
    assert rows and all(r["expect"] in registry.BY_NAME for r in rows)
    # held-out phrasings never become training labels
    held = {h.lower() for f in FLOWS for h in f.heldout}
    assert not any(r["request"].lower() in held for r in rows)


@pytest.mark.parametrize("said, tool", [
    ("make a google sheet of my expenses: rent 20000, food 8000", "sheets.create"),
    ("fill this sheet with the 12 months", "sheets.fill"), ("write a google doc about our launch plan", "docs.write"),
    ("email priya that the report is ready", "gmail.draft"), ("directions to the airport", "maps.directions"),
    ("open google and search best laptops", "web.search"), ("open dia and search for flights to goa", "web.search"),
    ("take me to my gmail", "web.open"),
])
def test_companion_phrases(said, tool):
    pick = select.by_rule(rules.clean(said))
    assert pick and pick.tool.name == tool


@pytest.mark.parametrize("said", ["write an email about my calendar", "open whatsapp and search for RG",
                                  "take me to the airport"])
def test_companion_near_misses(said):
    pick = select.by_rule(rules.clean(said))
    assert pick is None or pick.tool.name not in ("gmail.draft", "web.search", "web.open")


def test_ordinals_are_not_durations():
    from autm.tools.domains.page import PAGE_REF
    assert PAGE_REF.search("play the first song") and PAGE_REF.search("open the second result")
    assert not PAGE_REF.search("write me a 30 second teleprompter script") and not PAGE_REF.search("set a 2 second timer")
