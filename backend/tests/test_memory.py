"""Item 8: persistent memory - recall before routing, reflections after failures, no replays, capped
growth, inspect and wipe; and a failure on run 1 changing what run 2 does."""

import time

import pytest

from autm.agent.loop import AgentLoop
from autm.agent.rules import AppIndex
from autm.actor.log import NullLog
from autm.memory import FLOOR, Memory
from autm.tools import registry
from autm.tools.domains.common import WidgetFailure
from autm.protocol import Tree
from tests.test_loop import FakeControl, FakeDecider as StubDecider, FakeSession as Session


def Control():
    return FakeControl([Tree(app="com.apple.finder", nodes=[])])


@pytest.fixture
def mem(tmp_path):
    return Memory(tmp_path / "memory.db", dim=256)


async def test_same_outcome_counts_up_instead_of_piling_up(mem):
    for _ in range(2):
        await mem.remember("show my calendar", True, route="tool", tool="notch.show_calendar")
    assert mem.stats() == {"outcome": 1} and mem.items()[0].count == 2


async def test_a_failure_leaves_a_reflection_that_the_next_similar_request_reads(mem):
    await mem.remember("add a one piece manga in my cart", False, route="tool", tool="notch.add_todo",
                       summary="Added it to your to-dos")
    a = await mem.advice("add a one piece manga in my cart")
    assert "notch.add_todo" in a.avoid_tools and "Added it to your to-dos" in a.notes[0]
    assert (await mem.advice("what's the weather")).avoid_tools == set()     # unrelated: nothing recalled


async def test_saying_no_is_not_the_agents_failure(mem):
    await mem.remember("send the report", False, route="tool", tool="mail.send", denied=True)
    assert "reflection" not in mem.stats()


async def test_repeat_success_never_replays_and_success_clears_old_reflections(mem):
    await mem.remember("start my focus timer", False, route="tool", tool="timer.pause")
    for _ in range(3):
        await mem.remember("start my focus timer", True, route="tool", tool="notch.start_timer", args={"seconds": 1500})
    assert "shortcut" not in mem.stats()                  # every request is routed afresh
    await mem.remember("start my focus timer", True, route="tool", tool="timer.pause")
    assert "timer.pause" not in (await mem.advice("start my focus timer")).avoid_tools


async def test_old_entries_fade_and_can_be_inspected_and_wiped(mem):
    await mem.remember("open spotify", True, route="open_app")
    await mem.remember("open notes", True, route="open_app")
    long_ago = time.time() - 400 * 86400                   # 400 days: far below the floor
    mem.db.execute("update episodes set used=?, created=? where task='open notes'", (long_ago, long_ago))
    mem._prune()
    assert [e.task for e in mem.items()] == ["open spotify"] and mem.items()[0].weight() > FLOOR
    mem.forget(mem.items()[0].id)
    assert mem.items() == []
    await mem.remember("open spotify", True, route="open_app")
    mem.wipe()
    assert mem.stats() == {} and await mem.recall("open spotify") == []


async def test_vectors_of_another_size_are_rebuilt_and_re_embedded(tmp_path):
    """A memory.db from the old 1024-d encoder: the vectors table is rebuilt at the new size and every
    stored task is re-embedded before the first recall, so nothing remembered is lost."""
    old = Memory(tmp_path / "memory.db", dim=1024)
    await old.remember("show my calendar", True, route="tool", tool="notch.show_calendar")
    await old.remember("add milk to my to-dos", False, route="tool", tool="notch.add_reminder", summary="wrong list")
    old.db.close()
    new = Memory(tmp_path / "memory.db")                   # hashed vectors, 256
    assert "float[256]" in new.db.execute("select sql from sqlite_master where name='vectors'").fetchone()[0]
    assert new.db.execute("select count(*) from vectors").fetchone()[0] == 0          # until first use
    a = await new.advice("add milk to my to-dos")
    assert "notch.add_reminder" in a.avoid_tools
    assert new.db.execute("select count(*) from vectors").fetchone()[0] == 3          # 2 outcomes + 1 reflection
    assert [e.task for e in await new.recall("show my calendar")][:1] == ["show my calendar"]


async def test_nothing_secret_is_kept(mem):
    await mem.remember("log in with password hunter2 and key sk-ant-api03-abcdefghijklmnopqrstuvwxyz012345", False,
                       route="ui_action", summary="token sk-ant-api03-abcdefghijklmnopqrstuvwxyz012345 rejected")
    rows = mem.db.execute("select task, summary, cause from episodes").fetchall()
    assert all("sk-ant-api03" not in " ".join(r) for r in rows)


async def test_a_failure_on_run_1_changes_what_run_2_does(monkeypatch, tmp_path):
    """Run 1: the tool the exact phrase picks fails. Run 2, same request: memory steers away from it."""
    tool = registry.BY_NAME["terminal.attach"]
    calls = []

    async def broken(ctx):
        calls.append(ctx.task)
        raise WidgetFailure("Ghostty didn't open")
    monkeypatch.setattr(tool, "run", broken)
    memory = Memory(tmp_path / "memory.db", dim=256)

    def loop():
        return AgentLoop(Session(), StubDecider(), None, AppIndex({}), control=Control(), decisions=NullLog(), memory=memory)

    first = loop()
    await first.run("attach to the build session")
    assert calls == ["attach to the build session"] and not first.trace["ok"]
    assert "terminal.attach" in (await memory.advice("attach to the build session")).avoid_tools

    second = loop()
    await second.run("attach to the build session")
    assert calls == ["attach to the build session"]          # not tried again
    assert second.trace["avoided"] == ["terminal.attach"] and second.trace["memory"]["notes"]
