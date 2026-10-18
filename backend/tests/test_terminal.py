"""Item 4: terminal panes on real tmux (own socket), the built-in fallback, and the agent's tools."""

import shutil
import subprocess
import uuid

import pytest

from autm import terminal
from autm.agent.apps.base import Ctx
from autm.tools.domains import terminal as tools
from autm.tools.domains.common import WidgetFailure

HAVE_TMUX = shutil.which("tmux") is not None


@pytest.fixture
def tmux():
    sock = f"autm-test-{uuid.uuid4().hex[:6]}"
    yield terminal.Tmux(socket=sock)
    subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)


async def _roundtrip(m):
    p = await m.open("work")
    r = await m.run(p.id, "printf 'one\\ntwo\\n'")
    assert r.output.splitlines()[-2:] == ["one", "two"] and r.exit_code == 0
    assert (await m.run(p.id, "false")).exit_code == 1
    right = await m.open("work", split="right")
    assert {x.id for x in await m.panes("work")} >= {p.id, right.id}
    await m.send_keys(right.id, "sleep 30", literal=True)
    await m.send_keys(right.id, "Enter")
    await m.send_keys(right.id, "C-c")                       # interrupts it: the pane takes commands again
    assert (await m.run(right.id, "echo back")).output.endswith("back")
    await m.open("other")
    assert set(await m.sessions()) >= {"work", "other"}
    await m.close(pane=right.id)
    assert right.id not in {x.id for x in await m.panes("work")}
    await m.close(session="other")
    assert "other" not in await m.sessions()


@pytest.mark.skipif(not HAVE_TMUX, reason="tmux not installed")
async def test_tmux_panes_sessions_and_keys(tmux):
    await _roundtrip(tmux)


@pytest.mark.skipif(not HAVE_TMUX, reason="tmux not installed")
async def test_tmux_sessions_outlive_autm(tmux):
    p = await tmux.open("keep")
    await tmux.run(p.id, "export AUTM_MARK=still-here")
    again = terminal.Tmux(socket=tmux.socket)                 # a new backend, as after Autm restarts
    assert "keep" in await again.sessions()
    r = await again.run((await again.panes("keep"))[0].id, "echo $AUTM_MARK")
    assert r.output.endswith("still-here")
    assert again.attach_command("keep")[-3:] == ["attach", "-t", "keep"]


async def test_builtin_fallback_does_the_same_without_tmux():
    m = terminal.Builtin()
    try:
        await _roundtrip(m)
    finally:
        await m.close(session="work")


def ctx(task, confirm=True, **args):
    asked = []

    async def ok(prompt, detail=None):
        asked.append(prompt)
        return confirm

    async def nothing(*a, **k):
        return None

    c = Ctx(task=task, match=None, gemma=None, ask=nothing, confirm=ok, progress=nothing, args=args)
    return c, asked


@pytest.fixture
async def builtin(monkeypatch):
    m = terminal.Builtin()
    monkeypatch.setattr(tools, "mux", lambda: m)
    tools._current.clear()
    yield m
    for pane in list(m.procs):
        await m.close(pane=pane)


async def test_agent_runs_read_only_commands_and_reads_output(builtin):
    c, asked = ctx("run echo hi in the terminal", command="echo hi")
    out = await tools.run_command(c)
    assert out.startswith("Ran echo hi") and out.endswith("hi") and asked == []
    c, _ = ctx("what did the terminal print")
    assert "hi" in await tools.read_output(c)


async def test_commands_that_change_things_ask_first_and_dangerous_ones_never_run(builtin):
    c, asked = ctx("run touch x in the terminal", confirm=False, command="touch /tmp/autm-x")
    assert await tools.run_command(c) == "Okay, I didn't run it" and asked
    c, _ = ctx("run sudo rm -rf / in the terminal", command="sudo rm -rf /")
    with pytest.raises(WidgetFailure, match="won't run"):
        await tools.run_command(c)


async def test_keys_split_and_close_through_the_tools(builtin):
    c, _ = ctx("open a terminal pane")
    assert "Opened" in await tools.open_pane(c)
    c, _ = ctx("split the terminal to the right")
    assert "pane right" in await tools.open_pane(c)
    c, _ = ctx("send ctrl c to the terminal", keys="ctrl c")
    assert await tools.send_keys(c) == "Pressed C-c in autm"
    c, _ = ctx("close the terminal session")
    assert "Closed the terminal session" in await tools.close_pane(c)


def test_output_is_redacted_before_it_reaches_the_notch():
    assert "sk-ant-" not in tools._tail("key: sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789")


async def test_a_new_tmux_session_opens_in_a_window_you_can_see(monkeypatch):
    """terminal.open used to start `tmux -L autm` with nothing attached, so nothing appeared."""
    class Mux:
        persistent, watching, sessions_ = True, False, []

        async def sessions(self):
            return self.sessions_

        async def open(self, session, split=None):
            self.sessions_.append(session)
            return terminal.Pane(id="%1", session=session)

        async def watched(self, session):
            return self.watching

    m, attached = Mux(), []

    async def fake_attach(session, app=None):
        attached.append(session)
        m.watching = True
        return "Attached"
    monkeypatch.setattr(tools, "mux", lambda: m)
    monkeypatch.setattr(tools, "attach", fake_attach)
    c, _ = ctx("open a terminal pane")
    assert (await tools.open_pane(c)).endswith("in a terminal window") and attached == ["autm"]
    c, _ = ctx("split the terminal to the right")
    await tools.open_pane(c)
    assert attached == ["autm"]                                   # already on screen: not a second window
