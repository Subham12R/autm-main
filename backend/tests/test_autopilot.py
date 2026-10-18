"""Autopilot: goal detection, set-of-marks observation, the action loop, its guards, and the Skill Store."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
from PIL import Image

from autm.agent import autopilot, mcp_client
from autm.control import ControlError
from autm.learn import store
from autm.learn.workflow import Library
from autm.protocol import AXNode, ScreenText, ScreenTextItem, TaskStepState, Tree


def node(id_, role, label, frame, kind=None, children=()):
    return AXNode(id=id_, role=role, label=label, title=label, frame=list(frame), enabled=True, focused=False,
                  children=list(children), kind=kind)


def shop_tree(cart_label="Add to Cart") -> Tree:
    win = node("w", "AXWindow", "Amazon.in", (0, 0, 1000, 600), children=[
        node("n1", "AXSearchField", "Search Amazon.in", (200, 20, 400, 30), kind="search"),
        node("n2", "AXButton", cart_label, (700, 300, 120, 36), kind="button"),
        node("n3", "AXButton", "Place your order", (700, 400, 160, 36), kind="button"),
        node("n4", "AXLink", "USB-C Hub 7-in-1", (100, 200, 300, 24), kind="link"),
    ])
    return Tree(app="company.thebrowser.dia", nodes=[win])


class FakeControl:
    def __init__(self, trees=None, change=True):
        self.calls: list[tuple] = []
        self.trees = trees or [shop_tree()]
        self.change = change
        self.n = 0

    async def get_tree(self, app="frontmost", **_):
        if app == "com.apple.dock":
            if getattr(self, "dock", None) is None:
                raise ControlError("app_not_found", "no Dock here")
            return self.dock
        t = self.trees[min(self.n, len(self.trees) - 1)]
        return t

    async def screenshot_info(self, target="window", scale=1.0):
        # a 2000x1200 "retina" capture of a 1000x600 point screen; it changes after every action
        self.n += 1
        shade = (self.n * 40) % 255 if self.change else 128
        p = Path(tempfile.mkdtemp()) / "s.png"
        Image.new("RGB", (2000, 1200), (shade, shade, shade)).save(p)
        return str(p), [0.0, 0.0, 1000.0, 600.0]

    async def screen_text(self, target="window", keep_image=False):
        return ScreenText(app="", items=[ScreenTextItem(text="Free delivery tomorrow", x=100, y=500, w=200, h=20)])

    async def click(self, node_id=None, *, x=None, y=None, button="left", count=1, confirm=False, anchor=None):
        self.calls.append(("click", node_id, x, y, count, confirm))

    async def type_text(self, text, app=None, confirm=False):
        self.calls.append(("type", text, app))

    async def key(self, combo, app=None, confirm=False):
        self.calls.append(("key", combo, confirm))

    async def scroll(self, dy=0, dx=0, node_id=None, x=None, y=None):
        self.calls.append(("scroll", dy, node_id, x, y))

    async def launch(self, bundle_id):
        self.calls.append(("launch", bundle_id))


class ScriptedSeer:
    """A vision model that answers from a script, and remembers what it was shown."""
    loaded = True

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.images: list[str] = []

    async def see(self, image, system, prompt, max_tokens=300):
        self.prompts.append(prompt)
        self.images.append(image)
        assert Path(image).exists()
        return json.dumps(self.replies.pop(0)) if self.replies else '{"action": "fail", "reason": "script ran out"}'


def hooks(confirms=True, answers=("",)):
    log = {"confirm": [], "ask": [], "steps": []}
    answers = list(answers)

    async def progress(_):
        pass

    async def confirm(prompt, detail):
        log["confirm"].append(prompt)
        return confirms

    async def ask(q):
        log["ask"].append(q)
        return answers.pop(0) if answers else ""

    async def steps(s):
        log["steps"].append(s)

    return autopilot.Hooks(progress=progress, confirm=confirm, ask=ask, steps=steps,
                           find_app=lambda n: ("safari", "com.apple.safari") if "safari" in n.lower() else None,
                           app_name=lambda b: (b or "").rsplit(".", 1)[-1]), log


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(autopilot, "SETTLE_S", 0)
    monkeypatch.setattr(autopilot, "SETTLE_OPEN_S", 0)


# MARK: goals

@pytest.mark.parametrize("task", [
    "book an uber to the airport", "order a phone case on amazon", "can you order biryani from swiggy",
    "get me a cab to koramangala", "add a usb hub to my amazon cart", "buy a 65w charger",
    "search for headphones on flipkart and add the cheapest to cart", "autopilot: open youtube and play lofi",
])
def test_wants_goals(task):
    assert autopilot.wants(task)


@pytest.mark.parametrize("task", [
    "open youtube and play lofi", "sort the files in order of size", "open facebook", "play my liked songs",
    "book a meeting with sam at 3", "set a timer for 5 minutes", "open my notebook", "buy milk", "order pizza",
])
def test_leaves_other_requests(task):
    assert autopilot.wants(task) is None


def test_explicit_prefix_keeps_only_the_goal():
    assert autopilot.wants("Autopilot, find a hotel in Goa under 3000") == "find a hotel in Goa under 3000"


# MARK: observing

async def test_observe_marks_elements_and_maps_pixels():
    h, _ = hooks()
    pilot = autopilot.Autopilot(FakeControl(), ScriptedSeer([]), None, h)
    view = await pilot.observe()
    labels = [m.label for m in view.marks]
    assert "Add to Cart" in labels and "Search Amazon.in" in labels
    assert "Free delivery tomorrow" in labels            # few elements: OCR lines join as marks
    assert [m.n for m in view.marks] == list(range(1, len(view.marks) + 1))
    assert view.image and view.image.endswith(".jpg")
    with Image.open(view.image) as im:
        assert max(im.size) <= autopilot.IMAGE_EDGE
    # the screenshot is 1280 px wide for 1000 points: pixel 640 is point 500
    assert view.point(640, 128) == pytest.approx((500, 100), abs=0.5)
    assert view.label_at((760, 318)) == "Add to Cart"


# MARK: the loop

async def test_runs_to_done_through_marks():
    seer = ScriptedSeer([
        {"step": "Search for hubs", "action": "type", "mark": 1, "text": "usb c hub", "enter": True},
        {"step": "Open the hub", "action": "click", "mark": 3},
        {"step": "Add to cart", "action": "click", "mark": 4},
        {"action": "done", "summary": "Added the USB-C Hub to your cart"},
    ])
    ctl = FakeControl()
    h, log = hooks()
    pilot = autopilot.Autopilot(ctl, seer, None, h)
    view = await pilot.observe()
    by_label = {m.label: m.n for m in view.marks}
    seer.replies[1]["mark"] = by_label["USB-C Hub 7-in-1"]
    seer.replies[2]["mark"] = by_label["Add to Cart"]
    seer.replies[0]["mark"] = by_label["Search Amazon.in"]
    summary = await pilot.run("add a usb c hub to my amazon cart")
    assert summary == "Added the USB-C Hub to your cart"
    kinds = [c[0] for c in ctl.calls]
    assert kinds == ["click", "type", "key", "click", "click"]
    assert ctl.calls[1][1] == "usb c hub" and ctl.calls[2][1] == "return"
    assert ctl.calls[4][1] == "n2" and ctl.calls[4][5] is False          # Add to Cart: no approval needed
    last = log["steps"][-1]
    assert [s.state for s in last.steps].count(TaskStepState.DONE) == 3
    assert "Done so far" in seer.prompts[1] and "typed “usb c hub”" in seer.prompts[1]


async def test_final_purchase_click_needs_approval():
    ctl = FakeControl()
    h, _ = hooks()
    pilot = autopilot.Autopilot(ctl, ScriptedSeer([]), None, h)
    view = await pilot.observe()
    n = next(m.n for m in view.marks if m.label == "Place your order")
    pilot.seer = ScriptedSeer([{"action": "click", "mark": n}, {"action": "done", "summary": "Ordered"}])
    await pilot.run("order a usb hub on amazon")
    assert ctl.calls[0] == ("click", "n3", None, None, 1, True)


async def test_a_no_stops_the_run():
    class Denying(FakeControl):
        async def click(self, node_id=None, *, confirm=False, **kw):
            if confirm:
                raise ControlError("denied", "you said no")
            await super().click(node_id, confirm=confirm, **kw)

    ctl = Denying()
    h, _ = hooks()
    pilot = autopilot.Autopilot(ctl, ScriptedSeer([]), None, h)
    n = next(m.n for m in (await pilot.observe()).marks if m.label == "Place your order")
    pilot.seer = ScriptedSeer([{"action": "click", "mark": n}, {"action": "click", "mark": n}])
    with pytest.raises(autopilot.Finished) as e:
        await pilot.run("order it")
    assert not e.value.ok and "stopped" in e.value.summary


async def test_secrets_are_never_typed():
    ctl = FakeControl()
    h, _ = hooks()
    seer = ScriptedSeer([{"action": "type", "text": "4111 1111 1111 1111"}])
    with pytest.raises(autopilot.Finished) as e:
        await autopilot.Autopilot(ctl, seer, None, h).run("pay for my order")
    assert "password or a code" in e.value.summary
    assert not any(c[0] == "type" for c in ctl.calls)


async def test_message_return_asks_first():
    chat = Tree(app="net.whatsapp.WhatsApp", nodes=[node("w", "AXWindow", "Sam", (0, 0, 1000, 600), children=[
        node("f", "AXTextArea", "Type a message", (200, 550, 600, 30), kind="field")])])
    ctl = FakeControl(trees=[chat])
    h, log = hooks(confirms=False)
    h.app_name = lambda b: "whatsapp"
    seer = ScriptedSeer([{"action": "type", "mark": 1, "text": "on my way", "enter": True}])
    with pytest.raises(autopilot.Finished) as e:
        await autopilot.Autopilot(ctl, seer, None, h).run("message sam that I'm on my way")
    assert log["confirm"] == ["Send “on my way”?"] and "stopped" in e.value.summary
    assert ("type", "on my way", "net.whatsapp.WhatsApp") in ctl.calls
    assert not any(c[0] == "key" for c in ctl.calls)


async def test_stuck_screen_is_cut_off():
    ctl = FakeControl(change=False)
    h, _ = hooks()
    seer = ScriptedSeer([{"action": "scroll", "direction": "down"}] * 10)
    with pytest.raises(autopilot.Finished) as e:
        await autopilot.Autopilot(ctl, seer, None, h).run("find the reviews")
    assert "stuck" in e.value.summary
    assert "changed nothing" in seer.prompts[1]                     # told after the first no-op
    assert "Do something different" in seer.prompts[2]               # the loop guard's replan
    assert sum(1 for c in ctl.calls if c[0] == "scroll") == 3        # same action, same screen, 3rd time: stop


async def test_ask_and_open_url_and_app():
    ctl = FakeControl()
    h, log = hooks(answers=["the blue one"])
    seer = ScriptedSeer([
        {"action": "ask", "question": "Which colour?"},
        {"action": "open_app", "name": "Safari"},
        {"action": "key", "keys": "⌘L"},
        {"action": "done", "summary": "ok"},
    ])
    pilot = autopilot.Autopilot(ctl, seer, None, h)
    assert await pilot.run("buy a case") == "ok"
    assert log["ask"] == ["Which colour?"] and "you said “the blue one”" in seer.prompts[1]
    assert ("launch", "com.apple.safari") in ctl.calls and ("key", "cmd+l", False) in ctl.calls


async def test_without_eyes_the_writer_gets_the_list():
    class Writer:
        def __init__(self):
            self.seen = []

        async def generate(self, skill, user, max_tokens=160):
            self.seen.append((skill, user))
            from autm.models.writer import Generation
            return Generation('{"action": "done", "summary": "fine"}', 1.0, 3, 0.0)

    class Blind(FakeControl):
        async def screenshot_info(self, *a, **k):
            raise ControlError("permission_denied", "Screen Recording isn't allowed for Autm")

    w = Writer()
    h, _ = hooks()
    assert await autopilot.Autopilot(Blind(), ScriptedSeer([]), w, h).run("order a hub") == "fine"
    assert w.seen[0][0] == "autopilot" and "Add to Cart" in w.seen[0][1]


# MARK: computer-use-mcp

def test_mcp_scale_matches_its_api_limits():
    assert mcp_client.api_scale(1280, 720) == 1.0
    s = mcp_client.api_scale(1512, 982)
    assert 1512 * 982 * s * s <= 1.15 * 1024 * 1024 + 1
    assert mcp_client.api_scale(3008, 1692) == pytest.approx(min(1568 / 3008, (1.15 * 1024 * 1024 / (3008 * 1692)) ** 0.5))


async def test_mcp_driver_converts_points(monkeypatch):
    sent = []

    class Fake:
        alive = True

        async def call(self, name, args):
            sent.append((name, args))
            return {}

    async def computer():
        return Fake()

    monkeypatch.setattr(mcp_client, "computer", computer)
    ctl = FakeControl()
    h, log = hooks()
    pilot = autopilot.Autopilot(ctl, ScriptedSeer([]), None, h, driver="mcp")
    view = await pilot.observe()
    n_cart = next(m.n for m in view.marks if m.label == "Add to Cart")
    n_buy = next(m.n for m in view.marks if m.label == "Place your order")
    pilot.seer = ScriptedSeer([{"action": "click", "mark": n_cart}, {"action": "type", "text": "hi"},
                               {"action": "click", "mark": n_buy}, {"action": "done", "summary": "ok"}])
    await pilot.run("order a hub")
    assert sent[0] == ("computer", {"action": "left_click", "coordinate": [760, 318]})   # 1000x600 needs no scaling
    assert sent[1] == ("computer", {"action": "type", "text": "hi"})
    assert log["confirm"] == ["Click “Place your order”?"]                              # Python asks for the MCP driver
    assert not ctl.calls                                                               # nothing went through Swift


# MARK: Skill Store

def test_store_installs_goals_and_routines(tmp_path):
    lib = Library(tmp_path)
    ids = {i.id for i in store.items(lib)}
    assert {"uber-ride", "amazon-order", "youtube-play", "start-workday"} <= ids
    assert store.install(lib, "uber-ride").startswith("Added “Book an Uber”")
    assert "already" in store.install(lib, "uber-ride")
    assert store.install(lib, "start-workday").startswith("Added")
    wf, params = lib.match("book an uber to the airport")
    assert params == {"place": "the airport"} and wf.steps[0].kind == "goal" and "{place}" in wf.steps[0].say
    wf, _ = lib.match("start my workday")
    assert all(s.kind == "request" for s in wf.steps)
    assert {i.id for i in store.items(lib) if i.installed} == {"uber-ride", "start-workday"}


def test_every_store_goal_has_its_params():
    import re
    for item in store.catalog():
        text = " ".join(item.get("triggers", [])) + " " + str(item.get("goal", ""))
        for name in set(re.findall(r"\{(\w+)\}", text)):
            assert name in (item.get("params") or {}), (item["id"], name)
        assert item.get("goal") or item.get("steps"), item["id"]


async def test_nested_action_from_a_small_model():
    ctl = FakeControl()
    h, _ = hooks()
    seer = ScriptedSeer([{"thought": "x", "action": {"action": "open_url", "url": "amazon.in/s?k=usb hub"}},
                         {"action": "done", "summary": "ok"}])
    opened = []

    async def fake_open(self, url):
        opened.append(url)

    import types
    pilot = autopilot.Autopilot(ctl, seer, None, h)
    pilot._open_url = types.MethodType(fake_open, pilot)
    assert await pilot.run("order a usb hub") == "ok"
    assert opened == ["https://amazon.in/s?k=usb+hub"]


# MARK: round 5 test session fixes

async def test_eyes_that_wont_load_fall_back_to_the_list():
    class Broken:
        loaded = False

        async def see(self, *a, **k):
            raise ValueError("Cannot load imports from non-existent stub 'librosa/__init__.pyi'")

    class Writer:
        async def generate(self, skill, user, max_tokens=160):
            from autm.models.writer import Generation
            return Generation('{"action": "done", "summary": "ok without eyes"}', 1.0, 3, 0.0)

    h, _ = hooks()
    pilot = autopilot.Autopilot(FakeControl(), Broken(), Writer(), h)
    assert await pilot.run("book me a uber ride to newtown") == "ok without eyes"
    assert pilot.vision_ok is False


@pytest.mark.parametrize("task", ["find me a cab to newtown kolkata", "book me a Uber ride to Newtown", "call a cab"])
def test_ride_phrasings(task):
    assert autopilot.wants(task)


def test_store_goal_takes_its_value_from_the_sentence(tmp_path):
    lib = Library(tmp_path)
    store.install(lib, "ola-ride")
    wf = lib.all()[0]
    assert wf.guess("find me a cab to newtown kolkata") == {"place": "newtown kolkata"}
    assert wf.guess("book a ride") == {}


def test_playlist_with_songs_is_a_goal():
    from autm.tools.domains.media import playlist_goal
    assert "“DHH”" in playlist_goal("create me a spotify playlist of dhh tracks")
    assert "add 10 popular" in playlist_goal("make me a playlist with lofi songs on spotify")
    assert "Stop with done once it has that name" in playlist_goal("make a playlist called gym")
    assert playlist_goal("create a playlist") is None


# MARK: Clef decides the steps

class ScriptedClef:
    """Clef answering from a script: (box label or None, action, target conf, action conf, done)."""

    def __init__(self, script):
        import asyncio
        self.ready = asyncio.Event()
        self.ready.set()
        self.embedder = None
        self.script = list(script)
        self.seen: list[tuple[list[str], list | None]] = []

    async def step(self, state, candidates, images=None, actions=None):
        from autm.models.cloud import StepDecision
        assert "the goal is done" in actions and state["goal"]
        self.seen.append((candidates, images))
        label, action, tc, ac, done = self.script.pop(0) if self.script else (None, "it can't be done", 0.9, 0.9, 0.0)
        target = next((i for i, c in enumerate(candidates) if label and f"“{label}”" in c), None)
        return StepDecision(target=target, target_confidence=tc, action=action, action_confidence=ac,
                            done=done, risky=0.0)


class Words:
    def __init__(self, text):
        self.text, self.prompts = text, []

    async def generate(self, skill, prompt, max_tokens=160):
        self.prompts.append((skill, prompt))
        return type("G", (), {"text": self.text})()


async def test_clef_picks_boxes_and_the_writer_only_writes():
    clef = ScriptedClef([("Search Amazon.in", "type into it", 0.9, 0.9, 0.0),
                         ("USB-C Hub 7-in-1", "click it", 0.8, 0.9, 0.0),
                         ("Add to Cart", "click it", 0.7, 0.8, 0.1),
                         (None, "the goal is done", 0.2, 0.9, 0.95)])
    seer, writer, ctl = ScriptedSeer([]), Words("usb c hub"), FakeControl()
    h, _ = hooks()
    pilot = autopilot.Autopilot(ctl, seer, writer, h, decider=clef)
    assert await pilot.run("add a usb c hub to my amazon cart") == "Done"
    assert [c[0] for c in ctl.calls] == ["click", "type", "key", "click", "click"]
    assert ctl.calls[1][1] == "usb c hub" and ctl.calls[2][1] == "return"       # a search box: Return after
    assert ctl.calls[4][1] == "n2"
    assert seer.prompts == []                                                    # the vision model never asked
    assert [s for s, _ in writer.prompts] == ["autopilot_words"]
    assert clef.seen[0][1] and Path(clef.seen[0][1][0]).suffix == ".jpg"         # Clef saw the marked screenshot


async def test_unsure_clef_hands_the_turn_to_the_vision_model():
    clef = ScriptedClef([("Add to Cart", "click it", 0.2, 0.9, 0.0),             # box unsure
                         (None, "open a website or an app", 0.9, 0.9, 0.0)])     # not Clef's to pick
    seer = ScriptedSeer([{"action": "click", "mark": 2}, {"action": "done", "summary": "ok"}])
    ctl = FakeControl()
    h, _ = hooks()
    pilot = autopilot.Autopilot(ctl, seer, Words(""), h, decider=clef)
    assert await pilot.run("add the hub to my amazon cart") == "ok"
    assert len(seer.prompts) == 2


async def test_clef_risky_click_still_needs_approval():
    clef = ScriptedClef([("Place your order", "click it", 0.9, 0.9, 0.0), (None, "the goal is done", 0, 0.9, 0.9)])
    ctl = FakeControl()
    h, _ = hooks()
    await autopilot.Autopilot(ctl, ScriptedSeer([]), Words(""), h, decider=clef).run("order a usb hub on amazon")
    assert ctl.calls[0] == ("click", "n3", None, None, 1, True)


async def test_clef_failure_falls_back():
    class Broken(ScriptedClef):
        async def step(self, *a, **k):
            raise RuntimeError("no metal")
    seer = ScriptedSeer([{"action": "done", "summary": "fine"}])
    h, _ = hooks()
    assert await autopilot.Autopilot(FakeControl(), seer, Words(""), h, decider=Broken([])).run("order a hub on amazon") == "fine"


async def test_type_into_a_button_types_into_the_search_box_instead():
    """On 18 Oct Clef answered "type into it" on buttons and links, and every one went to the slower model."""
    clef = ScriptedClef([("Add to Cart", "type into it", 0.8, 0.9, 0.0), (None, "the goal is done", 0.2, 0.9, 0.95)])
    seer, writer, ctl = ScriptedSeer([]), Words("usb c hub"), FakeControl()
    h, _ = hooks()
    assert await autopilot.Autopilot(ctl, seer, writer, h, decider=clef).run("find a usb c hub on amazon") == "Done"
    assert [c[0] for c in ctl.calls][:3] == ["click", "type", "key"] and ctl.calls[1][1] == "usb c hub"
    assert seer.prompts == []
