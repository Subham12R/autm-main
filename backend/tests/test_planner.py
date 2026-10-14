"""Multi-step requests inside apps with no adapter: Gemma plans, Clef acts, sends ask first."""

from autm.agent.loop import AgentLoop
from autm.agent.planner import screen_listing, to_steps
from autm.agent.rules import AppIndex
from autm.actor.log import NullLog
from autm.actor.matcher import Element
from autm.protocol import AXNode, Tree
from tests.test_loop import FakeControl, FakeGemma, FakeDecider, FakeSession, el

TG = "ru.keepcoder.Telegram"
APPS = AppIndex({"telegram": TG})


class PlanGemma(FakeGemma):
    """Returns the scripted plans in order, then 'done'."""
    def __init__(self, *plans):
        super().__init__()
        self.plans, self.prompts = list(plans), []

    async def generate_json(self, skill, user, max_tokens=200):
        self.prompts.append((skill, user))
        return {"steps": self.plans.pop(0) if self.plans else []}


class FakeTelegram(FakeControl):
    def __init__(self):
        super().__init__([])
        self.open, self.typed, self.sent = None, "", None

    async def get_tree(self, app="frontmost", **_):
        kids = [el("search", "AXTextField", "Search", "Chats"), el("rg", "AXRow", "RG Bhaiya", "Chats"),
                el("mom", "AXRow", "Mom", "Chats")]
        if self.open:
            kids.append(el("msg", "AXTextArea", "Message", "Chat", value=self.typed))
        return Tree(app=TG, nodes=[AXNode(id="w", role="AXWindow", title="Telegram", frame=[0, 0, 900, 700],
                                          enabled=True, focused=True, children=kids)])

    async def click(self, node_id=None, confirm=False, **kw):
        await super().click(node_id, confirm, **kw)
        if node_id == "rg":
            self.open = "RG Bhaiya"

    async def type_text(self, text, app=None, confirm=False):
        await super().type_text(text, app, confirm)
        if self.open:
            self.typed += text

    async def key(self, combo, app=None, confirm=False):
        await super().key(combo, app, confirm)
        if combo == "return" and self.typed:
            self.sent, self.typed = self.typed, ""


def run(session, control, gemma):
    return AgentLoop(session, FakeDecider(route="ui_action"), gemma, APPS, control=control, decisions=NullLog())


PLAN = ["click “RG Bhaiya” (Chats)", "type “I'm outside” into “Message”", "press return"]


async def test_plan_opens_the_chat_types_and_asks_before_sending():
    c, s, g = FakeTelegram(), FakeSession(approve=True), PlanGemma(PLAN)
    await run(s, c, g).run("search for RG and send him I'm outside")
    assert c.open == "RG Bhaiya" and c.sent == "I'm outside"
    assert [p.prompt for t, p in s.sent if t == "confirm"] == ["Send “I'm outside”?"]
    assert len(g.prompts) == 2 and "Done so far: clicked RG Bhaiya" in g.prompts[1][1]   # round 2 saw progress
    assert s.finished().ok


async def test_saying_no_sends_nothing():
    c, s = FakeTelegram(), FakeSession(approve=False)
    await run(s, c, PlanGemma(PLAN)).run("search for RG and send him I'm outside")
    assert c.sent is None and c.typed == "I'm outside" and s.finished().summary == "Okay, I didn't send it"
    assert not any(t == "ask" for t, _ in s.sent)                   # planned directly, no "which one?"


def test_a_plan_cannot_add_risky_steps_the_request_didnt_ask_for():
    steps = to_steps(["click “RG Bhaiya”", "click “Delete chat”", "click “Mom”"], "open my chat with RG")
    assert [s.target for s in steps] == ["RG Bhaiya"]              # stops before "Delete"


def test_screen_listing_is_compact_and_redacted():
    els = [Element("1", "row", "token ghp_" + "A" * 36, "Chats"), Element("2", "field", "Message", "Chat")]
    listing = screen_listing(els)
    assert listing.splitlines()[0] == "field “Message” (Chat)"       # fields first
    assert "ghp_" not in listing
