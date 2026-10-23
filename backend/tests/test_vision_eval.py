"""learn/vision_eval: frames kept from "learn this", Autopilot's boxes, answer parsing, scoring."""

import json
from pathlib import Path

import pytest
from PIL import Image

from autm.learn import vision_eval as ve
from autm.protocol import AXNode, RecordedKind, RecordedStep, Recording


def node(id, role, frame, label=None, kind=None, title=None, value=None):
    return AXNode(id=id, role=role, frame=frame, enabled=True, focused=False, children=[], label=label,
                  kind=kind, title=title, value=value)


def screenshot(path: Path, size=(400, 300)) -> str:
    Image.new("RGB", size, (240, 240, 240)).save(path)
    return str(path)


def mail_screen(window=(0, 0, 800, 600)):
    return [node("w", "AXWindow", list(window), title="Inbox", kind="window"),
            node("r", "AXButton", [100, 100, 80, 20], label="Reply", kind="button"),
            node("a", "AXButton", [300, 100, 80, 20], label="Archive", kind="button"),
            node("s", "AXTextField", [100, 200, 300, 24], label="Search", kind="search", value="private words")]


def recording(tmp_path, window=(0, 0, 800, 600), size=(400, 300)):
    reply = node("r", "AXButton", [100, 100, 80, 20], label="Reply", kind="button")
    return Recording(steps=[
        RecordedStep(kind=RecordedKind.CLICK, app="com.apple.mail", ts=1, element=mail_screen(window)[2],
                     screenshot=screenshot(tmp_path / "0.png", size)),
        RecordedStep(kind=RecordedKind.CLICK, app="com.apple.mail", ts=2, element=reply,
                     before=mail_screen(window), screenshot=None),
        RecordedStep(kind=RecordedKind.TYPE, app="com.apple.mail", ts=3, value="hi",
                     screenshot=screenshot(tmp_path / "2.png", size)),
    ])


def test_keeping_frames_is_off_unless_asked(monkeypatch):
    monkeypatch.delenv("AUTM_KEEP_FRAMES", raising=False)
    assert not ve.enabled()
    monkeypatch.setenv("AUTM_KEEP_FRAMES", "1")
    assert ve.enabled()


def test_each_click_is_kept_with_the_screen_just_before_it(tmp_path):
    root = tmp_path / "frames"
    assert ve.keep_frames(recording(tmp_path), root) == 1          # step 2 types; step 0 has no screen before it
    (frame,) = ve.load_frames(root, labeled_only=False)
    assert frame.app == "com.apple.mail" and frame.instruction is None
    assert frame.target["label"] == "Reply" and frame.target["frame"] == [100, 100, 80, 20]
    assert frame.window == [0, 0, 800, 600]
    assert frame.screen.is_file()
    assert (frame.folder.stat().st_mode & 0o777) == 0o700
    nodes = json.loads((frame.folder / "nodes.json").read_text())
    assert all("value" not in n for n in nodes)                   # field contents are never kept
    assert ve.load_frames(root) == []                              # unlabeled frames aren't scored


def test_a_window_that_doesnt_match_the_screenshot_is_skipped(tmp_path):
    assert ve.keep_frames(recording(tmp_path, window=(0, 0, 800, 200)), tmp_path / "frames") == 0


@pytest.mark.parametrize("on", [True, False])
async def test_learn_this_keeps_frames_only_when_asked(monkeypatch, tmp_path, on):
    from autm import settings
    from autm.learn import teach
    from autm.learn.workflow import Library
    from tests.test_teach import AuthorGemma, _Recorded

    monkeypatch.setattr(settings, "load_prefs", lambda: {})
    if on:
        monkeypatch.setenv("AUTM_KEEP_FRAMES", "1")
    else:
        monkeypatch.delenv("AUTM_KEEP_FRAMES", raising=False)

    async def progress(_):
        pass

    async def ask(_):
        return "reply in mail"
    await teach.Teacher().run(_Recorded(recording(tmp_path)), AuthorGemma(broken=True), "", progress,
                              library=Library(tmp_path / "skills"), ask=ask, max_seconds=0.01)
    assert len(ve.load_frames(labeled_only=False)) == (1 if on else 0)


def labeled_frame(tmp_path, nodes=None) -> ve.Frame:
    root = tmp_path / "frames"
    ve.keep_frames(recording(tmp_path), root)
    (f,) = ve.load_frames(root, labeled_only=False)
    if nodes is not None:
        (f.folder / "nodes.json").write_text(json.dumps([n.model_dump(mode="json") for n in nodes]))
    f.instruction = "reply to this"
    f.save()
    return f


def test_boxes_follow_autopilots_rules_and_hold_the_target(tmp_path):
    f = labeled_frame(tmp_path)
    marks, target, in_tree = ve.marks_for(f)
    labels = {m.n: m.label for m in marks}
    assert in_tree and labels[target] == "Reply"
    assert set(labels.values()) >= {"Reply", "Archive"}
    assert [m.n for m in marks] == list(range(1, len(marks) + 1))


def test_a_target_missing_from_the_tree_is_added_so_it_can_be_picked(tmp_path):
    f = labeled_frame(tmp_path, nodes=[node("w", "AXWindow", [0, 0, 800, 600], title="Inbox", kind="window"),
                                       node("a", "AXButton", [300, 100, 80, 20], label="Archive", kind="button")])
    marks, target, in_tree = ve.marks_for(f)
    assert not in_tree
    assert next(m for m in marks if m.n == target).label == "Reply"


@pytest.mark.parametrize("text,want", [
    ('{"point": [500, 250]}', (500, 250)),
    ('click at (320, 200)', (320, 200)),
    ('<point>12 34</point>', (12, 34)),
    ('the button is at [10, 20, 30, 40]', (20, 30)),
    ('{"coordinate": [0.25, 0.5]}', (0.25, 0.5)),
    ("I can't see it", None),
])
def test_points_are_read_from_every_answer_shape(text, want):
    assert ve.parse_point(text) == want


def test_points_map_back_to_the_screen_in_each_space():
    size, scale, origin = (400, 300), 0.5, (10.0, 20.0)       # 2 points per pixel, window at (10, 20)
    assert ve.to_points((200, 150), "pixels", size, scale, origin) == (410, 320)
    assert ve.to_points((500, 500), "norm1000", size, scale, origin) == (410, 320)
    assert ve.to_points((0.5, 0.5), "norm1", size, scale, origin) == (410, 320)
    assert ve.to_points((1200, 150), "norm1000", (1280, 800), 1.0, (0, 0)) == (1200, 150)   # answered in pixels


def test_a_click_lands_on_the_smallest_box_holding_it_or_the_nearest_close_one():
    from autm.agent.autopilot import Mark
    pane = Mark(1, "row", "Message", (0, 0, 400, 100), "p")
    button = Mark(2, "button", "Reply", (100, 40, 80, 20), "b")
    assert ve.snap((120, 50), [pane, button]) is button
    assert ve.snap((300, 120), [pane, button]) is pane            # 20 points below the row
    assert ve.snap((900, 900), [pane, button]) is None


def test_box_and_tool_answers():
    assert ve.parse_box('{"box": 3}', {1, 2, 3}) == 3
    assert ve.parse_box('{"box": null}', {1, 2, 3}) is None
    assert ve.parse_box('{"box": 9}', {1, 2, 3}) is None
    assert ve.parse_box("Box 2 is the reply button", {1, 2, 3}) == 2
    names = ["notch.start_timer", "notch.show_weather"]
    assert ve.parse_tool('{"tool": "notch.start_timer"}', names) == "notch.start_timer"
    assert ve.parse_tool('{"tool": "notch_show_weather"}', names) == "notch.show_weather"
    assert ve.parse_tool('{"tool": "none"}', names) is None
    assert ve.parse_tool("I'd use notch.show_weather here", names) == "notch.show_weather"


async def test_autopilots_box_cut_can_throw_the_right_box_away():
    from autm.agent.autopilot import Mark
    decoys = [Mark(i, "button", f"book uber airport option {i}", (0, 20 * i, 50, 10), f"d{i}") for i in range(1, 45)]
    target = Mark(45, "button", "Request", (0, 1000, 50, 10), "t")
    kept = await ve.cut(decoys + [target], "book an uber to the airport")
    assert len(kept) == 40 and target not in kept


class Stub(ve.EvalModel):
    """Answers right every time: what a perfect model scores."""
    name, tasks, coords = "stub", {"ground", "boxes", "tools"}, "pixels"

    def __init__(self, frame: ve.Frame, tools: dict[str, str | None]):
        self.frame, self.tools = frame, tools

    async def ground(self, image, size, instruction):
        x, y, w, h = self.frame.target["frame"]
        im_scale = size[0] / self.frame.window[2]
        return "", ((x + w / 2 - self.frame.window[0]) * im_scale, (y + h / 2 - self.frame.window[1]) * im_scale)

    async def pick_box(self, image, marks, instruction, app):
        return next(m.n for m in marks if m.label == "Reply")

    async def choose_tool(self, request, tools):
        return self.tools[request]


async def test_a_perfect_model_scores_full_marks(tmp_path):
    from autm.learn.tool_data import decider_tools
    f = labeled_frame(tmp_path)
    requests = [("set a timer for 5 minutes", "notch.start_timer"), ("tell me a joke", None)]
    stub = Stub(f, dict(requests))
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    r = await ve.run_eval([stub], [f], requests, list(decider_tools()), {"ground", "boxes", "tools"}, tmp)
    e = r["models"]["stub"]
    assert e["ground"]["hit"] == 100.0 and e["ground"]["snapped_hit"] == 100.0
    assert e["boxes"]["right"] == 100.0
    assert e["tools"]["all_tools"]["right"] == 100.0 and e["tools"]["all_tools"]["left_alone"] == 100.0
    assert "| stub |" in ve.markdown(r)


async def test_a_model_that_fails_to_load_is_reported_and_the_rest_still_run(tmp_path):
    class Broken(ve.EvalModel):
        name, tasks = "broken", {"tools"}

        async def load(self):
            raise RuntimeError("no weights")

    f = labeled_frame(tmp_path)
    r = await ve.run_eval([Broken(), Stub(f, {"tell me a joke": None})], [], [("tell me a joke", None)], [],
                          {"tools"}, tmp_path)
    assert "no weights" in r["models"]["broken"]["error"]
    assert r["models"]["stub"]["tools"]["all_tools"]["left_alone"] == 100.0
