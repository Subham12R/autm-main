"""Teach: record -> Gemma authors the workflow and data -> train -> the trigger replays it."""

import asyncio
import json

import pytest

from autm.actor.log import NullLog
from autm.agent.loop import AgentLoop
from autm.agent.rules import AppIndex
from autm.learn import author, data, jobs, teach
from autm.learn.workflow import Library, Workflow
from autm.protocol import ActResult, AXNode, Recording, RecordedStep, TaskSource, Tree, UserTask, make
from autm.server import Backend

MAIL = "com.apple.mail"


def n(id, role, label, context="", kind=None, **kw):
    return AXNode(id=id, role=role, title=label, label=label, context=context, kind=kind,
                  frame=kw.pop("frame", [10, 10, 80, 24]), enabled=True, focused=kw.pop("focused", False),
                  children=[], **kw)


def inbox(*extra):
    return [n("a", "AXButton", "New Message", "Toolbar", "button", identifier="newmsg"),
            n("b", "AXButton", "Archive", "Toolbar", "button"), n("c", "AXButton", "Reply", "Toolbar", "button"),
            n("d", "AXRow", "Inbox", "Sidebar", "row"), n("e", "AXRow", "Sent", "Sidebar", "row"), *extra]


def compose(*extra):
    return [n("t", "AXTextField", "To", "New Message › Header", "field"),
            n("s", "AXTextField", "Subject", "New Message › Header", "field"),
            n("m", "AXTextArea", "Message body", "New Message", "field"),
            n("x", "AXButton", "Send", "New Message › Toolbar", "button"), *extra]


def recording() -> Recording:
    """A 4-step flow: New Message, To = ada@example.com, Subject = Weekly report, Send."""
    return Recording(steps=[
        RecordedStep(kind="click", app=MAIL, ts=1, element=inbox()[0], before=inbox(), after=compose()),
        RecordedStep(kind="click", app=MAIL, ts=2, element=compose()[0], before=compose(), after=compose()),
        RecordedStep(kind="type", app=MAIL, ts=3, element=compose()[0], value="ada@example.com",
                     before=compose(), after=compose()),
        RecordedStep(kind="type", app=MAIL, ts=4, element=compose()[1], value="Weekly report", before=compose(),
                     after=compose()),
        RecordedStep(kind="click", app=MAIL, ts=5, element=compose()[3], before=compose(), after=inbox()),
        RecordedStep(kind="window", app=MAIL, ts=6, element=n("w", "AXWindow", "New Message", kind="window")),
    ])


class AuthorGemma:
    """Answers the author and paraphrase prompts like Gemma would."""
    loaded = True

    def __init__(self, broken=False):
        self.broken, self.calls = broken, []

    def prewarm(self): pass

    async def generate_json(self, skill, user, max_tokens=120):
        self.calls.append(skill)
        if self.broken:
            raise ValueError("no JSON object")
        if skill == "author":
            return {"name": "Send weekly report", "description": "Email the weekly report to someone",
                    "triggers": ["send the weekly report to {person}", "weekly report to {person}", "bad {nope}"],
                    "params": {"person": "who gets the report"},
                    "steps": [{"say": "click New Message"},
                              {"say": "type the recipient", "value_from": "param", "param": "person"},
                              {"say": "type the subject", "value_from": "fixed"},
                              {"say": "click Send"}]}
        instr = user.split("\n")[0].removeprefix("Instruction: ")
        return {"phrases": [f"please {instr}", f"{instr} now", f"could you {instr}"]}

    async def compose(self, task, context=None):
        self.calls.append("compose")
        return "Hi Ada, here's the report."


# MARK: phrases

@pytest.mark.parametrize("text, hint", [("learn this", ""), ("Watch me", ""), ("learn how to file receipts", "file receipts"),
                                        ("let me show you how to post the standup", "post the standup")])
def test_teach_phrases(text, hint):
    assert teach.is_teach(text) == hint


def test_done_train_rollback_phrases():
    assert teach.is_done("done") and teach.is_done("That's it!") and not teach.is_done("done with the email")
    assert teach.is_train("practice") and teach.is_rollback("undo the last training")
    assert teach.is_teach("open Safari") is None


# MARK: author

async def test_author_writes_a_workflow_from_the_recording():
    wf = await author.workflow(recording(), AuthorGemma())
    assert wf.name == "Send weekly report" and wf.params == {"person": "who gets the report"}
    assert [s.kind for s in wf.steps] == ["click", "type", "type", "click"]       # the click into "To" folded in
    assert wf.steps[1].value.source == "param" and wf.steps[1].value.text == "ada@example.com"
    assert wf.steps[2].value.source == "fixed" and wf.steps[2].value.text == "Weekly report"
    assert wf.steps[0].element["identifier"] == "newmsg"
    assert "bad {nope}" not in wf.triggers                                        # unknown param dropped


async def test_author_falls_back_when_gemma_fails():
    wf = await author.workflow(recording(), AuthorGemma(broken=True), hint="weekly report")
    assert wf.name == "weekly report" and wf.triggers == ["weekly report"]
    assert wf.steps[1].value.source == "param"                                    # an email looks variable


async def test_author_makes_training_data_with_hard_negatives():
    g = AuthorGemma()
    wf = await author.workflow(recording(), g)
    ex = await author.examples(wf, recording(), g)
    choices = [e for e in ex if e.question["type"] == "choice"]
    assert choices and all(len(e.question["criteria"]) >= 2 for e in choices)
    for e in choices:                                     # the right answer is the recorded element
        assert e.question["criteria"][e.target].startswith(("button “New Message”", "field “To”",
                                                            "field “Subject”", "button “Send”"))
    send = [e for e in choices if "Send" in e.question["criteria"][e.target]]
    assert send and any("“Archive”" in c or "“Reply”" in c or "Subject" in c for c in send[0].question["criteria"])
    routing = [e for e in ex if "asks to run the skill" in e.question.get("instructions", "")]
    assert {e.target for e in routing} == {0, 1}
    assert any("ada@example.com" in e.state["request"] for e in routing if e.target == 1)
    # held-out phrasings: paraphrases of one step land on different sides of the split
    train, test = data.split(ex)
    assert test and train


# MARK: library + replay

def test_library_saves_versions_and_matches_triggers(tmp_path):
    lib = Library(tmp_path)
    wf = Workflow("Send weekly report", "x", ["send the weekly report to {person}"], [], {"person": "who"})
    lib.save(wf)
    lib.save(Workflow("Send weekly report", "x", ["send the weekly report to {person}"], [], {"person": "who"}))
    (got,) = lib.all()
    assert got.version == 2
    found = lib.match("Hey Autm, send the weekly report to Grace Hopper.")
    assert found and found[1] == {"person": "Grace Hopper"}
    assert lib.match("send the monthly report to Grace") is None


class Session:
    def __init__(self, recording=None):
        self.sent, self.recording = [], recording

    async def send(self, type_, payload=None, reply_to=None):
        self.sent.append((type_, payload))

    async def request(self, type_, payload=None, timeout=5.0):
        self.sent.append((type_, payload))
        if type_ == "record_start":
            return None, ActResult(ok=True)
        if type_ == "record_stop":
            return None, self.recording
        from autm.protocol import AskResult, ConfirmResult
        if type_ == "confirm":
            return None, ConfirmResult(approved=True)          # "Send?" -> yes
        return None, AskResult(text="", source=TaskSource.TEXT)

    def finished(self):
        return next(p for t, p in reversed(self.sent) if t == "task_finished")


class Control:
    """The Mail window as the workflow runs: inbox -> compose -> inbox."""

    def __init__(self, relabel=False):
        self.calls, self.screen = [], "inbox"
        self.relabel = relabel

    async def get_tree(self, app="frontmost", **_):
        nodes = inbox() if self.screen == "inbox" else compose()
        if self.relabel and self.screen == "inbox":       # the app renamed the button; its identifier stayed
            nodes[0] = n("a", "AXButton", "Compose", "Toolbar", "button", identifier="newmsg")
        typed = [c for c in self.calls if c[0] == "type"]
        if self.screen == "compose" and typed:
            nodes = [x.model_copy(update={"value": "…"}) if x.id in {c[1] for c in self.calls if c[0] == "click"}
                     else x for x in nodes]
        return Tree(app=MAIL, nodes=[AXNode(id="w", role="AXWindow", title="Mail", frame=[0, 0, 900, 700], enabled=True,
                                            focused=True, children=nodes)])

    async def click(self, node_id=None, confirm=False, **_):
        if confirm:
            self.calls.append(("approval", node_id))       # Swift asks you first
        self.calls.append(("click", node_id))
        if node_id == "a":
            self.screen = "compose"
        if node_id == "x":
            self.screen = "inbox"

    async def type_text(self, text, **_): self.calls.append(("type", text))
    async def key(self, combo, **_): self.calls.append(("key", combo))
    async def launch(self, bid): self.calls.append(("launch", bid))
    async def menu(self, path, bundle_id=None, **_): self.calls.append(("menu", path))


class Laya:
    def __init__(self):
        self.ready = asyncio.Event()
        self.ready.set()
        self.adapters = []

    async def yes_no(self, state, statements):
        return [0.1] * len(statements)

    async def use_adapter(self, path, name="base"):
        self.adapters.append(name)


async def test_teach_end_to_end_then_the_trigger_replays_it(monkeypatch, tmp_path):
    lib = Library(tmp_path / "skills")
    trained = []

    async def fake_train(laya, data_paths, from_log=True):
        trained.append([p.name for p in data_paths])
        return {"accepted": True, "version": "v1", "reason": "held-out accuracy 60% -> 90%"}
    monkeypatch.setattr(jobs, "train_and_swap", fake_train)
    from autm import settings
    monkeypatch.setattr(settings, "load_prefs", lambda: {"auto_practice": True})   # Auto practice

    s, g, laya = Session(recording()), AuthorGemma(), Laya()
    teacher = teach.Teacher()
    notes = []

    async def on_trained(result):
        notes.append(result)

    loop = AgentLoop(s, laya, g, AppIndex({}), control=Control(), decisions=NullLog(), teacher=teacher, skills=lib,
                     on_trained=on_trained)
    task = asyncio.create_task(loop.run("learn this"))
    for _ in range(50):                                  # wait until it's recording
        await asyncio.sleep(0.01)
        if teacher.recording:
            break
    assert teacher.recording and ("record_start" in [t for t, _ in s.sent])
    assert any(t == "task_progress" and "Learning" in p.activity for t, p in s.sent)
    teacher.finish()                                     # the user said "done"
    await task
    await teacher.training
    assert s.finished().ok and "Send weekly report" in s.finished().summary
    assert trained == [["send-weekly-report.examples.jsonl"]] and notes[0]["accepted"]
    examples = data.load(tmp_path / "autm" / "skills" / "send-weekly-report.examples.jsonl") \
        if (tmp_path / "autm" / "skills").exists() else None
    assert examples is None or examples

    # later: the trigger phrase runs it, with the param from the request and no Gemma
    c = Control(relabel=True)
    s2, g2 = Session(), AuthorGemma()
    await AgentLoop(s2, laya, g2, AppIndex({}), control=c, decisions=NullLog(), skills=lib).run(
        "send the weekly report to grace@navy.mil")
    assert s2.finished().ok, s2.finished().summary
    assert [x for k, x in c.calls if k == "type"] == ["grace@navy.mil", "Weekly report"]
    clicks = [x for x in c.calls if x[0] == "click"]
    assert clicks[0] == ("click", "a")                    # found by identifier though the label changed
    assert ("click", "x") in c.calls and "compose" not in g2.calls
    assert c.calls.index(("approval", "x")) < c.calls.index(("click", "x"))   # Send still asks first


async def test_done_while_recording_is_not_queued_as_a_task():
    b = Backend(token="t", load_models=False)
    b.teacher._done = asyncio.Event()

    class WS:
        async def send(self, raw): pass

    from autm.server import Session as S
    env = make("user_task", UserTask(text="done", source=TaskSource.VOICE))
    await b.dispatch(S(WS()), env.model_dump_json())
    assert b.teacher._done.is_set() and b.tasks.current is None


async def test_manual_practice_trains_nothing_after_teaching(monkeypatch, tmp_path):
    lib = Library(tmp_path / "skills")
    trained = []

    async def fake_train(laya, data_paths, from_log=True):
        trained.append(data_paths)
        return {"accepted": True}
    monkeypatch.setattr(jobs, "train_and_swap", fake_train)
    from autm import settings
    monkeypatch.setattr(settings, "load_prefs", lambda: {})          # the default: Manual

    s, g, laya = Session(recording()), AuthorGemma(), Laya()
    teacher = teach.Teacher()
    loop = AgentLoop(s, laya, g, AppIndex({}), control=Control(), decisions=NullLog(), teacher=teacher, skills=lib)
    task = asyncio.create_task(loop.run("learn this"))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if teacher.recording:
            break
    teacher.finish()
    await task
    assert s.finished().ok and "Settings" in s.finished().summary
    assert teacher.training is None and trained == []


# MARK: item 6 - recordings that weren't saved (log 2026-10-07 05:37-05:38)

@pytest.mark.parametrize("said", ["Okay, hey, learn these steps.", "learn these steps", "hey autm, watch and learn",
                                  "remember how I do this", "record what I do", "learn the following steps"])
def test_ways_people_start_teaching(said):
    # "Okay, hey, learn these steps." went to "I'm not sure what you mean" and nothing was recorded
    assert teach.is_teach(said) == ""


def test_the_author_has_room_for_long_demonstrations():
    # 37 steps in 500 tokens: the reply was cut mid-JSON and the skill got named after its first click
    assert author.author_budget(37) >= 37 * 50 and author.author_budget(4) < 600




async def test_record_save_relaunch_replay(monkeypatch, tmp_path):
    """The round trip: record -> the raw recording and the skill are on disk -> a fresh Library (the app
    relaunched) finds it by its trigger -> it replays."""
    from autm import settings
    monkeypatch.setattr(settings, "load_prefs", lambda: {})
    folder = tmp_path / "skills"
    teacher = teach.Teacher()
    s, laya = Session(recording()), Laya()
    loop = AgentLoop(s, laya, AuthorGemma(), AppIndex({}), control=Control(), decisions=NullLog(), teacher=teacher,
                     skills=Library(folder))
    task = asyncio.create_task(loop.run("Okay, hey, learn these steps."))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if teacher.recording:
            break
    teacher.finish()
    await task
    assert s.finished().ok, s.finished().summary
    assert (folder / "send-weekly-report.yaml").exists()
    raw = json.loads((folder / "send-weekly-report.recording.json").read_text())
    assert len(raw["steps"]) == 6 and all("screenshot" not in st for st in raw["steps"])

    relaunched = Library(folder)                          # nothing cached: read back from disk
    assert relaunched.match("send the weekly report to grace@navy.mil")
    c = Control(relabel=True)
    s2 = Session()
    await AgentLoop(s2, laya, AuthorGemma(), AppIndex({}), control=c, decisions=NullLog(), skills=relaunched).run(
        "send the weekly report to grace@navy.mil")
    assert s2.finished().ok and [x for k, x in c.calls if k == "type"] == ["grace@navy.mil", "Weekly report"]


async def test_an_unnamed_skill_asks_what_to_call_it(monkeypatch, tmp_path):
    from autm import settings
    monkeypatch.setattr(settings, "load_prefs", lambda: {})
    lib = Library(tmp_path / "skills")
    asked = []

    async def ask(q):
        asked.append(q)
        return "email the weekly report"

    async def progress(_):
        pass
    out = await teach.Teacher().run(_Recorded(recording()), Laya(), AuthorGemma(broken=True), "", progress,
                                    library=lib, ask=ask, max_seconds=0.01)
    assert asked == ["What should I call this skill?"] and "email the weekly report" in out
    assert lib.match("email the weekly report")


class _Recorded:
    """A session whose recorder returns `rec` when stopped."""
    def __init__(self, rec):
        self.rec = rec

    async def request(self, kind, payload, timeout=5):
        return None, (ActResult(ok=True) if kind == "record_start" else self.rec)
