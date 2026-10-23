"""Autopilot: multi-step tasks on screen with vision and accessibility together.

"Book an Uber to the airport", "order a phone case on Amazon", "open YouTube, search lo-fi and play
it": more steps than a rule or a three-round plan can carry, across pages that change under you.

Each turn:
  observe  the frontmost app's accessibility tree (every usable element with its frame), on-device
           OCR when the tree shows too little (web views, Electron, canvases), and a screenshot of the
           main screen with a numbered box on everything usable (set-of-marks)
  decide   Clef (the decider) reads the numbered screenshot and the list and picks the box and the kind
           of action in one pass (~1-2 s): click box 7, type into box 3, scroll, Return, back, done.
           The writer only supplies words (what to type). When Clef isn't sure, or the step needs
           something it can't pick from the screen (a web address, an app, a question for you), the
           vision model (Settings › Models › Seeing; Gemma 4 by default) picks ONE action as JSON
  guard    clicks on Buy / Place order / Book / Pay / Send…, risky keys, Return after a message and
           typing anything that looks like a secret stop for your OK in the notch; the model never
           types passwords, card numbers or OTPs it wasn't given
  act      through Autm's own controls (every action passes SafetyGate in Swift) or, if you chose it,
           through computer-use-mcp (github.com/domdomegg/computer-use-mcp)
  check    did the screen change? The next turn is told. LoopGuard (loopguard.py) compares actions by
           what they touch, not box numbers: the same action again and again, or on the same screen,
           gets "do something different", then a stop with the reason
until the model says done (or fail), you say stop (⌥Esc), or a limit is hit (30 actions, 6 minutes).

Malformed replies small models give ("action": "click 64", "60", "click, mark:16") are read for what
they mean (normalize); a reply with no usable action is asked for once more, then reported as an error.
The Dock is part of every observation (its icons are pressed through accessibility, so it works when the
Dock is hidden too).

The notch shows a checklist of the steps as they happen (`task_steps`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

from .. import guard, prompts
from ..control import Control, ControlError
from ..models.writer import parse_json
from ..perception import eyes as seen
from ..perception import snapshot
from ..protocol import TaskStep, TaskSteps, TaskStepState
from . import mcp_client, rules
from .loopguard import LoopGuard, action_key, screen_key

log = logging.getLogger("autm.autopilot")

MAX_ACTIONS = 30
MAX_SECONDS = 360.0
MAX_MARKS = 90
DOCK_MARKS = 30              # of those, the Dock's icons
IMAGE_EDGE = 1280            # long edge of the screenshot the model sees
SETTLE_S = 0.9               # after an action, before looking again
SETTLE_OPEN_S = 2.2          # after opening a page or an app

# Clef's turn: what it may pick, and how sure it must be before its pick is used as is
CLEF_ACTIONS = ["click it", "type into it", "scroll down", "scroll up", "press Return", "go back",
                "open a website or an app", "wait for the page to load", "ask the user", "the goal is done",
                "it can't be done"]
CLEF_TARGET_FLOOR = 0.40     # the box
CLEF_ACTION_FLOOR = 0.45     # the kind of action
CLEF_DONE = 0.80             # P(the goal is done) that ends the run
CLEF_MAX_BOXES = 40          # more boxes than this: the ones closest to the goal, by the small encoder

# Final steps that spend money, book, order or send: always your OK (on top of the shared risk words).
FINAL = re.compile(
    r"\b(?:place (?:your |the )?order|order now|buy now|pay(?: now| securely)?|proceed to (?:pay|payment|buy|checkout)"
    r"|book(?: now| ride| tickets?| this)?|confirm(?: and pay| booking| order| ride| purchase| pickup)?|request (?:uber|ola|ride|\w+ ?go)"
    r"|reserve|complete (?:purchase|order|booking)|subscribe|donate|send|transfer|checkout|check out)\b", re.I)

# Goals Autopilot takes on directly (before the rest of the ladder): many steps on a website or in an app.
_GOAL_VERB = (r"(?:book|order|buy|purchase|reserve|rent|shop for|add .{1,60}? (?:to|in|into|on) (?:my |the )?(?:\w+ )?(?:cart|card|basket|bag|wishlist)"
              r"|(?:get|find|book|call) me (?:a |an )?(?:\w+ )?(?:cab|ride|taxi|uber|ola|rapido|auto|lyft)\b|call (?:a |an )?(?:cab|uber|ola|taxi|rapido|auto))")
_SITES = (r"amazon|flipkart|myntra|meesho|ajio|nykaa|uber|ola|rapido|swiggy|zomato|blinkit|zepto|instamart|bigbasket|"
          r"bookmyshow|makemytrip|goibibo|irctc|redbus|airbnb|booking\.com|cleartrip|ixigo|dominos|domino's|pizza hut|"
          r"zara|h&m|decathlon|croma|apple store|ebay|walmart|target|doordash|ubereats|uber eats|instacart|lyft|opentable")
_WANTS = re.compile(
    rf"^(?:(?:hey |ok |okay )?autm[,.]?\s+)?(?:please\s+|can you\s+|could you\s+|i want (?:you )?to\s+|i need (?:you )?to\s+|go\s+(?:and\s+)?)*"
    rf"(?:{_GOAL_VERB})\b"
    rf"|\b(?:on|from|in|using|via|with|through) (?:the )?(?:{_SITES})\b.*\b(?:order|buy|book|add|search|find|checkout|pay|track|cancel)\b"
    rf"|\b(?:order|buy|book|add|search|find|checkout|check out|track|cancel|get)\b.*\b(?:on|from|in|using|via|with|through|my) (?:the )?(?:{_SITES})\b",
    re.I)
_EXPLICIT = re.compile(r"^(?:autopilot|auto ?pilot|take over|do it yourself|drive the (?:mac|screen|computer))[,:.]?\s+(?P<goal>.+)$", re.I)
_MESSAGE = re.compile(r"\b(?:message|reply|chat|comment|post|tweet|compose|whatsapp|telegram|slack|discord|messages|"
                      r"messenger|signal|teams|mail|gmail|email)\b", re.I)


def wants(task: str) -> str | None:
    """The goal if this is a job for Autopilot ("book an uber to the airport", "autopilot: …"), else None."""
    t = task.strip()
    if m := _EXPLICIT.match(t):
        return m.group("goal").strip()
    if len(t.split()) < 4 and not re.search(rf"\b(?:{_SITES}|cab|ride|taxi|auto)\b", t, re.I):
        return None                                      # "buy milk", "order pizza": a to-do as likely as a purchase
    if _WANTS.search(t) and not re.search(r"\b(?:in order to|order of|sort|reorder|bookmark|facebook|notebook|"
                                          r"order (?:them|it|these|those) by|book (?:a |an |some )?(?:meeting|call|slot|time|event|focus)"
                                          r"|(?:in|from) (?:my |the )?(?:mail|email|gmail|inbox|notes|files?|folder|downloads))\b", t, re.I):
        return t
    return None


@dataclass
class Mark:
    n: int
    kind: str
    label: str
    frame: tuple[float, float, float, float]       # global screen points: x, y, w, h
    node_id: str | None = None                       # accessibility element; None for text read off the screen

    @property
    def center(self) -> tuple[float, float]:
        x, y, w, h = self.frame
        return x + w / 2, y + h / 2


@dataclass
class View:
    marks: list[Mark]
    app: str = ""
    title: str = ""
    image: str | None = None            # annotated screenshot for the model
    px_per_pt: float = 1.0              # its pixels per screen point
    origin: tuple[float, float] = (0.0, 0.0)
    size: tuple[float, float] = (0.0, 0.0)   # the screen in points
    fingerprint: bytes | None = None    # a tiny grey copy, to tell whether anything changed

    def mark(self, n: Any) -> Mark | None:
        try:
            i = int(n)
        except (TypeError, ValueError):
            return None
        return next((m for m in self.marks if m.n == i), None)

    def point(self, x: Any, y: Any) -> tuple[float, float] | None:
        """Screenshot pixels -> global screen points."""
        try:
            px, py = float(x), float(y)
        except (TypeError, ValueError):
            return None
        return self.origin[0] + px / self.px_per_pt, self.origin[1] + py / self.px_per_pt

    def label_at(self, pt: tuple[float, float]) -> str:
        """What sits under a point: the smallest box that holds it."""
        inside = [m for m in self.marks if m.frame[0] <= pt[0] <= m.frame[0] + m.frame[2]
                  and m.frame[1] <= pt[1] <= m.frame[1] + m.frame[3]]
        best = min(inside, key=lambda m: m.frame[2] * m.frame[3], default=None)
        return best.label if best else ""


def fit_image(im: Any, scale: float) -> tuple[Any, float]:
    """Shrink a screenshot to IMAGE_EDGE on its long side; `scale` (pixels per point) follows."""
    from PIL import Image

    if max(im.size) > IMAGE_EDGE:
        r = IMAGE_EDGE / max(im.size)
        im = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
        scale *= r
    return im, scale


def draw_marks(im: Any, marks: list[Mark], scale: float, origin: tuple[float, float]) -> None:
    """A numbered box on each mark, in place (set-of-marks). Also used by learn/vision_eval."""
    from PIL import ImageDraw, ImageFont

    draw = ImageDraw.Draw(im)
    try:
        font = ImageFont.load_default(size=13)
    except TypeError:                                    # Pillow < 10.1
        font = ImageFont.load_default()
    colors = [(255, 59, 48), (0, 122, 255), (52, 199, 89), (255, 149, 0), (175, 82, 222), (255, 45, 85)]
    for m in marks:
        c = colors[m.n % len(colors)]
        x, y, w, h = m.frame
        x0, y0 = (x - origin[0]) * scale, (y - origin[1]) * scale
        x1, y1 = x0 + w * scale, y0 + h * scale
        draw.rectangle([x0, y0, x1, y1], outline=c, width=2 if m.node_id else 1)
        tag = str(m.n)
        tw = draw.textlength(tag, font=font)
        ty = y0 - 15 if y0 >= 15 else y0
        draw.rectangle([x0, ty, x0 + tw + 5, ty + 15], fill=c)
        draw.text((x0 + 2.5, ty + 0.5), tag, fill=(255, 255, 255), font=font)


class Finished(Exception):
    def __init__(self, ok: bool, summary: str):
        super().__init__(summary)
        self.ok, self.summary = ok, summary


@dataclass
class Hooks:
    """What Autopilot borrows from the agent loop."""
    progress: Callable[[str], Awaitable[None]]
    confirm: Callable[[str, str | None], Awaitable[bool]]
    ask: Callable[[str], Awaitable[str]]
    steps: Callable[[TaskSteps], Awaitable[None]]
    find_app: Callable[[str], tuple[str, str] | None]
    app_name: Callable[[str | None], str]


@dataclass
class Turn:
    step: str
    did: str
    state: TaskStepState = TaskStepState.DONE


class Autopilot:
    def __init__(self, control: Control, seer: Any, writer: Any, hooks: Hooks, driver: str = "autm",
                 max_actions: int = MAX_ACTIONS, max_seconds: float = MAX_SECONDS, decider: Any = None):
        self.control, self.seer, self.writer, self.hooks = control, seer, writer, hooks
        self.decider = decider                   # Clef; None: the vision model decides every turn
        self.driver = driver if driver in ("autm", "mcp") else "autm"
        self.max_actions, self.max_seconds = max_actions, max_seconds
        self.turns: list[Turn] = []
        self.goal = ""
        self._folder = Path(tempfile.gettempdir()) / "autm-autopilot"
        self._mcp: mcp_client.McpClient | None = None
        self.vision_ok = True                    # the screenshot is allowed (Screen Recording)

    # MARK: run

    async def run(self, goal: str, done: list[str] | None = None) -> str:
        """Work toward `goal`; returns the model's summary or raises Finished(ok=False) / ControlError."""
        self.goal = goal
        self.turns = [Turn(d, d) for d in (done or [])]
        deadline = time.monotonic() + self.max_seconds
        if self.driver == "mcp":
            await self.hooks.progress("Starting computer-use-mcp")
            self._mcp = await mcp_client.computer()
        note, errors = "", 0
        loops = LoopGuard()
        view = await self.observe()
        try:
            for i in range(self.max_actions):
                if time.monotonic() > deadline:
                    raise Finished(False, "That took too long, so I stopped")
                await self._show(active="Looking at the screen")
                d = await self.decide(view, note)
                step = str(d.get("step") or self._describe(d, view))[:60]
                log.info("autopilot %d (%s): %s | %s", i + 1, d.pop("_by", "model"),
                         json.dumps({k: v for k, v in d.items() if k != "thought"},
                                                                     ensure_ascii=False)[:200], guard.redact(str(d.get("thought", "")))[:120])
                await self._show(active=step)
                await self.hooks.progress(step)
                key = self._action_key(d, view)
                screen = screen_key(view.fingerprint) or screen_key("\n".join(m.label for m in view.marks[:40]))
                try:
                    did = await self.perform(d, view)
                    errors = 0
                except ControlError as e:
                    if e.code in ("denied", "stopped"):
                        self.turns.append(Turn(step, f"{step}: you said no", TaskStepState.FAILED))
                        await self._show()
                        raise Finished(False, "Okay, I stopped before that")
                    if e.code == "permission_denied":
                        raise
                    errors += 1
                    did = f"{step} → failed: {e.message[:80]}"
                    if errors >= 4:
                        raise Finished(False, f"I kept failing at this: {e.message[:60]}")
                before = view.fingerprint
                await asyncio.sleep(SETTLE_OPEN_S if d.get("action") in ("open_url", "open_app") else SETTLE_S)
                view = await self.observe()
                changed = _changed(before, view.fingerprint)
                if "failed" not in did and d.get("action") not in ("wait", "ask"):
                    did += "" if changed else " → nothing visible changed"
                self.turns.append(Turn(step, did, TaskStepState.FAILED if "failed" in did else TaskStepState.DONE))
                note = ""
                verdict = loops.record(key, screen, step.lower(), progressive=d.get("action") == "scroll") if d.get("action") not in ("wait", "ask") else None
                if verdict is not None and verdict.kind == "abort":
                    log.info("autopilot loop: %s", verdict.reason)
                    raise Finished(False, verdict.reason)
                if verdict is not None and verdict.kind == "replan":
                    note = verdict.reason
                elif not changed and d.get("action") not in ("wait", "ask"):
                    note = "Your last action changed nothing. Do something different, or fail if it can't be done."
            raise Finished(False, "That needed more steps than I'm allowed, so I stopped")
        except Finished as f:
            await self._show(final=f)
            if f.ok:
                return f.summary
            raise
        finally:
            self._cleanup()

    # MARK: observe

    async def observe(self) -> View:
        tree = None
        try:
            tree = await self.control.get_tree("frontmost", max_depth=30, max_nodes=700)
        except ControlError as e:
            log.info("no tree: %s", e)
        frames: dict[str, list[float]] = {}
        title = ""

        def walk(ns):
            nonlocal title
            for n in ns:
                if n.frame and len(n.frame) == 4:
                    frames[n.id] = list(n.frame)
                if n.role == "AXWindow" and not title and n.title:
                    title = n.title
                walk(n.children)
        if tree:
            walk(tree.nodes)

        path, frame = None, None
        if self.vision_ok:
            try:
                path, frame = await self.control.screenshot_info("screen", 0.5)
            except ControlError as e:
                if e.code == "permission_denied" or "Screen Recording" in e.message:
                    self.vision_ok = False
                log.info("no screenshot: %s", e)
        sx, sy, sw, sh = frame if frame and len(frame) == 4 else (0.0, 0.0, 1e5, 1e5)

        marks: list[Mark] = []
        keys: set[tuple] = set()
        for e in snapshot.elements(tree) if tree else []:
            f = frames.get(e.id)
            if e.kind == "menuitem" or not f or f[2] < 4 or f[3] < 4:
                continue
            if f[0] + f[2] < sx or f[1] + f[3] < sy or f[0] > sx + sw or f[1] > sy + sh:
                continue                                   # off this screen
            if f[2] * f[3] > 0.5 * sw * sh:
                continue                                   # a whole pane, not a thing to use
            if not e.label and e.kind not in ("field", "search"):
                continue
            k = (e.kind, e.label, round(f[0] / 6), round(f[1] / 6))
            if k in keys:
                continue
            keys.add(k)
            marks.append(Mark(0, e.kind, e.label or ("search field" if e.kind == "search" else "text field"),
                              (f[0], f[1], f[2], f[3]), e.id))

        if self.vision_ok and len(marks) < 25:              # the tree shows too little: read the screen too
            try:
                st = await self.control.screen_text("screen")
                for it in sorted(st.items, key=lambda i: (round(i.y / 8), i.x)):
                    label = re.sub(r"\s+", " ", it.text).strip()
                    cx, cy = it.x + it.w / 2, it.y + it.h / 2
                    if len(label) < 2 or (it.confidence or 1) < seen.MIN_CONFIDENCE:
                        continue
                    if any(m.frame[0] <= cx <= m.frame[0] + m.frame[2] and m.frame[1] <= cy <= m.frame[1] + m.frame[3]
                           for m in marks):
                        continue                           # already a box there
                    marks.append(Mark(0, "text", label[:80], (it.x, it.y, it.w, it.h)))
            except ControlError as e:
                log.info("no OCR: %s", e)

        marks.sort(key=lambda m: (round(m.frame[1] / 14), m.frame[0]))
        marks = marks[:MAX_MARKS - DOCK_MARKS] + await self._dock_marks()
        for i, m in enumerate(marks, 1):
            m.n = i
        view = View(marks, app=tree.app if tree else "", title=title, origin=(sx, sy), size=(sw, sh))
        if path and frame:
            try:
                view.image, view.px_per_pt, view.fingerprint = await asyncio.to_thread(self._annotate, path, view)
            except Exception as e:
                log.warning("couldn't mark the screenshot: %s", e)
        return view

    async def _dock_marks(self) -> list[Mark]:
        """The Dock's icons (apps, folders, the Bin), pressed through accessibility: hidden Dock or not."""
        try:
            tree = await self.control.get_tree("com.apple.dock", max_depth=4, max_nodes=120)
        except ControlError as e:
            log.info("no Dock: %s", e)
            return []
        frames: dict[str, list[float]] = {}

        def walk(ns):
            for n in ns:
                if n.frame and len(n.frame) == 4:
                    frames[n.id] = list(n.frame)
                walk(n.children)
        walk(tree.nodes)
        out = []
        for e in snapshot.elements(tree):
            if e.kind == "button" and e.label:
                f = frames.get(e.id) or [0.0, 0.0, 1.0, 1.0]
                out.append(Mark(0, "dock", f"{e.label} (Dock)", (f[0], f[1], f[2], f[3]), e.id))
        return out[:DOCK_MARKS]

    @staticmethod
    def _action_key(d: dict, view: View) -> str:
        """What an action does, independent of box numbers (they're renumbered every turn)."""
        a = str(d.get("action") or "")
        m = view.mark(d.get("mark"))
        target = m.label if m else (d.get("url") or d.get("keys") or d.get("key") or d.get("name")
                                    or (f"{d.get('x')},{d.get('y')}" if d.get("x") is not None else ""))
        return action_key(a, str(target), str(d.get("text") or d.get("direction") or ""))

    def _annotate(self, path: str, view: View) -> tuple[str, float, bytes]:
        """Numbered boxes on the screenshot (set-of-marks); returns the JPEG, pixels per point, fingerprint."""
        from PIL import Image

        im = Image.open(path).convert("RGB")
        im, scale = fit_image(im, im.width / view.size[0])
        fingerprint = im.convert("L").resize((64, 40)).tobytes()
        draw_marks(im, view.marks, scale, view.origin)
        guard.private_dir(self._folder)
        out = self._folder / f"turn-{time.time_ns()}.jpg"
        im.save(out, "JPEG", quality=80)
        Path(path).unlink(missing_ok=True)
        return str(out), scale, fingerprint

    def _cleanup(self) -> None:
        for p in self._folder.glob("turn-*.jpg") if self._folder.is_dir() else []:
            p.unlink(missing_ok=True)

    # MARK: decide

    async def decide(self, view: View, note: str) -> dict:
        if (d := await self._clef(view, note)) is not None:
            return d
        return await self._model_decide(view, note)

    async def _clef(self, view: View, note: str) -> dict | None:
        """Clef picks the box and the kind of action from the screenshot and the list. None hands the turn
        to the vision model: Clef unsure, no boxes, or a step it can't pick from the screen."""
        if self.decider is None or not view.marks or not getattr(self.decider, "ready", None) \
                or not self.decider.ready.is_set():
            return None
        boxes = await self._shortlist(view.marks)
        state = {"goal": self.goal,
                 "app": self.hooks.app_name(view.app).title() if view.app else "nothing",
                 "window": guard.redact(view.title)[:80],
                 "done so far": [t.did for t in self.turns[-8:]] or "nothing yet"}
        if note:
            state["note"] = note
        try:
            s = await self.decider.step(state, [f"[{m.n}] {m.kind} “{guard.redact(m.label)[:70]}”" for m in boxes],
                                        [view.image] if view.image and self.vision_ok else None, actions=CLEF_ACTIONS)
        except Exception as e:                           # Clef failed to load or run: the model carries on
            log.warning("clef step failed (%s: %s)", type(e).__name__, str(e)[:120])
            return None
        log.info("clef: box %s (%.2f) %s (%.2f) done %.2f", None if s.target is None else boxes[s.target].n,
                 s.target_confidence, s.action, s.action_confidence, s.done)
        if s.done >= CLEF_DONE or (s.action == "the goal is done" and s.action_confidence >= CLEF_ACTION_FLOOR):
            return {"action": "done", "summary": "Done", "_by": "clef"}
        if s.action_confidence < CLEF_ACTION_FLOOR:
            log.info("clef hands over: unsure what to do (%.2f)", s.action_confidence)
            return None
        mark = boxes[s.target] if s.target is not None and s.target_confidence >= CLEF_TARGET_FLOOR else None
        a = s.action
        if a == "type into it" and mark is not None and mark.kind not in ("field", "search"):
            # Clef's favourite answer, often on a button or a link (18 of 46 turns on 18 Oct, all handed
            # back): type into the page's text box if there is one, else click what it pointed at
            box = next((m for m in boxes if m.kind == "search"), None) or next((m for m in boxes if m.kind == "field"), None)
            if box is None:
                return {"action": "click", "mark": mark.n, "_by": "clef"}
            log.info("clef: typing into [%s] instead of the %s it pointed at", box.n, mark.kind)
            mark = box
        if a == "click it" and mark:
            return {"action": "click", "mark": mark.n, "_by": "clef"}
        if a == "type into it" and mark and mark.kind in ("field", "search"):
            text = await self._words(mark, view)
            if not text:
                return None
            enter = mark.kind == "search" or "search" in mark.label.lower()
            return {"action": "type", "mark": mark.n, "text": text, "enter": enter, "_by": "clef"}
        if a in ("scroll down", "scroll up"):
            return {"action": "scroll", "direction": a.split()[1], **({"mark": mark.n} if mark else {}), "_by": "clef"}
        if a == "press Return":
            return {"action": "key", "keys": "return", "_by": "clef"}
        if a == "go back":
            return {"action": "key", "keys": "cmd+[", "_by": "clef"}
        if a == "wait for the page to load":
            return {"action": "wait", "seconds": 2, "_by": "clef"}
        log.info("clef hands over: %s%s", a, "" if mark else " with no box sure enough")
        return None                                      # open, ask, can't be done, or no box: the model's call

    async def _shortlist(self, marks: list[Mark]) -> list[Mark]:
        """At most CLEF_MAX_BOXES, in screen order: every text field, then the boxes closest to the goal."""
        if len(marks) <= CLEF_MAX_BOXES or getattr(self.decider, "embedder", None) is None:
            return marks[:CLEF_MAX_BOXES * 2]
        try:
            import numpy as np
            v = await self.decider.embed([self.goal] + [m.label for m in marks])
            score = v[1:] @ v[0]
        except Exception as e:
            log.info("no shortlist (%s); first boxes only", e)
            return marks[:CLEF_MAX_BOXES]
        keep = {i for i, m in enumerate(marks) if m.kind in ("field", "search")}
        for i in np.argsort(-score):
            if len(keep) >= CLEF_MAX_BOXES:
                break
            keep.add(int(i))
        return [m for i, m in enumerate(marks) if i in keep]

    async def _words(self, mark: Mark, view: View) -> str:
        """What to type into a field: the writer's words, nothing else."""
        history = "; ".join(t.did for t in self.turns[-6:]) or "nothing yet"
        prompt = prompts.autopilot_words(self.goal, mark.label, self.hooks.app_name(view.app) if view.app else "", history)
        try:
            g = await self.writer.generate("autopilot_words", prompt, 60)
        except Exception as e:
            log.info("writer failed on the words to type: %s", e)
            return ""
        text = str(getattr(g, "text", g) or "").strip().strip('"“”').splitlines()[0:1]
        return text[0].strip()[:200] if text else ""

    async def _model_decide(self, view: View, note: str) -> dict:
        listing = "\n".join(f"[{m.n}] {m.kind} “{guard.redact(m.label)[:70]}”" for m in view.marks) or "(nothing readable)"
        app = self.hooks.app_name(view.app).title() if view.app else "nothing"
        context = (f"In front: {app}" + (f" — {guard.redact(view.title)[:80]}" if view.title else "")
                   + (f". Screenshot: {round(view.size[0] * view.px_per_pt)}×{round(view.size[1] * view.px_per_pt)} px"
                      if view.image else ". No screenshot this turn: use the list")
                   + f". Today is {time.strftime('%A %d %B %Y, %H:%M')}.")
        history = "\n".join(f"{i}. {t.did}" for i, t in enumerate(self.turns[-12:], max(1, len(self.turns) - 11)))
        text = prompts.autopilot(self.goal, context, listing, history, note)
        for attempt in range(2):
            raw = await self._ask_model(view, text if attempt == 0 else
                                        text + "\nReply with the JSON object only, \"action\" first, thought under 15 words.")
            try:
                d = parse_json(raw)
            except ValueError:
                d = salvage(raw)                       # cut off mid-"thought" by the token limit
                if not d:
                    log.info("autopilot reply wasn't JSON: %r", raw[:200])
                    continue
                log.info("autopilot reply was cut off; read the action from it: %s", d)
            if isinstance(d, dict) and isinstance(d.get("action"), dict):    # small models nest it: {"action": {...}}
                d = {**d, **d["action"]}
            if isinstance(d, dict) and (d := normalize(d)) and d.get("action"):
                return d
        raise Finished(False, "I couldn't work out the next step")

    async def _ask_model(self, view: View, text: str) -> str:
        if view.image and self.seer is not None and hasattr(self.seer, "see") and self.vision_ok:
            if not getattr(self.seer, "loaded", True):
                await self.hooks.progress("Getting my eyes ready…")
            try:
                return await self.seer.see(view.image, prompts.AUTOPILOT_RULES, text, max_tokens=420)
            except Exception as e:                       # the vision model won't load: carry on with the list
                log.warning("eyes failed (%s: %s); Autopilot goes on without them", type(e).__name__, str(e)[:120])
                self.vision_ok = False
        g = await self.writer.generate("autopilot", f"{prompts.AUTOPILOT_RULES}\n\n{text}", 420)
        return g.text

    # MARK: act

    async def perform(self, d: dict, view: View) -> str:
        a = d["action"]
        mark = view.mark(d.get("mark"))
        if a in ("click", "double_click", "right_click", "left_click", "tap"):
            pt = mark.center if mark else view.point(d.get("x"), d.get("y"))
            if pt is None:
                return f"{a} → failed: no box {d.get('mark')} and no x, y"
            label = mark.label if mark else view.label_at(pt)
            count, button = (2, "left") if a == "double_click" else (1, "right" if a == "right_click" else "left")
            await self._click(pt, mark, label, count, button, view)
            what = f"box {mark.n} “{label[:40]}”" if mark else f"({round(float(d['x']))}, {round(float(d['y']))})" + \
                (f" “{label[:40]}”" if label else "")
            return f"{'double-clicked' if count == 2 else 'right-clicked' if button == 'right' else 'clicked'} {what}"

        if a == "type":
            text = str(d.get("text") or "")
            if not text:
                return "type → failed: no text"
            if guard.looks_secret(text) and text.lower() not in self.goal.lower():
                raise Finished(False, "That needs a password or a code only you should type, so I stopped there")
            if mark:
                await self._click(mark.center, mark, mark.label, 1, "left", view)
                await asyncio.sleep(0.25)
            await self._type(text, view)
            did = f"typed “{text[:40]}”" + (f" into box {mark.n} “{mark.label[:30]}”" if mark else "")
            if d.get("enter") in (True, "true", "yes", 1):
                where = f"{mark.label if mark else ''} {self.hooks.app_name(view.app)} {view.title}"
                if _MESSAGE.search(where) and not await self.hooks.confirm(f"Send “{text[:50]}”?", f"in {self.hooks.app_name(view.app).title()}"):
                    raise ControlError("denied", "you said no")
                await self._key("return", view, confirmed=bool(_MESSAGE.search(where)))
                did += " and pressed Return"
            return did

        if a in ("key", "keys", "press", "hotkey"):
            combo = _combo(str(d.get("keys") or d.get("key") or d.get("text") or ""))
            if not combo:
                return "key → failed: which keys?"
            await self._key(combo, view)
            return f"pressed {combo}"

        if a == "scroll":
            direction = str(d.get("direction") or "down").lower()
            sign = -1 if direction in ("up", "left") else 1
            amount = max(200.0, view.size[1] * 0.55) if view.size[1] < 1e4 else 500.0
            pt = mark.center if mark else (view.origin[0] + view.size[0] / 2, view.origin[1] + view.size[1] / 2) \
                if view.size[0] < 1e4 else None
            await self._scroll(sign * amount, direction in ("left", "right"), mark, pt)
            return f"scrolled {direction}" + (f" in box {mark.n}" if mark else "")

        if a == "open_url":
            url = re.sub(r"\s+", "+", str(d.get("url") or "").strip())      # "?k=phone case" from a goal
            if not re.match(r"^https?://", url):
                url = "https://" + url.lstrip("/")
            host = urlparse(url).hostname or ""
            if not host or " " in url:
                return "open_url → failed: not a web address"
            await self._open_url(url)
            return f"opened {host}{urlparse(url).path[:30]}" + (f" ({urlparse(url).query[:40]})" if urlparse(url).query else "")

        if a == "open_app":
            name = str(d.get("name") or d.get("app") or "")
            found = self.hooks.find_app(name)
            if not found:
                return f"open_app → failed: no app called {name[:30]}"
            await self.control.launch(found[1])
            return f"opened {found[0].title()}"

        if a == "wait":
            secs = min(max(float(d.get("seconds") or 2), 0.5), 6)
            await asyncio.sleep(secs)
            return f"waited {secs:.0f}s"

        if a == "ask":
            q = str(d.get("question") or "What should I do next?")
            answer = await self.hooks.ask(q[:80])
            if not answer:
                raise Finished(False, "Okay, I stopped")
            return f"asked “{q[:50]}”, you said “{answer[:60]}”"

        if a == "done":
            raise Finished(True, str(d.get("summary") or "Done")[:200])
        if a in ("fail", "stop", "give_up"):
            raise Finished(False, str(d.get("reason") or "I couldn't do that")[:200])
        return f"{a} → failed: not an action I know"

    def _risky(self, label: str) -> bool:
        return bool(label) and (rules.is_risky_label(label) or bool(FINAL.search(label)))

    async def _click(self, pt: tuple[float, float], mark: Mark | None, label: str, count: int, button: str, view: View) -> None:
        risky = self._risky(label)
        if self.driver == "mcp":
            if risky and not await self.hooks.confirm(f"Click “{label[:40]}”?", self._where(view)):
                raise ControlError("denied", "you said no")
            action = {1: {"left": "left_click", "right": "right_click"}[button], 2: "double_click"}[count]
            await self._call_mcp(action, pt, view)
            return
        if mark and mark.node_id and count == 1 and button == "left":
            await self.control.click(node_id=mark.node_id, confirm=risky)
        else:
            await self.control.click(x=pt[0], y=pt[1], count=count, button=button, confirm=risky)

    async def _type(self, text: str, view: View) -> None:
        if self.driver == "mcp":
            await self._mcp_call({"action": "type", "text": text})
        else:
            await self.control.type_text(text, app=view.app or None)

    async def _key(self, combo: str, view: View, confirmed: bool = False) -> None:
        risky = rules.is_risky_combo(combo)
        if self.driver == "mcp":
            if risky and not confirmed and not await self.hooks.confirm(f"Press {combo}?", self._where(view)):
                raise ControlError("denied", "you said no")
            await self._mcp_call({"action": "key", "text": combo})
        else:
            await self.control.key(combo, app=view.app or None, confirm=risky and not confirmed)

    async def _scroll(self, amount: float, sideways: bool, mark: Mark | None, pt: tuple[float, float] | None) -> None:
        if self.driver == "mcp":
            if pt is None:
                raise ControlError("invalid_args", "no place to scroll")
            direction = ("right" if amount > 0 else "left") if sideways else ("down" if amount > 0 else "up")
            await self._call_mcp("scroll", pt, None, text=f"{direction}:{int(abs(amount))}")
            return
        dx, dy = (amount, 0.0) if sideways else (0.0, amount)
        if mark and mark.node_id:
            await self.control.scroll(dy=dy, dx=dx, node_id=mark.node_id)
        elif pt:
            await self.control.scroll(dy=dy, dx=dx, x=pt[0], y=pt[1])
        else:
            await self.control.scroll(dy=dy, dx=dx)

    async def _open_url(self, url: str) -> None:
        from ..tools.domains import web
        named = re.search(r"\b(?:in|on|using|with) (safari|chrome|arc|dia|brave|edge|firefox|zen|vivaldi|opera)\b", self.goal, re.I)
        browser = await web._browser(named.group(1) if named else None)
        try:
            await web._open(url, browser)
        except Exception as e:
            raise ControlError("app_not_found", f"couldn't open {urlparse(url).hostname}: {e}")

    async def _call_mcp(self, action: str, pt: tuple[float, float], view: View | None, text: str | None = None) -> None:
        """A point (global screen points) in computer-use-mcp's own coordinate space."""
        w, h = self._screen_size(view)
        s = mcp_client.api_scale(w, h)
        args: dict[str, Any] = {"action": action, "coordinate": [round(pt[0] * s), round(pt[1] * s)]}
        if text:
            args["text"] = text
        await self._mcp_call(args)

    def _screen_size(self, view: View | None) -> tuple[float, float]:
        if view and view.size[0] < 1e4:
            return view.size
        try:
            from AppKit import NSScreen                      # pyobjc, when present
            f = NSScreen.mainScreen().frame()
            return float(f.size.width), float(f.size.height)
        except Exception:
            return 1512.0, 982.0

    async def _mcp_call(self, args: dict) -> None:
        if self._mcp is None or not self._mcp.alive:
            self._mcp = await mcp_client.computer()
        try:
            await self._mcp.call("computer", args)
        except mcp_client.McpError as e:
            raise ControlError("failed", str(e)[:120])

    def _where(self, view: View) -> str | None:
        return f"in {self.hooks.app_name(view.app).title()}" if view.app else None

    # MARK: the notch's checklist

    async def _show(self, active: str | None = None, final: Finished | None = None) -> None:
        steps = [TaskStep(text=t.step[:60], state=t.state) for t in self.turns[-6:]]
        if final is not None:
            if not final.ok:
                steps.append(TaskStep(text=final.summary[:60], state=TaskStepState.FAILED))
        elif active:
            steps.append(TaskStep(text=active[:60], state=TaskStepState.ACTIVE))
        try:
            await self.hooks.steps(TaskSteps(steps=steps, goal=self.goal[:80]))
        except Exception:
            pass

    @staticmethod
    def _describe(d: dict, view: View) -> str:
        a = d.get("action", "")
        if m := view.mark(d.get("mark")):
            return f"{'Type into' if a == 'type' else 'Click'} {m.label[:40]}"
        return {"open_url": f"Open {urlparse(str(d.get('url', ''))).hostname or 'the page'}", "type": "Type",
                "key": f"Press {d.get('keys', '')}", "scroll": "Scroll", "wait": "Wait for it to load",
                "ask": "Ask you", "done": "Done", "fail": "Stop"}.get(a, a.replace("_", " ").capitalize())


ACTIONS = {"click", "double_click", "right_click", "left_click", "tap", "type", "key", "keys", "press", "hotkey",
           "scroll", "open_url", "open_app", "wait", "ask", "done", "fail", "stop", "give_up"}
_NUM = re.compile(r"\b(?:box|mark|#)?\s*:?\s*(\d{1,3})\b")


_FIELD = re.compile(r'"(action|step|mark|url|text|keys|key|direction|name|summary|reason|x|y)"\s*:\s*'
                    r'("(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?|true|false)')


def salvage(raw: str) -> dict:
    """The fields of a reply that was cut off before its closing brace (the model's long "thought" ran
    into the token limit). Only complete "key": value pairs count; no action, nothing."""
    d: dict = {}
    for k, v in _FIELD.findall(raw):
        try:
            d.setdefault(k, json.loads(v))
        except ValueError:
            continue
    return d if d.get("action") else {}


def normalize(d: dict) -> dict:
    """Read a small model's malformed action for what it means: "click 64", "64", "click, mark:16",
    "click box 22", {"action": "click"} with the box only in "step" ("click box 60"). An action that's
    still unknown is left as is (perform() reports it as an error the next turn sees)."""
    d = dict(d)
    raw = str(d.get("action") or "").strip().lower()
    if not raw:
        return d
    verb = re.match(r"[a-z_]+", raw)
    if raw.isdigit():                                       # "60": a box number alone means a click on it
        d["action"], d["mark"] = "click", int(raw)
        return d
    if verb and verb.group() in ACTIONS:
        d["action"] = verb.group()
        rest = raw[verb.end():]
        if d["action"] in ("click", "double_click", "right_click", "left_click", "tap", "type") and d.get("mark") in (None, ""):
            if m := _NUM.search(rest) or _NUM.search(str(d.get("step") or "")):
                d["mark"] = int(m.group(1))
        if isinstance(d.get("mark"), str) and d["mark"].strip().isdigit():
            d["mark"] = int(d["mark"].strip())
        return d
    d["action"] = raw
    return d


def _combo(keys: str) -> str:
    """"Cmd+L", "command-l", "⌘L", "Enter" -> "cmd+l", "return"."""
    k = keys.strip().lower().replace(" ", "")
    for a, b in (("⌘", "cmd+"), ("⇧", "shift+"), ("⌥", "alt+"), ("⌃", "ctrl+"), ("command", "cmd"), ("option", "alt"),
                 ("control", "ctrl"), ("enter", "return"), ("esc+", "escape+"), ("pagedown", "page_down"),
                 ("pageup", "page_up"), ("backspace", "delete")):
        k = k.replace(a, b)
    if k == "esc":
        k = "escape"
    k = re.sub(r"[-+]+", "+", k).strip("+")
    return k


def _changed(before: bytes | None, after: bytes | None, threshold: float = 1.5) -> bool:
    """Mean grey-level difference of two tiny copies of the screen; no screenshot counts as changed."""
    if not before or not after or len(before) != len(after):
        return True
    return sum(abs(a - b) for a, b in zip(before, after)) / len(before) > threshold
