"""Item 3/5 regressions, one per loop found in the app's logs (autm.log, 2026-10-07), and the Dock."""

import pytest

from autm.agent import autopilot
from autm.agent.loopguard import LoopGuard, action_key, screen_key
from autm.protocol import AXNode, Tree
from tests.test_autopilot import FakeControl, ScriptedSeer, fast, hooks, node, shop_tree  # noqa: F401 (fixture)


def dock_tree() -> Tree:
    items = [node(f"d{i}", "AXDockItem", name, (100 + 40 * i, 2000, 36, 36), kind="button")
             for i, name in enumerate(["Finder", "Safari", "Spotify", "WhatsApp"])]
    return Tree(app="com.apple.dock", nodes=[node("l", "AXList", "", (90, 2000, 400, 40), children=items)])


async def test_same_url_opened_again_and_again_is_stopped(monkeypatch):
    # log 05:27:45-05:28:18: open_url amazon.in/s?k=No eight times; the page re-rendered each time
    ctl = FakeControl(change=True)
    h, _ = hooks()
    seer = ScriptedSeer([{"action": "open_url", "url": "https://www.amazon.in/s?k=No"}] * 10)
    monkeypatch.setattr(autopilot.Autopilot, "_open_url", _no_open)
    with pytest.raises(autopilot.Finished) as e:
        await autopilot.Autopilot(ctl, seer, None, h).run("add a screen cleaner to my amazon cart")
    assert "stuck" in e.value.summary and len(seer.prompts) == 5
    assert "Do something different" in seer.prompts[3]          # replanned before giving up


async def _no_open(self, url):
    return None


async def test_same_button_under_new_box_numbers_is_one_loop():
    # log 05:29:04-05:29:43: "Add to cart" clicked 13 times as box 57, 60, 64, "click 64", "60"
    ctl = FakeControl(change=True)
    h, _ = hooks()
    seer = ScriptedSeer([{"action": "click 2"}, {"action": "2"}, {"action": "click", "mark": "2"},
                         {"action": "click, mark:2"}, {"step": "click box 2", "action": "click"}, {"action": "click 2"}])
    with pytest.raises(autopilot.Finished) as e:
        await autopilot.Autopilot(ctl, seer, None, h).run("add the usb hub to my cart")
    clicks = [c for c in ctl.calls if c[0] == "click"]
    assert len(clicks) == 5 and len({c[1] for c in clicks}) == 1      # every malformed form read as the same box
    assert "stuck" in e.value.summary


def test_malformed_actions_are_read_for_what_they_mean():
    n = autopilot.normalize
    assert n({"action": "click 64"}) == {"action": "click", "mark": 64}
    assert n({"action": "60"}) == {"action": "click", "mark": 60}
    assert n({"action": "click, mark:16"}) == {"action": "click", "mark": 16}
    assert n({"step": "click box 22", "action": "click"})["mark"] == 22
    assert n({"action": "Click", "mark": "3"}) == {"action": "click", "mark": 3}
    assert n({"action": "dance"})["action"] == "dance"            # still unknown: perform() reports it


def test_back_and_forth_between_two_screens_is_stopped():
    g = LoopGuard()
    verdicts = [g.record(action_key("click", f"link {i}"), screen_key(bytes([(i % 2) * 200] * 40)))
                for i in range(8)]
    assert verdicts[-1].kind == "abort" and "back and forth" in verdicts[-1].reason


def test_scrolling_a_long_page_is_not_a_loop():
    g = LoopGuard()
    for i in range(8):
        v = g.record(action_key("scroll", "", "down"), screen_key(bytes([i * 20] * 40)), progressive=True)
        assert v.ok


async def test_the_dock_is_part_of_every_look_and_is_pressed_through_accessibility():
    ctl = FakeControl()
    ctl.dock = dock_tree()
    h, _ = hooks()
    pilot = autopilot.Autopilot(ctl, ScriptedSeer([]), None, h)
    view = await pilot.observe()
    dock = [m for m in view.marks if m.kind == "dock"]
    assert [m.label for m in dock] == ["Finder (Dock)", "Safari (Dock)", "Spotify (Dock)", "WhatsApp (Dock)"]
    # off-screen (a hidden Dock) still counts: it's pressed by node, not by point
    spotify = next(m for m in dock if m.label.startswith("Spotify"))
    seer = ScriptedSeer([{"action": "click", "mark": spotify.n}, {"action": "done", "summary": "Opened Spotify"}])
    await autopilot.Autopilot(ctl, seer, None, h).run("switch to spotify from the dock")
    assert ("click", "d2", None, None, 1, False) in ctl.calls


async def test_switching_apps_through_the_dock_repeatedly_doesnt_stall():
    # open and switch between apps via the Dock, over and over: each switch changes the screen, and
    # alternating targets is progress, not a loop
    ctl = FakeControl(change=True)
    ctl.dock = dock_tree()
    h, _ = hooks()
    pilot = autopilot.Autopilot(ctl, ScriptedSeer([]), None, h)
    view = await pilot.observe()
    n = {m.label.split(" (")[0]: m.n for m in view.marks if m.kind == "dock"}
    plan = [{"action": "click", "mark": n[a]} for a in ["Safari", "Spotify", "WhatsApp", "Finder"] * 3]
    seer = ScriptedSeer(plan + [{"action": "done", "summary": "Switched 12 times"}])
    assert await autopilot.Autopilot(ctl, seer, None, h).run("cycle through my apps in the dock") == "Switched 12 times"
    assert sum(1 for c in ctl.calls if c[0] == "click") == 12
