"""AgentLoop with fake models and a fake desktop: routing, fallbacks, safety, cancellation."""

import asyncio

import pytest

from autm.agent.loop import AgentLoop
from autm.agent.rules import AppIndex
from autm.actor.log import NullLog
from autm.models.laya import Decision
from autm.protocol import AskResult, AXNode, ConfirmResult, TaskSource, Tree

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
    def __init__(self, approve=True, answer=""):
        self.sent, self.approve, self.answer = [], approve, answer

    async def send(self, type_, payload=None, reply_to=None):
        self.sent.append((type_, payload))

    async def request(self, type_, payload=None, timeout=5.0):
        self.sent.append((type_, payload))
        if type_ == "ask":
            return None, AskResult(text=self.answer, source=TaskSource.TEXT)
        return None, ConfirmResult(approved=self.approve)

    def finished(self):
        return next(p for t, p in reversed(self.sent) if t == "task_finished")


class FakeControl:
    """A fake desktop. Like Swift, a step marked `confirm` asks you first; `deny=True` says no."""
    def __init__(self, trees, deny=False):
        self.trees, self.calls, self.deny = list(trees), [], deny

    async def get_tree(self, app="frontmost", **_):
        self.calls.append(("get_tree", app))
        return self.trees.pop(0) if len(self.trees) > 1 else self.trees[0]

    async def launch(self, bid): self.calls.append(("launch", bid))
    async def _approve(self, what, confirm):
        if confirm:
            self.calls.append(("approval", what))
            if self.deny:
                from autm.control import ControlError
                raise ControlError("denied", "you said no")

    async def key(self, combo, app=None, confirm=False):
        await self._approve(combo, confirm)
        self.calls.append(("key", combo))

    async def type_text(self, text, app=None, confirm=False):
        await self._approve(text, confirm)
        self.calls.append(("type", text))

    async def click(self, node_id=None, confirm=False, **_):
        await self._approve(node_id, confirm)
        self.calls.append(("click", node_id))
    async def scroll(self, **kw): self.calls.append(("scroll", kw))

    screen = None                    # a ScreenContextInfo for "reply to this"

    async def screen_context(self, max_chars=6000, focus_body=False):
        self.calls.append(("screen_context", focus_body))
        return self.screen

    async def paste(self, text, app=None):
        self.calls.append(("paste", text))


class FakeLaya:
    def __init__(self, route="ui_action", conf=0.9, yes=None):
        self.ready = asyncio.Event()
        self.ready.set()
        self._route, self._conf, self.yes, self.questions = route, conf, yes, []

    async def route(self, task, app=None):
        return Decision(self._route, self._conf)

    async def yes_no(self, state, statements):
        self.questions.append(statements)
        if self.yes is None:
            return [0.5] * len(statements)
        return self.yes(statements) if callable(self.yes) else list(self.yes)[: len(statements)]


class FakeGemma:
    loaded = True

    def __init__(self, cmd=("du -sh ~/Downloads", "folder size"), text="Thanks so much!"):
        self.cmd, self.text, self.calls = cmd, text, []

    def prewarm(self): pass

    async def command(self, task):
        self.calls.append("command")
        return self.cmd

    async def compose(self, task, context=None):
        self.calls.append("compose")
        return self.text

    async def generate(self, skill, user, max_tokens=0):
        self.calls.append(skill)
        class G: pass
        g = G(); g.text = self.text
        return g

    async def answer(self, q, out):
        self.calls.append("answer")
        return "Your Downloads folder is 2.1 GB"


def loop(session, laya, gemma, control, decisions=None):
    return AgentLoop(session, laya, gemma, APPS, control=control, decisions=decisions or NullLog())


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
    # short output is shown exactly as printed, with the command: nothing for Gemma to make up
    assert s.finished().summary == "$ du -sh ~/Downloads → 2.1G	/Users/me/Downloads"


async def test_terminal_long_output_is_summarized_with_the_command_shown(monkeypatch):
    from autm.agent import terminal

    async def fake_run(cmd, timeout=20):
        return terminal.RunResult(0, "\n".join(f"{i}M\t/Users/me/Downloads/file{i}" for i in range(30)), False)

    monkeypatch.setattr(terminal, "run", fake_run)
    s = FakeSession()
    await loop(s, FakeLaya(route="terminal"), FakeGemma(), FakeControl([tree()])).run("how big is my downloads folder")
    assert s.finished().summary == "Your Downloads folder is 2.1 GB ($ du -sh ~/Downloads)"


async def test_literal_command_skips_gemma_and_runs_in_the_visible_terminal(monkeypatch):
    from autm.agent.rules import AppIndex
    g = FakeGemma()
    c = FakeControl([Tree(app="com.mitchellh.ghostty", nodes=[])])
    s = FakeSession()
    apps = AppIndex({"ghostty": "com.mitchellh.ghostty"})
    await AgentLoop(s, FakeLaya(route="terminal"), g, apps, control=c, decisions=NullLog()).run(
        "run git status in ghostty")
    assert "command" not in g.calls                                  # exactly what you said
    assert ("type", "git status") in c.calls and c.calls[-1] == ("key", "return")
    assert s.finished().summary == "Ran it in Ghostty: $ git status"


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


# MARK: the Laya-first actor

def el(id, role, label, context="", kind=None, **kw):
    return AXNode(id=id, role=role, title=label, label=label, context=context, kind=kind,
                  frame=kw.pop("frame", [10, 10, 80, 24]), enabled=kw.pop("enabled", True),
                  focused=kw.pop("focused", False), children=kw.pop("children", []), **kw)


def mail(*, rows=("Priya — Q3 report", "Sam Lee — Re: slides"), selected=None, extra=()):
    kids = [el("tb1", "AXButton", "Reply", "Toolbar"), el("tb2", "AXButton", "Archive", "Toolbar"),
            el("tb3", "AXButton", "Forward", "Toolbar"), el("tb4", "AXButton", "New Message", "Toolbar"),
            el("sb1", "AXRow", "Inbox", "Sidebar"), el("sb2", "AXRow", "Trash", "Sidebar")]
    kids += [el(f"r{i}", "AXRow", t, "Message list", selected=(selected == i)) for i, t in enumerate(rows)]
    kids += list(extra)
    return Tree(app="com.apple.mail", nodes=[AXNode(id="w", role="AXWindow", title="Inbox", frame=[0, 0, 900, 700],
                                                     enabled=True, focused=False, children=kids)])


class NoGemma(FakeGemma):
    async def compose(self, task, context=None):
        raise AssertionError("non-writing task called Gemma")


async def test_clear_winner_clicks_without_any_model_question():
    s, laya = FakeSession(), FakeLaya()
    c = FakeControl([mail(), mail(), mail(rows=("Priya — Q3 report",))])
    await loop(s, laya, NoGemma(), c).run("archive this email")
    assert ("click", "tb2") in c.calls and s.finished().ok
    assert laya.questions == []                                # gap was clear: no yes/no needed


async def test_item_then_action_plan():
    s = FakeSession()
    c = FakeControl([mail(), mail(), mail(selected=1), mail(rows=("Priya — Q3 report",))])
    d = NullLog()
    await loop(s, FakeLaya(), NoGemma(), c, decisions=d).run("archive the email from Sam")
    clicks = [x for k, x in c.calls if k == "click"]
    assert clicks == ["r1", "tb2"] and s.finished().ok
    outcomes = [e["outcome"] for e in d.entries if "outcome" in e]
    assert outcomes == ["ok", "ok"]


async def test_risky_click_asks_and_respects_deny():
    s = FakeSession()
    send = el("send", "AXButton", "Send", "Toolbar")
    c = FakeControl([mail(extra=[send])], deny=True)
    await loop(s, FakeLaya(), NoGemma(), c).run("click send")
    assert ("approval", "send") in c.calls                     # Swift was asked to get your OK
    assert ("click", "send") not in c.calls and not s.finished().ok
    assert s.finished().summary == "Okay, I left it as it was"


async def test_risky_click_runs_once_approved():
    s = FakeSession()
    send = el("send", "AXButton", "Send", "Toolbar")
    c = FakeControl([mail(extra=[send]), mail(extra=[send]), mail()])     # lookahead, observe, after the click
    await loop(s, FakeLaya(), NoGemma(), c).run("click send")
    assert c.calls.index(("approval", "send")) < c.calls.index(("click", "send"))
    assert s.finished().ok


def _two_saves():
    return mail(extra=[el("s1", "AXButton", "Save", "Sheet: Export"), el("s2", "AXButton", "Save", "Toolbar")])


async def test_near_tie_is_settled_by_laya_yes_no():
    s = FakeSession()
    yes = lambda st: [0.9 if "Sheet" in x else 0.2 for x in st]          # noqa: E731
    laya = FakeLaya(yes=yes)
    c = FakeControl([_two_saves(), _two_saves(), mail()])
    await loop(s, laya, NoGemma(), c).run("click save")
    assert ("click", "s1") in c.calls and len(laya.questions) == 1 and s.finished().ok


async def test_still_unclear_asks_which_one_and_logs_the_answer():
    s = FakeSession(answer="button “Save” in Toolbar")
    d = NullLog()
    c = FakeControl([_two_saves(), _two_saves(), mail()])
    await loop(s, FakeLaya(yes=[0.5, 0.5, 0.5]), NoGemma(), c, decisions=d).run("click save")
    ask = next(p for t, p in s.sent if t == "ask")
    assert "Which one" in ask.question and "button “Save” in Toolbar" in ask.suggestions
    assert ("click", "s2") in c.calls and s.finished().ok
    decision = next(e for e in d.entries if "how" in e and e["step"] == "press save")
    assert decision["how"] == "user"


async def test_nothing_matches_and_user_cancels():
    s = FakeSession(answer="")
    c = FakeControl([mail()])
    await loop(s, FakeLaya(), NoGemma(), c).run("click the purple elephant")
    assert not [x for k, x in c.calls if k == "click"]
    assert "couldn't find" in s.finished().summary


async def test_form_fill_uses_no_gemma():
    form = Tree(app="com.example.signup", nodes=[AXNode(id="w", role="AXWindow", title="Sign up", frame=[0, 0, 800, 600],
                                                      enabled=True, focused=False, children=[
        el("f1", "AXTextField", "First name", "Page: Sign up"), el("f2", "AXTextField", "Last name", "Page: Sign up"),
        el("f3", "AXTextField", "Email", "Page: Sign up"), el("f4", "AXTextField", "Password", "Page: Sign up"),
    ])])
    s, c, g = FakeSession(), FakeControl([form]), NoGemma()
    await loop(s, FakeLaya(route="form_fill"), g, c).run("fill this form with my name Ada Lovelace and ada@example.com")
    typed = [x for k, x in c.calls if k == "type"]
    assert typed == ["Ada", "Lovelace", "ada@example.com"] and s.finished().ok
    assert ("click", "f4") not in c.calls                         # never the password


async def test_write_a_reply_reads_the_screen_and_pastes_without_clicking():
    from autm.protocol import ScreenContextInfo
    s, g = FakeSession(), FakeGemma(text="I'll be about 10 minutes late.")
    c = FakeControl([mail()])
    c.screen = ScreenContextInfo(app="Slack", bundle_id="com.tinyspeck.slackmacgap", field="Message #team",
                                 field_is_text=True, field_single_line=False,
                                 text="Priya: are you joining the standup? we're starting in 5\n" * 4)
    await loop(s, FakeLaya(route="compose_text"), g, c).run("write a reply saying I'll be late")
    assert not [x for k, x in c.calls if k in ("click", "key", "type")]      # no button hunt, no Return
    assert ("paste", "I'll be about 10 minutes late.") in c.calls
    assert g.calls == ["reply"] and s.finished().ok


async def test_a_reply_with_no_text_box_asks_you_to_click_one():
    from autm.protocol import ScreenContextInfo
    s, g = FakeSession(), FakeGemma()
    c = FakeControl([mail()])
    c.screen = ScreenContextInfo(app="Discord", bundle_id="com.hnc.Discord", field="Seek slider", field_is_text=False,
                                 text="devesh: are we still on for saturday?\n" * 5)
    await loop(s, FakeLaya(route="compose_text"), g, c).run("Hey, can you reply to this?")
    assert not [x for k, x in c.calls if k in ("click", "paste", "type")]
    assert "reply box" in s.finished().summary

