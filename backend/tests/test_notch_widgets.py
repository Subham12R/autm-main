import json
"""Notch widgets: which requests open a widget, what Swift is asked, and when Laya speaks."""

from datetime import datetime

import pytest

from autm.agent import rules
from autm.agent.apps import notch
from autm.agent.loop import AgentLoop
from autm.protocol import WidgetActionKind, WidgetKind, WidgetResult
from tests.test_loop import APPS, FakeControl, FakeGemma, FakeLaya, FakeSession, tree


@pytest.mark.parametrize("text, intent", [
    ("what's the weather", "show_weather"),
    ("Hey Autm, what's the weather like today?", "show_weather"),
    ("is it going to rain", "show_weather"),
    ("show my calendar", "show_calendar"),
    ("what's on my calendar today", "show_calendar"),
    ("what's my next meeting", "show_calendar"),
    ("show me my reminders", "show_reminders"),
    ("remind me to call mom in 20 minutes", "add_reminder"),
    ("add buy milk to my to-do list", "add_todo"),
    ("add buy milk to my todos", "add_todo"),
    ("check off buy milk", "complete_todo"),
    ("what's on my to-do list", "show_todos"),
    ("set a timer for 5 minutes", "start_timer"),
    ("set a 10 minute pasta timer", "start_timer"),
    ("start a pasta timer for 10 minutes", "start_timer"),
    ("cancel the timer", "stop_timers"),
    ("what's playing", "show_music"),
    ("how much battery is left", "show_system"),
    ("show the notch", "show_home"),
    ("how much screen time today", "show_screentime"),
    ("which apps did I use the most today", "show_screentime"),
    ("what are my agents doing", "show_coding"),
    ("is claude code still running", "show_coding"),
    ("show my coding sessions", "show_coding"),
    ("how much battery do my airpods have", "show_batteries"),
    ("show battery levels", "show_batteries"),
    ("how much battery is left", "show_system"),      # the Mac's own battery stays in System
])
def test_widget_requests(text, intent):
    found = notch.match(rules.clean(text))
    assert found and found[0].key == intent


@pytest.mark.parametrize("text", [
    "open calendar",                                  # the app, not the widget
    "message mom that the weather is nice",           # a message about the weather
    "play the weather girls on spotify",
    "write an email about my calendar",
    "mark this email as done",
    "add a column to the spreadsheet",
])
def test_other_requests_are_left_alone(text):
    assert notch.match(rules.clean(text)) is None


@pytest.mark.parametrize("text, seconds", [
    ("5 minutes", 300), ("a minute", 60), ("90 seconds", 90), ("1 hour 30 minutes", 5400),
    ("an hour and a half", 5400), ("half an hour", 1800), ("2 and a half minutes", 150),
    ("ten minutes", 600), ("set a timer for 25 mins", 1500), ("nothing here", None),
])
def test_parse_duration(text, seconds):
    assert notch.parse_duration(text) == seconds


def test_parse_when():
    now = datetime(2026, 10, 4, 14, 0)
    assert notch.parse_when("call mom in 20 minutes", now) == ("call mom", 1200)
    assert notch.parse_when("take out the trash at 7pm", now) == ("take out the trash", 5 * 3600)
    assert notch.parse_when("stand up at 9 tomorrow", now)[1] == 19 * 3600
    assert notch.parse_when("check the oven at 3", now) == ("check the oven", 3600)     # 3 pm, not 3 am
    assert notch.parse_when("buy milk", now) == ("buy milk", None)


class WidgetControl(FakeControl):
    def __init__(self, result=WidgetResult(ok=True, summary="24° and clear in Gurugram")):
        super().__init__([tree()])
        self.result = result

    async def widget(self, widget, action="show", text=None, seconds=None, **_):
        self.calls.append(("widget", widget, action, text, seconds))
        return self.result


async def run(text, source="voice", control=None):
    s, c = FakeSession(), control or WidgetControl()
    laya = FakeLaya()
    laya.route = None                                  # widgets come before Laya routing
    await AgentLoop(s, laya, FakeGemma(), APPS, control=c).run(text, source)
    return s, c


async def test_weather_shows_widget_and_speaks_for_voice():
    s, c = await run("what's the weather")
    assert c.calls == [("widget", "weather", "show", None, None)]
    assert s.finished().ok and s.finished().summary == "24° and clear in Gurugram"
    spoken = [p.text for t, p in s.sent if t == "speak"]
    assert spoken == ["24° and clear in Gurugram"]


async def test_typed_request_is_not_spoken():
    s, _ = await run("what's the weather", source="text")
    assert not [p for t, p in s.sent if t == "speak"]


async def test_timer_and_todo_arguments():
    _, c = await run("set a pasta timer for 10 minutes")
    assert c.calls == [("widget", "timers", "start", "Pasta", 600)]
    _, c = await run("add buy milk to my to-do list")
    assert c.calls == [("widget", "todos", "add", "buy milk", None)]
    _, c = await run("remind me to call mom in 20 minutes")
    assert c.calls == [("widget", "reminders", "add", "call mom", 1200)]


async def test_failure_is_reported_not_spoken():
    s, _ = await run("check off buy milk",
                     control=WidgetControl(WidgetResult(ok=False, summary="I couldn't find that to-do")))
    assert not s.finished().ok and s.finished().summary == "I couldn't find that to-do"
    assert not [p for t, p in s.sent if t == "speak"]


def test_widget_request_shape():
    from autm.protocol import Widget
    w = Widget(widget=WidgetKind("timers"), action=WidgetActionKind("start"), seconds=300)
    assert w.model_dump(exclude_none=True) == {"widget": "timers", "action": "start", "seconds": 300}


# MARK: decision pipeline (rule -> Laya -> policy) and learning from it

from autm import prompts
from autm.actor.log import NullLog
from autm.agent import notch_pipeline
from autm.learn.data import from_log


class PickingLaya(FakeLaya):
    """Answers the notch questions with a fixed pick."""
    def __init__(self, pick, conf=0.9, about=0.9):
        super().__init__()
        self.pick, self.conf, self.about, self.asked = pick, conf, about, []
        self.route = None

    async def predict(self, state, questions):
        self.asked.append(state["request"])
        said = prompts.laya_notch_does(self.pick)
        return {"answers": {k: {"noul": self.about if k == "notch" else
                                self.conf if q["instructions"] == said else 0.1}
                            for k, q in questions.items()}}


async def run_laya(text, laya, session=None, control=None, decisions=None):
    s, c, d = session or FakeSession(), control or WidgetControl(), decisions or NullLog()
    await AgentLoop(s, laya, FakeGemma(), APPS, control=c, decisions=d).run(text, "text")
    return s, c, d


async def test_laya_catches_a_paraphrase_rules_miss():
    _, c, d = await run_laya("is it chilly outside", PickingLaya("show the weather"))
    assert [x for x in c.calls if x[0] == "widget"] == [("widget", "weather", "show", None, None)]
    pick = next(e for e in d.entries if e.get("kind") == "tool")
    assert pick["tool"] == "notch.show_weather" and pick["domain"] == "notch"
    assert pick["how"] == "laya" and pick["options"][pick["choice"]] == "show the weather"
    assert any(e.get("outcome") == "ok" for e in d.entries)


async def test_unsure_or_off_topic_picks_are_ignored():
    for laya in (PickingLaya("show the weather", conf=0.4), PickingLaya("show the weather", about=0.2),
                 PickingLaya("show the weather", conf=0.2)):
        assert await notch_pipeline.by_laya(laya, "is it chilly outside") is None


async def test_requests_without_widget_words_never_reach_laya():
    laya = PickingLaya("show the weather")
    assert await notch_pipeline.by_laya(laya, "click the blue button") is None
    assert laya.asked == []


@pytest.mark.parametrize("text, pick", [
    ("what's on my calendar this week", "add an event to my calendar"),   # a look, never a change
    ("message mom about the weather", "show the weather"),               # widgets don't message
    ("my meeting notes are in drive", "start a timer"),                  # no timer word
])
async def test_policy_refuses_picks_that_dont_fit(text, pick):
    assert await notch_pipeline.by_laya(PickingLaya(pick), text) is None


class DeleteControl(WidgetControl):
    """Swift's side of deleting: `value=find` lists matches, `value=<id>` deletes that one."""
    def __init__(self, found):
        super().__init__()
        self.found, self.deleted = found, []

    async def widget(self, widget, action="show", text=None, seconds=None, value=None, **kw):
        self.calls.append(("widget", widget, action, text, value))
        if value == "find":
            return WidgetResult(ok=True, summary=json.dumps(self.found))
        self.deleted.append(value)
        return WidgetResult(ok=True, summary="Deleted")


async def run_with(text, control, session):
    laya = FakeLaya()
    laya.route = None
    await AgentLoop(session, laya, FakeGemma(), APPS, control=control).run(text, "text")
    return session


async def test_deleting_an_event_finds_it_and_asks_first():
    c = DeleteControl([{"id": "E1", "title": "Exam for CP", "when": "Mon 5 Oct, 10:00 AM"}])
    s = await run_with("remove the exam event from my calendar today", c, FakeSession(approve=True))
    find = c.calls[0]
    assert find[1:3] == ("calendar", "remove") and find[3] == "exam" and find[4] == "find"
    assert any(t == "confirm" for t, _ in s.sent)
    assert c.deleted == ["E1"] and s.finished().ok


async def test_deleting_nothing_when_you_say_no():
    c = DeleteControl([{"id": "E1", "title": "Exam for CP", "when": "Mon 5 Oct"}])
    s = await run_with("delete the exam event", c, FakeSession(approve=False))
    assert c.deleted == [] and not s.finished().ok


async def test_deleting_everything_is_refused():
    c = DeleteControl([])
    s = await run_with("delete all my events", c, FakeSession(approve=True))
    assert not c.calls and not s.finished().ok and "one at a time" in s.finished().summary


async def test_account_writes_ask_first_when_laya_picked_them():
    session = FakeSession(approve=False)
    s, c, d = await run_laya("pencil in dentist tomorrow at 10am", PickingLaya("add an event to my calendar"),
                             session=session)
    assert not [x for x in c.calls if x[0] == "widget"]   # you said no: nothing added
    assert any(t == "confirm" for t, _ in s.sent)
    assert any(e.get("outcome") == "denied" for e in d.entries)


async def test_exact_event_request_adds_without_asking():
    s, c = await run("add lunch with Rahul tomorrow at 1pm to my calendar", source="text")
    (_, widget, action, text, _), = c.calls
    assert (widget, action, text) == ("calendar", "add", "Lunch with Rahul")
    assert not any(t == "confirm" for t, _ in s.sent)


def test_parse_event():
    now = datetime(2026, 10, 4, 14, 0)
    ev = notch.parse_event("lunch with Rahul tomorrow at 1pm for 90 minutes", now)
    assert (ev.title, ev.start, ev.minutes, ev.all_day) == ("Lunch with Rahul", datetime(2026, 10, 5, 13, 0), 90, False)
    ev = notch.parse_event("project review on friday", now)
    assert ev.all_day and ev.start == datetime(2026, 10, 9)
    assert notch.parse_event("design sync on oct 9 at 4pm", now).start == datetime(2026, 10, 9, 16, 0)
    assert notch.parse_event("dinner tonight", now).explicit is False       # 8 pm was a guess
    assert notch.parse_event("something", now).start is None


def test_logged_picks_become_training_examples():
    labels = notch_pipeline.options()[0]
    ok = {"kind": "notch", "task": "is it chilly outside", "options": labels,
          "choice": labels.index("show the weather"), "how": "laya", "outcome": "ok"}
    denied = dict(ok, task="pencil in gym", choice=labels.index("add an event to my calendar"), outcome="denied")
    failed = dict(ok, outcome="failed")
    ok_ex = from_log([ok])
    yes = {e.question["instructions"]: e.target for e in ok_ex}
    assert yes[prompts.LAYA_IS_NOTCH] == 1 and yes[prompts.laya_notch_does("show the weather")] == 1
    assert yes[prompts.laya_notch_does("start a timer")] == 0
    (no,) = from_log([denied])
    assert no.question["instructions"] == prompts.laya_notch_does("add an event to my calendar") and no.target == 0
    assert from_log([failed]) == []


def test_every_intent_has_a_policy_and_training_phrases():
    from autm.learn.notch_data import PHRASES
    keys = {i.key for i in notch.NOTCH.intents}
    assert keys == set(notch.POLICY) == set(PHRASES)


# MARK: Ask Autm

from autm.agent import chat
from autm.protocol import ChatTurn


class ChatGemma:
    def __init__(self):
        self.prompts = []

    async def generate(self, skill, user, max_tokens=160):
        from autm.models.gemma import Generation
        self.prompts.append((skill, user))
        return Generation("Paris is the capital of France.", 0, 8, 0)


@pytest.mark.parametrize("text, action", [
    ("what's the weather", True), ("open safari", True), ("set a timer for 5 minutes", True),
    ("play my liked songs on spotify", True), ("message mom that I'm late", True),
    ("what is the capital of france", False), ("explain how a notch works", False), ("why is the sky blue", False),
])
def test_chat_tells_actions_from_questions(text, action):
    assert chat.is_action(text, APPS) is action


async def test_chat_answers_questions_with_gemma_and_runs_actions():
    g, queued = ChatGemma(), []
    r = await chat.reply("what is the capital of france", [ChatTurn(role="user", text="hi"),
                                                           ChatTurn(role="autm", text="Hello!")],
                         g, APPS, lambda t, s: queued.append(t))
    assert not r.task and r.text.startswith("Paris") and queued == []
    assert g.prompts[0][0] == "chat" and "You: hi" in g.prompts[0][1]
    r = await chat.reply("set a timer for 5 minutes", None, g, APPS, lambda t, s: queued.append(t))
    assert r.task and queued == ["set a timer for 5 minutes"]
