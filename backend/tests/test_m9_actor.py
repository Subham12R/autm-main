"""M9 actor: semantic snapshot -> intent -> matcher -> decide -> forms, and the Gemma boundary."""

import ast
import json
from pathlib import Path

import pytest

from autm.actor import decide, forms
from autm.actor.actor import candidates_for, rank_step
from autm.actor.bench import run as bench
from autm.actor.fixtures import builtin, finder, mail, settings, webform
from autm.actor.intent import parse
from autm.actor.log import DecisionLog
from autm.actor.matcher import Element, Ranking, rank
from autm.perception import snapshot
from autm.protocol import AXNode, Tree

ACTOR = Path(__file__).resolve().parent.parent / "autm" / "actor"


# MARK: snapshot

def node(id, role, title=None, value=None, children=(), **kw):
    return AXNode(id=id, role=role, title=title, value=value, frame=kw.pop("frame", [0, 0, 50, 20]), enabled=True,
                  focused=False, children=list(children), **kw)


def test_snapshot_derives_kind_context_and_row_labels_for_old_trees():
    tree = Tree(app="x", nodes=[node("w", "AXWindow", "Inbox", children=[
        node("tb", "AXToolbar", children=[node("b", "AXButton", "Archive")]),
        node("t", "AXTable", "Messages", children=[
            node("r", "AXRow", children=[node("s1", "AXStaticText", value="Sam Lee"),
                                         node("s2", "AXStaticText", value="Re: slides")])]),
        node("hidden", "AXButton", "Ghost", frame=[0, 0, 0, 0]),
    ])])
    els = {e.id: e for e in snapshot.elements(tree)}
    assert els["b"].kind == "button" and els["b"].context == "Inbox › Toolbar"
    assert els["r"].kind == "row" and els["r"].label == "Sam Lee — Re: slides" and els["r"].context == "Inbox › Messages"
    assert "hidden" not in els


def test_snapshot_prefers_swift_semantics_and_keeps_menu_items():
    tree = Tree(app="x", nodes=[node("m", "AXMenuItem", "Bold", label="Bold", context="Format › Font", kind="menuitem",
                                     shortcut="cmd+b", frame=[0, 0, 0, 0])])
    (e,) = snapshot.elements(tree)
    assert (e.kind, e.context, e.shortcut) == ("menuitem", "Format › Font", "cmd+b")


def test_diff_sees_state_changes():
    a = [Element("1", "checkbox", "Dark", checked=False)]
    b = [Element("9", "checkbox", "Dark", checked=True)]
    assert snapshot.diff(a, b)["changed"] and not snapshot.diff(a, a)["changed"]


# MARK: intent

@pytest.mark.parametrize("text, steps", [
    ("archive the email from Sam", ["select Sam", "press archive"]),
    ("open the email from Priya", ["open Priya"]),
    ("search for flights to Rome", ['type "flights to Rome" into search', "press return"]),
    ("type 'hello' into the subject", ['type "hello" into subject']),
    ("put the cursor in the subject", ["focus subject"]),
    ("turn on dark mode", ["check dark mode"]),
    ("check for new mail", ["press check for new mail"]),
    ("click Archive then reply", ["press Archive", "press reply"]),
    ("write a reply saying I'll be late", ["press reply", "type text into"]),
])
def test_intent_plans(text, steps):
    assert [s.describe() for s in parse(text).steps] == steps


def test_intent_values_and_app():
    i = parse("send it to ada@example.com tomorrow in Mail")
    assert i.app == "Mail" and i.values["email"] == "ada@example.com" and i.values["date"] == "tomorrow"


# MARK: matcher on fixtures

@pytest.mark.parametrize("fx", builtin(), ids=lambda f: f.name)
def test_matcher_on_fixtures_with_double_check(fx):
    els = snapshot.elements(fx.tree)
    for case in fx.cases:
        for step, want in zip(parse(case.request).steps, case.expect):
            cands = candidates_for(step, els)
            r = rank_step(step, cands)
            label = want.split("@")[0].strip()
            top = [cands[i].label for i in r.top(3)]
            if r.gap >= decide.GAP:
                assert top[0] == label, (case.request, step.describe(), top)
            else:                                   # a near-tie: the right answer must be among the checked
                assert label in top, (case.request, step.describe(), top)


async def test_benchmark_meets_targets_offline():
    r = await bench(builtin())
    assert r["with_check"] >= 0.85 and r["gemma_calls"] == 0 and r["p95_ms"] <= 60


def test_menu_items_are_the_fallback_rung():
    els = [Element("1", "button", "Bold", "Toolbar"), Element("2", "menuitem", "Bold", "Format › Font")]
    assert els[rank("make it bold", els, kind="button").order[0]].id == "1"
    step = parse("bold from the format menu").steps[0]
    assert step.kind == "menuitem" and els[rank_step(step, els).order[0]].id == "2"


# MARK: decide

def _r(*scores):
    return Ranking(list(range(len(scores))), list(scores))


ELS = [Element("a", "button", "Save", "Sheet: Export"), Element("b", "button", "Save", "Toolbar"),
       Element("c", "button", "Save As…", "Toolbar")]


async def test_clear_winner_needs_no_questions():
    asked = []
    c = await decide.decide("press save", ELS, _r(3.0, 2.0, 1.0), yes_no=lambda *a: asked.append(a), ask=None)
    assert c.how == "direct" and c.element.id == "a" and not asked


async def test_near_tie_goes_to_decider_then_user():
    async def yes_no(state, statements):
        assert len(statements) == 3 and "Sheet: Export" in statements[0]
        return [0.3, 0.8, 0.2]
    c = await decide.decide("press save", ELS, _r(2.0, 1.95, 1.9), yes_no=yes_no)
    assert c.how == "decider" and c.element.id == "b"

    async def unsure(state, statements):
        return [0.55, 0.5, 0.2]

    async def ask(q, chips):
        assert chips[0] == "button “Save” in Sheet: Export"
        return "the second one"
    c = await decide.decide("press save", ELS, _r(2.0, 1.95, 1.9), yes_no=unsure, ask=ask)
    assert c.how == "user" and c.element.id == "b" and c.corrected


async def test_nothing_matching_asks_by_name():
    async def ask(q, chips):
        assert chips is None and "can't find" in q
        return "save as…"
    els = ELS + [Element("d", "button", "Export…", "Toolbar")]
    r = rank("press purple elephant", els, kind="button")
    c = await decide.decide("press purple elephant", els, r, ask=ask)
    assert c.element.id == "c" and c.how == "user"


async def test_a_lone_button_is_not_clicked_for_an_unrelated_request():
    ok = [Element("o", "button", "OK", "Dialog: Alert")]
    c = await decide.decide("press purple elephant", ok, rank("press purple elephant", ok, kind="button"))
    assert c.element is None and c.how == "none"
    c = await decide.decide("press ok", ok, rank("ok", ok, kind="button"))
    assert c.element.id == "o" and c.how == "direct"


# MARK: forms

FIELDS = {"a": "First name", "b": "Last name", "c": "Email address", "d": "Phone", "e": "Street address",
          "f": "City", "g": "State", "h": "ZIP code", "i": "Country", "j": "Date of birth", "k": "Password",
          "l": "Company", "m": "Message", "n": "Website"}


@pytest.mark.parametrize("request_, expect", [
    ("fill this form with my name Ada Lovelace and ada@example.com",
     {"a": "Ada", "b": "Lovelace", "c": "ada@example.com"}),
    ("I'm Grace Hopper, grace@navy.mil, phone +1 (555) 010-2030, I work at the US Navy",
     {"a": "Grace", "b": "Hopper", "c": "grace@navy.mil", "d": "+1 (555) 010-2030", "l": "US Navy"}),
    ("address is 221 Baker Street, Austin, Texas 78701, United States",
     {"e": "221 Baker Street", "g": "Texas", "h": "78701", "i": "United States"}),
    ("born 1990-04-12, site https://ada.dev", {"j": "1990-04-12", "n": "https://ada.dev"}),
    ('sign me up as Alan Turing with the message "Looking forward to it"',
     {"a": "Alan", "b": "Turing", "m": "Looking forward to it"}),
])
def test_typed_form_fill(request_, expect):
    got = forms.plan(request_, FIELDS)
    assert got == expect and "k" not in got


async def test_form_fill_asks_decider_only_for_ambiguous_pairs():
    fields = {"x": "Name on card", "y": "Billing contact"}
    seen = []

    async def yes_no(state, statements):
        seen.extend(statements)
        return [0.9 if "Name on card" in s and "Ada Lovelace" in s else 0.1 for s in statements]
    got = await forms.fill("use Ada Lovelace", {"x": "Name on card"}, yes_no=yes_no)
    assert got == {"x": "Ada Lovelace"} and not seen        # "name" is a typed match, no question
    got = await forms.fill("put ada@example.com and call me Ada Lovelace", fields, yes_no=yes_no)
    assert seen and "y" not in got


# MARK: the Gemma boundary

def test_text_need_is_the_only_gemma_path_in_the_actor():
    for path in ACTOR.glob("*.py"):
        if path.name == "text_need.py":
            continue
        tree = ast.parse(path.read_text())
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        imports = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert "gemma" not in names | attrs, path.name
        assert not any("gemma" in m for m in imports | mods), path.name


# MARK: decision log

def test_decision_log_merges_outcomes(tmp_path):
    d = DecisionLog(tmp_path / "d.jsonl")
    opts = [Element("1", "button", "Save", "Sheet"), Element("2", "button", "Save", "Toolbar")]
    id_ = d.decision(task="save it", step="press save", app="x", options=opts, choice=opts[0], how="decider",
                     confidence=0.7, scores=[2.0, 1.9], yes=[0.7, 0.4])
    d.outcome(id_, "corrected", picked=opts[1])
    (entry,) = list(d.read())
    assert entry["choice"] == 0 and entry["outcome"] == "corrected" and entry["picked"]["context"] == "Toolbar"
    assert "id" not in entry["options"][0]                         # node ids are meaningless later
    assert json.loads((tmp_path / "d.jsonl").read_text().splitlines()[0])["how"] == "decider"
