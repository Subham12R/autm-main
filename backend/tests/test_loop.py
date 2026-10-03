"""AgentLoop with fake models and a fake desktop: routing, fallbacks, safety, cancellation."""

import asyncio

import pytest

from autm.agent.loop import AgentLoop
from autm.agent.rules import AppIndex
from autm.models.laya import Decision, StepDecision
from autm.protocol import AXNode, ConfirmResult, Tree

APPS = AppIndex({"textedit": "com.apple.TextEdit", "mail": "com.apple.mail"})


def tree(*buttons, focused_text=None):
    kids = [AXNode(id=f"b{i}", role="AXButton", title=t, frame=[10, 10 + 30 * i, 80, 24], enabled=True,
                   focused=False, children=[]) for i, t in enumerate(buttons)]
    if focused_text is not None:
        kids.append(AXNode(id="ta", role="AXTextArea", value=focused_text, frame=[0, 200, 400, 300],
                           enabled=True, focused=True, children=[]))
    return Tree(app="com.apple.mail", nodes=[AXNode(id="w", role="AXWindow", title="Mail", frame=[0, 0, 800, 600],
                                                     enabled=True, focused=False, children=kids)])


class FakeSession:
    def __init__(self, approve=True):
        self.sent, self.approve = [], approve

    async def send(self, type_, payload=None, reply_to=None):
        self.sent.append((type_, payload))

    async def request(self, type_, payload=None, timeout=5.0):
        self.sent.append((type_, payload))
        return None, ConfirmResult(approved=self.approve)

    def finished(self):
        return next(p for t, p in reversed(self.sent) if t == "task_finished")


class FakeControl:
    def __init__(self, trees):
        self.trees, self.calls = list(trees), []

    async def get_tree(self, app="frontmost", **_):
        return self.trees.pop(0) if len(self.trees) > 1 else self.trees[0]

    async def launch(self, bid): self.calls.append(("launch", bid))
    async def key(self, combo): self.calls.append(("key", combo))
    async def type_text(self, text): self.calls.append(("type", text))
    async def click(self, node_id=None, **_): self.calls.append(("click", node_id))
    async def scroll(self, **kw): self.calls.append(("scroll", kw))


class FakeLaya:
    def __init__(self, route="ui_action", conf=0.9, steps=()):
        self.ready = asyncio.Event()
        self.ready.set()
        self._route, self._conf, self.steps = route, conf, list(steps)

    async def route(self, task, app=None):
        return Decision(self._route, self._conf)

    async def step(self, state, labels):
        return self.steps.pop(0)


class FakeGemma:
    loaded = True

    def __init__(self, cmd=("du -sh ~/Downloads", "folder size"), text="Thanks so much!", rerank=None):
        self.cmd, self.text, self._rerank = cmd, text, rerank

    def prewarm(self): pass
    async def command(self, task): return self.cmd
    async def compose(self, task, context=None): return self.text
    async def answer(self, q, out): return "Your Downloads folder is 2.1 GB"
    async def rerank(self, task, done, options): return self._rerank


def loop(session, laya, gemma, control):
    return AgentLoop(session, laya, gemma, APPS, control=control)


async def test_rule_fast_path_never_touches_models():
    s, c = FakeSession(), FakeControl([tree()])
    laya = FakeLaya()
    laya.route = None                                     # would crash if called
    await loop(s, laya, FakeGemma(), c).run("open TextEdit")
    assert c.calls == [("launch", "com.apple.TextEdit")]
    assert s.finished().ok


async def test_compose_types_what_gemma_wrote():
    s, c = FakeSession(), FakeControl([tree(focused_text="")])
    await loop(s, FakeLaya(route="compose_text"), FakeGemma(), c).run("write a thank you note")
    assert ("type", "Thanks so much!") in c.calls and s.finished().ok


async def test_terminal_read_only_runs_without_asking(monkeypatch):
    from autm.agent import terminal
    ran = []

    async def fake_run(cmd, timeout=20):
        ran.append(cmd)
        return terminal.RunResult(0, "2.1G\t/Users/me/Downloads\n", False)

    monkeypatch.setattr(terminal, "run", fake_run)
    s = FakeSession()
    await loop(s, FakeLaya(route="terminal"), FakeGemma(), FakeControl([tree()])).run("how big is my downloads folder")
    assert ran == ["du -sh ~/Downloads"]
    assert not any(t == "confirm" for t, _ in s.sent)
    assert s.finished().summary == "Your Downloads folder is 2.1 GB"


async def test_terminal_write_denied_never_runs(monkeypatch):
    from autm.agent import terminal
    monkeypatch.setattr(terminal, "run", pytest.fail)
    s = FakeSession(approve=False)
    gemma = FakeGemma(cmd=("rm ~/Desktop/test.txt", "delete it"))
    await loop(s, FakeLaya(route="terminal"), gemma, FakeControl([tree()])).run("delete test.txt on my desktop")
    assert any(t == "confirm" for t, _ in s.sent)
    assert not s.finished().ok


async def test_terminal_blocklist(monkeypatch):
    from autm.agent import terminal
    monkeypatch.setattr(terminal, "run", pytest.fail)
    s = FakeSession()
    await loop(s, FakeLaya(route="terminal"), FakeGemma(cmd=("sudo rm -rf /", "x")), FakeControl([tree()])).run("wipe it")
    assert "won't run" in s.finished().summary


async def test_ui_step_clicks_then_finishes():
    s = FakeSession()
    c = FakeControl([tree("Reply", "Archive"), tree("Reply", "Archive"), tree("Undo")])
    steps = [StepDecision(1, 0.9, "click", 0.9, 0.05, 0.05), StepDecision(None, 0.5, "done", 0.9, 0.9, 0.0)]
    await loop(s, FakeLaya(steps=steps), FakeGemma(), c).run("archive this email")
    assert ("click", "b1") in c.calls and s.finished().ok


async def test_risky_click_asks_and_respects_deny():
    s = FakeSession(approve=False)
    c = FakeControl([tree("Send", "Cancel")])
    steps = [StepDecision(0, 0.95, "click", 0.9, 0.1, 0.2)]
    await loop(s, FakeLaya(steps=steps), FakeGemma(), c).run("send it")
    assert any(t == "confirm" for t, _ in s.sent)
    assert ("click", "b0") not in c.calls and not s.finished().ok


async def test_low_confidence_escalates_to_gemma_then_gives_up():
    s = FakeSession()
    c = FakeControl([tree("A", "B")])
    steps = [StepDecision(0, 0.2, "click", 0.3, 0.1, 0.0)]
    await loop(s, FakeLaya(steps=steps), FakeGemma(rerank=None), c).run("do the thing")
    assert not c.calls and "not sure" in s.finished().summary


async def test_cancel_stops_and_reports():
    s = FakeSession()

    class SlowGemma(FakeGemma):
        async def compose(self, task, context=None):
            await asyncio.sleep(10)

    t = asyncio.create_task(loop(s, FakeLaya(route="compose_text"), SlowGemma(), FakeControl([tree()])).run("write"))
    await asyncio.sleep(0.05)
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    assert s.finished().summary == "Stopped" and not s.finished().ok
