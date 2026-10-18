import asyncio

import pytest

from autm.agent.queue import TaskQueue, is_quick, stop_kind


@pytest.mark.parametrize("text, kind", [
    ("stop", "current"), ("Hey Autm, cancel.", "current"), ("never mind", "current"),
    ("stop everything", "all"), ("cancel all", "all"),
    ("stop the music", None), ("open Safari", None),
    ("Autumn, stop everything.", "all"), ("Adam stop", "current"), ("stop everything please", "all"),
])
def test_stop_phrases(text, kind):
    assert stop_kind(text) == kind


async def make_queue():
    started, gates, notified = [], {}, []

    async def run(text, source):
        started.append(text)
        gates[text] = asyncio.Event()
        await gates[text].wait()

    async def notify(label, position):
        notified.append((label, position))

    return TaskQueue(run, notify, limit=2), started, gates, notified


async def test_second_request_waits_instead_of_replacing():
    q, started, gates, notified = await make_queue()
    assert q.submit("first") == "started"
    await asyncio.sleep(0)
    assert q.submit("second") == "queued"
    await asyncio.sleep(0)
    assert started == ["first"] and notified == [("second", 1)]
    gates["first"].set()
    await asyncio.sleep(0.01)
    assert started == ["first", "second"]


async def test_stop_cancels_current_and_moves_on():
    q, started, gates, _ = await make_queue()
    q.submit("first")
    await asyncio.sleep(0)
    q.submit("second")
    assert q.submit("stop") == "stopped"
    await asyncio.sleep(0.01)
    assert started == ["first", "second"]


async def test_stop_everything_clears_the_queue():
    q, started, gates, _ = await make_queue()
    q.submit("first")
    await asyncio.sleep(0)
    q.submit("second")
    q.submit("stop everything")
    await asyncio.sleep(0.01)
    assert started == ["first"] and not q.pending and not q.busy


async def test_queue_limit():
    q, *_ = await make_queue()
    q.submit("a")
    await asyncio.sleep(0)
    assert [q.submit(t) for t in ("b", "c", "d")] == ["queued", "queued", "full"]


@pytest.mark.parametrize("text, quick", [
    ("quit Cursor", True), ("quit Cursor and Discord", True), ("Stop the music", True), ("close my browser", True),
    ("Autumn, close Safari.", True), ("stop everything", False), ("open Discord and message K", False),
    ("close this tab then email the report to Priya and Sam", False),
])
def test_quick_commands(text, quick):
    assert is_quick(text) == quick


async def test_quit_mid_task_replaces_the_running_one():
    q, started, gates, _ = await make_queue()
    q.submit("order food on swiggy")
    await asyncio.sleep(0)
    q.submit("check the weather")
    assert q.submit("quit Cursor") == "preempted"
    await asyncio.sleep(0.01)
    assert started == ["order food on swiggy", "quit Cursor"] and [t for t, _ in q.pending] == ["check the weather"]
    q.cancel(all=True)
