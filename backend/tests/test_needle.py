"""Needle as the primary action selector: routing, the stall signal, and the training data shape."""

import asyncio
import json
import random
from types import SimpleNamespace

import pytest

from autm.actor.actor import Actor, ActorFailure
from autm.actor.intent import parse
from autm.actor.log import DecisionLog
from autm.actor.matcher import Element
from autm.learn import needle_data, needle_eval
from autm.learn.data import Example
from autm.models.needle import NeedleStep

MAIL = [Element("b1", "button", "Reply", "message toolbar"), Element("b2", "button", "Archive", "message toolbar"),
        Element("b3", "button", "Forward", "message toolbar"), Element("b4", "button", "New Message", "window toolbar"),
        Element("s1", "search", "Search", "window toolbar"),
        Element("r1", "row", "Priya — Q3 report draft", "message list"),
        Element("r2", "row", "Sam Lee — Re: slides", "message list"),
        Element("r3", "row", "Drafts", "sidebar"), Element("r4", "row", "Trash", "sidebar")]


class FakeNeedle:
    def __init__(self, outcome, pick=None, conf=0.9):
        self.ready = asyncio.Event()
        self.ready.set()
        self.outcome, self.pick, self.conf = outcome, pick, conf
        self.asked: list[list[str]] = []

    async def step(self, *, app, task, step, labels, done="nothing yet"):
        self.asked.append(labels)
        i = next((n for n, s in enumerate(labels) if self.pick and self.pick in s), None)
        return NeedleStep(self.outcome, i, "click", {}, self.conf)


def actor(tmp_path, needle, asked=None):
    laya = SimpleNamespace(ready=asyncio.Event())          # not ready: no encoder, no yes/no

    async def ask(q, opts=None):
        if asked is not None:
            asked.append(q)
        return ""

    async def nothing(*a):
        return True

    return Actor(None, laya, None, decisions=DecisionLog(path=tmp_path / "d.jsonl"), ask=ask, confirm=nothing,
                 progress=nothing, needle=needle)


TREE = SimpleNamespace(app="com.apple.mail")


async def test_needle_acts_on_a_sufficient_tree(tmp_path):
    n = FakeNeedle("act", pick="Archive")
    a = actor(tmp_path, n)
    step = parse("archive this email").steps[-1]
    got = await a.locate("archive this email", step, TREE, MAIL)
    assert got.how == "needle" and got.element.id == "b2"
    assert len(n.asked[0]) <= 12                              # the matcher's shortlist, not the whole tree


async def test_empty_call_is_a_stall_not_a_guess(tmp_path):
    a = actor(tmp_path, FakeNeedle("stall"))
    step = parse("archive this email").steps[-1]
    got = await a.locate("archive this email", step, TREE, MAIL)
    assert got.element is None and got.how == "stall" and a.stalls == 1


async def test_stall_stops_the_step_with_a_reason(tmp_path):
    a = actor(tmp_path, FakeNeedle("stall"))

    async def nothing_more(app=None):
        return []
    a.look = nothing_more
    step = parse("archive this email").steps[-1]
    with pytest.raises(ActorFailure, match="instead of guessing"):
        await a.step("archive this email", step, TREE, MAIL)


async def test_unsure_falls_back_to_the_old_path(tmp_path):
    asked: list[str] = []
    a = actor(tmp_path, FakeNeedle("unsure", pick="Reply", conf=0.2), asked)
    step = parse("archive this email").steps[-1]
    got = await a.locate("archive this email", step, TREE, MAIL)
    assert got.how != "needle"                               # Laya / the matcher decided, not Needle
    assert got.element is not None and got.element.id == "b2"


async def test_thin_tree_skips_needle(tmp_path):
    n = FakeNeedle("act", pick="Archive")
    a = actor(tmp_path, n)
    step = parse("archive this email").steps[-1]
    await a.locate("archive this email", step, TREE, MAIL, tree_ok=False)
    assert n.asked == []


def test_element_rows_keep_laya_options_and_add_stalls():
    e = Example({"task": "open the chat with Mom", "step": "open Mom", "app": "WhatsApp"},
                {"type": "choice", "instructions": "x", "criteria": ["button “Edit” in WhatsApp",
                                                                    "button “Mom” in WhatsApp › List of chats",
                                                                    "button “More” in WhatsApp"]},
                1, group="synth:WhatsApp:0")
    rows = needle_data.element_rows([e] * 30, random.Random(0), plan=False)
    acts = [r for r in rows if r["kind"] == "element"]
    stalls = [r for r in rows if r["kind"] == "element stall"]
    assert acts[0]["answers"] == [{"name": "click", "arguments": {"element": 'button "Mom" in WhatsApp > List of chats'}}]
    enum = acts[0]["tools"][0]["parameters"]["properties"]["element"]["enum"]
    assert enum == ['button "Edit" in WhatsApp', 'button "Mom" in WhatsApp > List of chats', 'button "More" in WhatsApp']
    assert stalls and all(r["answers"] == [] and "Mom" not in json.dumps(r["tools"]) for r in stalls)
    assert "Screen:\n- button" in acts[0]["query"]


def test_toggle_steps_become_toggle_calls():
    assert needle_data.ui_call("uncheck shuffle", 'checkbox "Shuffle" in Player') == {
        "name": "toggle", "arguments": {"element": 'checkbox "Shuffle" in Player', "on": False}}


def test_eval_scoring():
    want = [{"name": "web_open", "arguments": {"site": "youtube"}}]
    assert needle_eval.calls_ok(want, [{"name": "web_open", "arguments": {"site": "YouTube"}}])
    assert not needle_eval.calls_ok(want, [])
    assert needle_eval.calls_ok(want, [{"name": "web_open", "arguments": {"site": "youtube.com"}}], contains=True)
    assert needle_eval.calls_ok([], [])


# MARK: Needle in place of Gemma for tool calls and plans (Laya stays primary)

from autm.agent import planner
from autm.models.needle import NeedleFirst


class FakeGemma:
    loaded = True

    def __init__(self):
        self.tool_calls_asked = 0

    async def tool_calls(self, request, declarations, context="", max_tokens=220):
        self.tool_calls_asked += 1
        return [("gemma_tool", {})]

    async def compose(self, task, context=None):
        return "written by gemma"

    async def generate_json(self, skill, user, max_tokens=120):
        return {"steps": ["click “Gemma”"]}


class FakeNeedleEngine:
    def __init__(self, calls, ready=True):
        self.ready = asyncio.Event()
        if ready:
            self.ready.set()
        self._calls = calls
        self.queries: list[tuple[str, list]] = []

    async def calls(self, query, tools):
        self.queries.append((query, tools))
        return {"function_calls": self._calls, "confidence": 0.9}


DECL = {"type": "function", "function": {"name": "notch_start_timer", "description": "Start a timer.",
                                         "parameters": {"type": "object", "properties": {"seconds": {"type": "integer"}},
                                                        "required": ["seconds"]}}}


async def test_needle_makes_the_tool_calls_and_gemma_still_writes():
    g = FakeGemma()
    w = NeedleFirst(g, FakeNeedleEngine([{"name": "notch_start_timer", "arguments": {"seconds": 300}}]))
    assert await w.tool_calls("five minute timer", [DECL]) == [("notch_start_timer", {"seconds": 300})]
    assert g.tool_calls_asked == 0
    assert await w.compose("say hi") == "written by gemma"           # free text is Gemma's
    assert w.needle.queries[0][1][0]["name"] == "notch_start_timer"  # plain schema, not OpenAI's wrapper


async def test_gemma_makes_tool_calls_while_needle_cant_run():
    g = FakeGemma()
    w = NeedleFirst(g, FakeNeedleEngine([], ready=False))
    assert await w.tool_calls("five minute timer", [DECL]) == [("gemma_tool", {})] and g.tool_calls_asked == 1


async def test_needle_plans_multi_step_tasks():
    els = [Element("f1", "field", "Message", "Conversation"), Element("b1", "button", "New Chat", "Toolbar"),
           Element("s1", "search", "Search", "Sidebar")]
    calls = [{"name": "click", "arguments": {"element": 'button "New Chat" in Toolbar'}},
             {"name": "type_into", "arguments": {"element": 'field "Message" in Conversation', "text": "hi"}},
             {"name": "press_key", "arguments": {"key": "return"}}]
    w = NeedleFirst(FakeGemma(), FakeNeedleEngine(calls))
    steps = await planner.plan(w, "start a new chat and say hi", els, "WhatsApp")
    assert [s.verb for s in steps] == ["press", "type", "key"]
    assert steps[1].text == "hi"


async def test_an_empty_needle_plan_is_a_stall_not_gemma():
    w = NeedleFirst(FakeGemma(), FakeNeedleEngine([]))
    els = [Element("b1", "button", "New Chat", "Toolbar")]
    assert await planner.plan(w, "order a pizza", els, "WhatsApp") == []
