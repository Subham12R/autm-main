"""Eyes: OCR'd screen text as elements, clicking what's only visible on screen, and screen questions."""

import pytest

from autm.actor.log import NullLog
from autm.agent import chat
from autm.agent.loop import AgentLoop
from autm.agent.screen import screen_question
from autm.perception import eyes
from autm.protocol import ScreenText, ScreenTextItem
from tests.test_loop import APPS, FakeControl, FakeGemma, FakeDecider, FakeSession, tree


def seen(*lines, app="com.apple.mail", path=None):
    return ScreenText(app=app, path=path, items=[
        ScreenTextItem(text=t, x=100, y=100 + 40 * i, w=120, h=20, confidence=0.95) for i, t in enumerate(lines)])


@pytest.mark.parametrize("text, yes", [
    ("what's on my screen", True), ("explain this error", True), ("summarize this article", True),
    ("what does this say", True), ("I just opened a PDF, can you summarize it", True),
    ("read the email", True), ("what am I looking at", True),
    ("open safari", False), ("what's the weather", False), ("summarize my day", False), ("play this song", False),
])
def test_screen_questions(text, yes):
    assert screen_question(text) is yes


def test_ocr_lines_become_clickable_elements():
    els = eyes.elements(seen("Share", "Export as PDF", "x", "Share"))
    assert [e.label for e in els] == ["Share", "Export as PDF", "Share"]       # 1-char noise dropped
    assert all(e.kind == "text" and e.context == eyes.SEEN for e in els)
    assert eyes.point(els[1]) == (160, 150)                                      # center of the box
    assert eyes.point(type(els[0])(id="b1", kind="button", label="x")) is None


class SeeingControl(FakeControl):
    def __init__(self, trees, screen):
        super().__init__(trees)
        self.screen = screen

    async def screen_text(self, target="window", keep_image=False):
        self.calls.append(("screen_text", target, keep_image))
        return self.screen

    async def click(self, node_id=None, confirm=False, x=None, y=None, **_):
        await self._approve(node_id or (x, y), confirm)
        self.calls.append(("click", node_id) if node_id else ("click_at", x, y))


async def test_actor_clicks_what_it_can_only_see():
    # the tree has one unrelated button; "Export as PDF" exists only as pixels (a web view)
    c = SeeingControl([tree("Back")], seen("File", "Export as PDF", "Print"))
    s = FakeSession()
    await AgentLoop(s, FakeDecider(route="ui_action"), FakeGemma(), APPS, control=c, decisions=NullLog()).run(
        "click export as pdf")
    assert ("click_at", 160, 150) in c.calls
    assert s.finished().ok


class FakeEyes:
    def __init__(self, answer="It's a Python traceback: a KeyError for 'user' on line 12."):
        self.answer, self.asked = answer, []

    async def look(self, image, question, screen_text=""):
        self.asked.append((image, question, screen_text))
        return self.answer


async def test_look_answers_about_the_screen_and_speaks_for_voice():
    c = SeeingControl([tree()], seen("Traceback (most recent call last):", "KeyError: 'user'", path="/tmp/s.png"))
    s, e = FakeSession(), FakeEyes()
    await AgentLoop(s, FakeDecider(), FakeGemma(), APPS, control=c, decisions=NullLog(), eyes=e).run(
        "explain this error", "voice")
    assert ("screen_text", "window", True) in c.calls
    image, question, text = e.asked[0]
    assert image == "/tmp/s.png" and question == "explain this error" and "KeyError" in text
    assert s.finished().ok and s.finished().summary.startswith("It's a Python traceback")
    assert [p.text for t, p in s.sent if t == "speak"] == [e.answer]


async def test_without_screen_recording_it_says_how_to_fix_it():
    c = SeeingControl([tree()], seen(path=None))
    s = FakeSession()
    await AgentLoop(s, FakeDecider(), FakeGemma(), APPS, control=c, decisions=NullLog(), eyes=FakeEyes()).run(
        "what's on my screen")
    assert not s.finished().ok and "Screen Recording" in s.finished().summary


async def test_ask_autm_uses_eyes_for_screen_questions():
    asked = []

    async def look(q):
        asked.append(q)
        return "A Google search for notch apps."

    r = await chat.reply("what's on my screen", None, FakeGemma(), APPS, lambda t, s: None, look=look)
    assert r.text == "A Google search for notch apps." and not r.task and asked == ["what's on my screen"]
