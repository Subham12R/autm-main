"""The actor: observe -> match -> decide -> act -> verify, one step at a time.

Laya decides every element (the matcher's encoder term and the near-tie yes/no, decide.py). When the
tree is thin (web views, canvases), on-screen text joins the candidates, and Gemma's eyes on a
screenshot are the last resort. Needle can be given the per-step choice too (`needle=`; off in the
app: Laya stays primary, Needle plans multi-step tasks in agent/planner.py); then an empty call is a
stall: look again once, then stop with a reason, never a guess.
Gemma writes only through `TextNeed`, for words that don't exist yet. Every decision goes to the
decision log, and its outcome follows.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..agent.rules import is_risky_combo, is_risky_label
from ..control import ControlError
from .. import prompts
from ..models.base import Timings
from ..perception import eyes
from ..perception import snapshot
from ..protocol import Tree
from . import decide as decider
from . import forms
from .intent import Step
from .log import DecisionLog, data_dir
from .matcher import Element, cosine, embed_texts, rank
from ..models.needle import NeedleStep
from .text_need import TextNeed

log = logging.getLogger("autm.actor")

MAX_NODES = 900                       # with the menu bar included
NEEDLE_SHORTLIST = 12                 # the matcher's top candidates Needle chooses from (Laya's MAX_OPTIONS)
SETTLE_S = 0.15                       # let the app react before re-reading
SINGLE_LINE = {"AXTextField", "AXSearchField", "AXComboBox"}
STEP_VERB = {"press": "Clicking", "open": "Opening", "select": "Selecting", "type": "Typing into",
             "check": "Turning on", "uncheck": "Turning off", "toggle": "Toggling", "focus": "Clicking into",
             "expand": "Expanding", "collapse": "Collapsing", "key": "Pressing", "scroll": "Scrolling"}


class ActorFailure(Exception):
    """Stop with a message for the notch."""


@dataclass
class Located:
    element: Element | None
    how: str
    decision_id: str | None


class Actor:
    def __init__(self, control: Any, laya: Any, text: TextNeed, *, decisions: DecisionLog,
                 ask: Callable[[str, list[str] | None], Awaitable[str]],
                 confirm: Callable[[str, str | None], Awaitable[bool]],
                 progress: Callable[[str, str | None], Awaitable[None]],
                 timings: Timings | None = None, app_name: Callable[[str | None], str] | None = None,
                 needle: Any = None, vision: Callable[[str, list[str]], Awaitable[int | None]] | None = None):
        self.control = control
        self.laya = laya
        self.text = text
        self.decisions = decisions
        self.ask = ask
        self.confirm = confirm
        self.progress = progress
        self.t = timings or Timings()
        self.app_name = app_name or (lambda b: (b or "unknown").rsplit(".", 1)[-1])
        self.history: list[str] = []
        self.needle = needle                  # models.needle.NeedleActor (None: Laya only, as before)
        self.vision = vision                  # (step, labels) -> index, Gemma looking at a screenshot
        self.stalls = 0

    @property
    def _laya_ready(self) -> bool:
        ready = getattr(self.laya, "ready", None)
        return bool(ready and ready.is_set())

    @property
    def _needle_ready(self) -> bool:
        ready = getattr(self.needle, "ready", None)
        return bool(ready and ready.is_set())

    # MARK: observe

    async def observe(self, app: str = "frontmost", menus: bool = True) -> tuple[Tree, list[Element]]:
        with self.t.stage("observe"):
            tree = await self.control.get_tree(app, max_depth=25, max_nodes=MAX_NODES if menus else 500,
                                               include_menus=menus)
        if os.environ.get("AUTM_CAPTURE") == "1":
            snapshot.capture(tree, data_dir() / "captures")     # raw material for benchmark fixtures
        return tree, snapshot.elements(tree)

    # MARK: run a plan

    async def run(self, task: str, steps: list[Step], tree: Tree | None = None) -> str:
        if not steps:
            raise ActorFailure("I'm not sure what to do here")
        app = tree.app if tree is not None else "frontmost"
        tree, els = await self.observe(app)
        for i, step in enumerate(steps):
            tree, els = await self.step(task, step, tree, els, index=i)
        return self._summary()

    async def step(self, task: str, step: Step, tree: Tree, els: list[Element], index: int = 0,
                   prefer: Element | None = None) -> tuple[Tree, list[Element]]:
        """One step: find the element (unless it's a bare key press), act, verify. Returns the new snapshot."""
        if step.verb == "key":
            await self.progress(f"Pressing {step.combo}", tree.app)
            combo = step.combo or "return"
            try:
                with self.t.stage(f"act{index}"):
                    await self.control.key(combo, app=tree.app, confirm=is_risky_combo(combo))
            except ControlError as err:
                if err.code == "denied":
                    raise ActorFailure("Okay, I didn't press it")
                raise
            self.history.append(f"pressed {step.combo}")
            await asyncio.sleep(SETTLE_S)
            return await self.observe(tree.app)

        # eyes: when the accessibility tree shows too little (web views, Electron, canvases), add what's
        # visibly on screen; when it shows plenty but nothing fits, look before giving up
        tree_ok = not eyes.thin(els)
        choices = els + (await self.look(tree.app) if not tree_ok else [])
        located = await self.locate(task, step, tree, choices, index=index, prefer=prefer, tree_ok=tree_ok)
        if located.element is None and len(choices) == len(els):
            # replan: a stall (or no match) means the screen we read doesn't have it; read more of it once
            if seen := await self.look(tree.app):
                located = await self.locate(task, step, tree, els + seen, index=index, prefer=prefer,
                                            tree_ok=tree_ok)
        if located.element is None and not tree_ok and self.vision is not None and choices:
            located = await self._by_vision(task, step, tree, choices)
        e = located.element
        if e is None:
            if located.how == "stall":
                raise ActorFailure(f"Nothing on screen fits “{step.describe()}”, so I stopped instead of guessing"[:110])
            raise ActorFailure(f"I couldn't find what to use to {step.describe()}"[:110])

        # risky steps are approved in the notch by Swift itself (voice or click); Swift also refuses
        # them unapproved on its own, so this can't be skipped by a bug here
        risky = (is_risky_label(e.label) or is_risky_label(step.describe())) and step.verb not in ("type", "focus", "select")

        if step.verb in ("check", "uncheck") and e.checked is not None and e.checked == (step.verb == "check"):
            self._outcome(located, "ok", note="already")
            self.history.append(f"{e.label} was already {'on' if e.checked else 'off'}")
            return tree, els

        before = els
        await self.progress(f"{STEP_VERB.get(step.verb, 'Clicking')} {e.label or e.kind}"[:40], tree.app)
        try:
            with self.t.stage(f"act{index}"):
                typed = await self._act(task, step, e, app=tree.app, confirm=risky)
        except ControlError as err:
            if err.code == "denied":
                self._outcome(located, "denied")
                raise ActorFailure("Okay, I left it as it was")
            raise
        await asyncio.sleep(SETTLE_S)
        tree, els = await self.observe(tree.app)
        ok = await self.verify(task, step, e, before, els, typed)
        self._outcome(located, "ok" if ok else "failed")
        if not ok:
            raise ActorFailure("That didn't seem to do anything, so I stopped")
        self.history.append(f"{step.verb} {e.label or e.kind}")
        return tree, els

    # MARK: locate

    async def locate(self, task: str, step: Step, tree: Tree, els: list[Element], index: int = 0,
                     prefer: Element | None = None, tree_ok: bool = True) -> Located:
        """Match + decide, logged. `prefer` (from a taught workflow) wins outright when it's on screen."""
        candidates = self._candidates(step, els)
        if prefer is not None:
            if e := self._find_preferred(prefer, candidates):
                id_ = self.decisions.decision(task=task, step=step.describe(), app=tree.app, options=[e], choice=e,
                                              how="workflow", confidence=1.0)
                return Located(e, "workflow", id_)
        if step.verb == "type" and not step.target:
            focused = next((e for e in candidates if e.focused and e.kind in ("field", "search")), None)
            if focused is not None:
                return Located(focused, "focused", None)
        if not candidates:
            return Located(None, "none", None)

        with self.t.stage(f"match{index}"):
            similarity = None
            if self._laya_ready and hasattr(self.laya, "embed"):
                similarity = cosine(await self.laya.embed(embed_texts(query_for(step), candidates)))
            ranking = rank_step(step, candidates, similarity)
        state = {"task": task, "step": step.describe(), "app": self.app_name(tree.app),
                 "done so far": "; ".join(self.history[-2:]) or "nothing yet"}
        if tree_ok and self._needle_ready and step.verb not in ("scroll",):
            got = await self._by_needle(task, step, tree, candidates, ranking, state, index)
            if got is not None:
                return got
        with self.t.stage(f"decide{index}"):
            choice = await decider.decide(step.describe(), candidates, ranking,
                                          yes_no=self.laya.yes_no if self._laya_ready else None,
                                          ask=self.ask, state=state)
        log.info("step %r -> %s via %s (%.2f) gap=%.2f top=%s", step.describe(),
                 choice.element.describe() if choice.element else None, choice.how, choice.confidence,
                 ranking.gap if len(ranking.scores) > 1 else 0.0,
                 [f"{candidates[i].label}:{s:.2f}" for i, s in zip(ranking.order[:3], ranking.scores[:3])])
        id_ = self.decisions.decision(task=task, step=step.describe(), app=tree.app, options=choice.options,
                                      choice=choice.element, how=choice.how, confidence=choice.confidence,
                                      scores=choice.scores, yes=choice.yes, snapshot=candidates)
        if choice.corrected:
            self.decisions.outcome(id_, "corrected", picked=choice.element)
        return Located(choice.element, choice.how, id_)

    async def _by_needle(self, task: str, step: Step, tree: Tree, candidates: list[Element], ranking,
                         state: dict, index: int) -> Located | None:
        """Needle on the shortlist. act -> that element; stall -> Located(None, "stall"); unsure -> None."""
        short = [candidates[i] for i in ranking.order[:NEEDLE_SHORTLIST]]
        with self.t.stage(f"needle{index}"):
            ns: NeedleStep = await self.needle.step(app=state["app"], task=task, step=step.describe(),
                                                    labels=[e.describe() for e in short], done=state["done so far"])
        log.info("needle %r -> %s %s (%.2f, %.0f ms)", step.describe(), ns.outcome,
                 short[ns.index].describe() if ns.index is not None else None, ns.confidence, ns.ms)
        if ns.outcome == "act" and ns.index is not None:
            e = short[ns.index]
            id_ = self.decisions.decision(task=task, step=step.describe(), app=tree.app, options=short, choice=e,
                                          how="needle", confidence=ns.confidence, snapshot=candidates)
            return Located(e, "needle", id_)
        if ns.outcome == "stall":
            self.stalls += 1
            self.decisions.decision(task=task, step=step.describe(), app=tree.app, options=short, choice=None,
                                    how="needle-stall", confidence=ns.confidence, snapshot=candidates)
            return Located(None, "stall", None)
        return None                      # unsure or engine error: the tree is ambiguous, Laya decides

    async def _by_vision(self, task: str, step: Step, tree: Tree, choices: list[Element]) -> Located:
        """The tree shows too little: Gemma looks at a screenshot and picks one of what's readable."""
        opts = choices[:20]
        with self.t.stage("vision"):
            try:
                i = await self.vision(step.describe(), [e.describe() for e in opts])
            except Exception:
                log.exception("vision pick failed")
                i = None
        if i is None or not 0 <= i < len(opts):
            return Located(None, "none", None)
        id_ = self.decisions.decision(task=task, step=step.describe(), app=tree.app, options=opts, choice=opts[i],
                                      how="gemma-vision", confidence=0.5)
        return Located(opts[i], "gemma-vision", id_)

    @staticmethod
    def _candidates(step: Step, els: list[Element]) -> list[Element]:
        if step.verb in ("type", "focus"):
            return [e for e in els if e.kind in ("field", "search")] or els
        if step.verb in ("check", "uncheck", "toggle"):
            return [e for e in els if e.kind in ("checkbox", "radio", "button", "menuitem")] or els
        return els

    @staticmethod
    def _find_preferred(want: Element, els: list[Element]) -> Element | None:
        """A taught element: same identifier, else same kind + label (+ context when it's ambiguous)."""
        if want.identifier:
            for e in els:
                if e.identifier == want.identifier:
                    return e
        same = [e for e in els if e.kind == want.kind and e.label and e.label.lower() == (want.label or "").lower()]
        if len(same) > 1 and want.context:
            same = [e for e in same if e.context == want.context] or same
        return same[0] if same else None

    # MARK: eyes

    async def look(self, app: str | None = None) -> list[Element]:
        """What's visibly on the front window (OCR), as clickable elements. [] without Screen Recording."""
        if not hasattr(self.control, "screen_text"):
            return []
        try:
            with self.t.stage("look"):
                st = await self.control.screen_text("window")
        except ControlError as err:
            log.info("eyes unavailable: %s", err)
            return []
        if app and st.app and st.app != app:
            return []                                  # another app came to the front
        seen = eyes.elements(st)
        log.info("eyes: %d lines on screen", len(seen))
        return seen

    # MARK: act

    async def _act(self, task: str, step: Step, e: Element, app: str | None = None,
                   confirm: bool = False) -> str | None:
        """Do the step on `e`; returns the text typed, if any. `app`: where typing must land."""
        if step.verb == "type":
            text = step.text
            if not text:
                if e.kind == "search" and not step.needs_text:
                    text = await self.text.query(task)
                else:
                    await self.progress("Writing", None)
                    text = await self.text.compose(task, e.describe())
            if not text:
                raise ActorFailure("I couldn't come up with anything to type")
            await self._click(e)
            if e.role in SINGLE_LINE and e.value:
                await self.control.key("cmd+a", app=app)      # replace what's there
            await self.control.type_text(text, app=app)
            return text
        if step.verb == "scroll":
            await self.control.scroll(dy=400, node_id=e.id)
            return None
        await self._click(e, confirm=confirm)   # Swift presses through AX when the element supports it
        return None

    async def _click(self, e: Element, confirm: bool = False) -> None:
        """An accessibility element by id; something seen on screen at its point."""
        if (p := eyes.point(e)) is not None:
            await self.control.click(x=p[0], y=p[1], confirm=confirm)
        else:
            await self.control.click(e.id, confirm=confirm)

    # MARK: verify

    async def verify(self, task: str, step: Step, e: Element, before: list[Element], after: list[Element],
                     typed: str | None) -> bool:
        changes = snapshot.diff(before, after)
        if any(changes.values()):
            return True
        if step.verb in ("select", "open", "focus") and e.kind in ("row", "cell", "field", "search", "tab"):
            return True                               # selection/focus often isn't reflected in the tree
        if not self._laya_ready:
            return True                               # nothing to ask; the stall check is the caller's
        state = {"task": task, "step": step.describe(), "used": e.describe(),
                 "screen now": ", ".join(x.label for x in after[:25] if x.label)}
        with self.t.stage("verify"):
            (p,) = await self.laya.yes_no(state, [prompts.laya_step_worked(step.describe())])
        log.info("verify %r: no visible change, laya says %.2f", step.describe(), p)
        return p >= 0.5

    def _outcome(self, located: Located, outcome: str, **extra: Any) -> None:
        if located.decision_id:
            self.decisions.outcome(located.decision_id, outcome, **extra)

    def _summary(self) -> str:
        if not self.history:
            return "Done"
        last = self.history[-1]
        return last[:1].upper() + last[1:]

    # MARK: forms

    async def fill_form(self, task: str, tree: Tree) -> str:
        els = snapshot.elements(tree)
        fields = {e.id: e.label for e in els if e.kind == "field" and e.enabled}
        if not fields:
            raise ActorFailure("I don't see a form to fill")
        by_id = {e.id: e for e in els}
        kinds = {fid: by_id[fid].kind for fid in fields}
        await self.progress("Reading the form", tree.app)
        with self.t.stage("form_plan"):
            values = await forms.fill(task, fields, kinds, yes_no=self.laya.yes_no if self._laya_ready else None)
        wants_prose = re.search(r"\b(saying|that says|telling|asking|with a (?:note|message|comment))\b", task, re.I)
        for fid in forms.writing_fields(fields, kinds):
            if fid not in values and wants_prose:
                values[fid] = await self.text.compose(task, by_id[fid].describe())
        if not values:
            raise ActorFailure("Your request doesn't say what to put in the form")
        for fid, value in values.items():
            e = by_id[fid]
            await self.progress(f"Filling {e.label[:30]}", tree.app)
            id_ = self.decisions.decision(task=task, step=f"fill {e.label} with {value}", app=tree.app, options=[e],
                                          choice=e, how="form", confidence=1.0)
            await self.control.click(fid)
            await self.control.key("cmd+a", app=tree.app)
            await self.control.type_text(value, app=tree.app)
            self.decisions.outcome(id_, "ok")
        n = len(values)
        return f"Filled {n} field{'s' if n != 1 else ''}"


def query_for(step: Step) -> str:
    return step.target or step.describe()


def candidates_for(step: Step, els: list[Element]) -> list[Element]:
    return Actor._candidates(step, els)


def rank_step(step: Step, candidates: list[Element], similarity=None):
    """The ranking the actor uses for one step (shared with the benchmark)."""
    return rank(query_for(step), candidates, kind=step.kind or _kind_for(step), similarity=similarity)


def _kind_for(step: Step) -> str | None:
    return {"type": "field", "focus": "field", "check": "checkbox", "uncheck": "checkbox",
            "select": "row", "press": "button", "open": "any", "expand": "any", "collapse": "any"}.get(step.verb)
