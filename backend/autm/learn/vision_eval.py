"""Small vision models against Clef, on your own screens: `python -m autm.learn.vision_eval {check,label,run}`.

Data comes from "learn this" demonstrations recorded with AUTM_KEEP_FRAMES=1. The recorder takes each
screenshot just after a step (Recorder.swift), so step i's screenshot is the screen right before step
i+1, and step i+1's `before` snapshot is that same moment's accessibility tree; its `element` is what
you clicked. Each such click becomes a frame: <data>/vision/frames/<id>/screen.png + frame.json + the
tree. `label` asks you what you'd have said for each one.

Tasks, the same data for every model:
  ground   instruction -> a click point. hit: inside the clicked element. snapped: Autopilot's rule
           (the smallest element holding the point, View.label_at) lands on it.
  boxes    the screenshot with Autopilot's numbered boxes -> a box; over every box, and after
           Autopilot's 40-box cut (autopilot._shortlist), which keeps the boxes sharing the goal's words.
  tools    held-out phrasings (benchmark.heldout_requests) -> a tool or none; over select.shortlist's
           12 tools, and over every tool.
Plus load time, p50 / p95 per call and peak memory. Dev only: nothing here runs inside the app.

Model cards weren't readable when this was written, so each model's coordinate space and prompts are
settings (`--coords name=pixels|norm1000|norm1`, `--prompt name:task=@file`); `check` loads each model
and shows a raw grounding answer to confirm them before a full run.
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import json
import logging
import os
import random
import re
import shutil
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .. import guard
from ..actor.log import data_dir

log = logging.getLogger("autm.vision_eval")

ENV = "AUTM_KEEP_FRAMES"
ASPECT_TOLERANCE = 0.03      # a window frame matches a screenshot when their shapes agree this well
SNAP_DISTANCE = 30.0         # points: a click outside every box still counts as its nearest one this close
TOOL_SHORTLIST = 12          # what tools/select.py offers Clef


def enabled() -> bool:
    """Keep labeled frames from "learn this" (off unless AUTM_KEEP_FRAMES=1)."""
    return os.environ.get(ENV) == "1"


def frames_dir() -> Path:
    return data_dir() / "vision" / "frames"


# MARK: keeping frames

def _center(f: list[float]) -> tuple[float, float]:
    return f[0] + f[2] / 2, f[1] + f[3] / 2


def _inside(pt: tuple[float, float], f: list[float] | tuple[float, ...]) -> bool:
    return f[0] <= pt[0] <= f[0] + f[2] and f[1] <= pt[1] <= f[1] + f[3]


def _window_for(nodes: list[Any], target: list[float], size: tuple[int, int]) -> list[float] | None:
    """The window the screenshot shows: an AXWindow holding the click whose shape matches the image."""
    ratio = size[0] / size[1] if size[1] else 0
    windows = [n.frame for n in nodes if n.role == "AXWindow" and n.frame and len(n.frame) == 4
               and n.frame[2] > 0 and n.frame[3] > 0]
    for f in sorted(windows, key=lambda f: (not _inside(_center(target), f), f[2] * f[3])):
        if ratio and abs(f[2] / f[3] - ratio) / ratio <= ASPECT_TOLERANCE:
            return list(f)
    return None


def _node(n: Any) -> dict:
    """A tree node as kept on disk: labels redacted, field contents dropped."""
    d = n.model_dump(mode="json", exclude_none=True)
    d.pop("value", None)
    d["children"] = []
    for k in ("title", "label", "context"):
        if d.get(k):
            d[k] = guard.redact(d[k])
    return d


def keep_frames(rec: Any, root: Path | None = None) -> int:
    """Copy each recorded click, with the screen just before it, into <data>/vision/frames. Returns how
    many were kept (clicks without a usable screenshot or window are skipped)."""
    from PIL import Image

    from ..protocol import RecordedKind

    root = root or frames_dir()
    kept = 0
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for i in range(1, len(rec.steps)):
        step, prev = rec.steps[i], rec.steps[i - 1]
        el = step.element
        if step.kind != RecordedKind.CLICK or el is None or not el.frame or len(el.frame) != 4 \
                or el.frame[2] <= 0 or el.frame[3] <= 0:
            continue
        shot = Path(prev.screenshot) if prev.screenshot else None
        if shot is None or not shot.is_file():
            continue
        with Image.open(shot) as im:
            size = im.size
        window = _window_for(step.before or [], list(el.frame), size)
        if window is None:
            log.info("frame %d: no window matches the screenshot; skipped", i)
            continue
        guard.private_dir(root)
        folder = guard.private_dir(root / f"{stamp}-{i:02d}")
        shutil.copyfile(shot, folder / "screen.png")
        (folder / "nodes.json").write_text(json.dumps([_node(n) for n in step.before or []]))
        meta = {"app": step.app, "instruction": None, "window": window, "source": "teach",
                "target": {"kind": el.kind or "", "role": el.role, "frame": list(el.frame),
                           "label": guard.redact(el.label or el.title or "")}}
        (folder / "frame.json").write_text(json.dumps(meta, indent=1))
        for p in folder.iterdir():
            p.chmod(0o600)
        kept += 1
    return kept


# MARK: frames

@dataclass
class Frame:
    folder: Path
    app: str
    instruction: str | None
    window: list[float]
    target: dict

    @property
    def id(self) -> str:
        return self.folder.name

    @property
    def screen(self) -> Path:
        return self.folder / "screen.png"

    def nodes(self) -> list[Any]:
        from ..protocol import AXNode
        return [AXNode.model_validate(d) for d in json.loads((self.folder / "nodes.json").read_text())]

    def save(self) -> None:
        meta = json.loads((self.folder / "frame.json").read_text())
        meta["instruction"] = self.instruction
        (self.folder / "frame.json").write_text(json.dumps(meta, indent=1))


def load_frames(root: Path | None = None, labeled_only: bool = True) -> list[Frame]:
    root = root or frames_dir()
    out = []
    for meta_path in sorted(root.glob("*/frame.json")) if root.is_dir() else []:
        m = json.loads(meta_path.read_text())
        f = Frame(meta_path.parent, m.get("app", ""), m.get("instruction"), m["window"], m["target"])
        if f.instruction or not labeled_only:
            out.append(f)
    return out


def marks_for(frame: Frame) -> tuple[list[Any], int, bool]:
    """Autopilot's numbered boxes for this screen (same rules as Autopilot.observe), the target's box
    number, and whether the tree held the target itself (else it was added so it can be picked)."""
    from ..agent.autopilot import Mark
    from ..perception import snapshot

    sx, sy, sw, sh = frame.window
    tf = frame.target["frame"]
    nodes = frame.nodes()
    frames = {n.id: list(n.frame) for n in nodes if n.frame and len(n.frame) == 4}
    marks: list[Mark] = []
    keys: set[tuple] = set()
    for e in snapshot.elements(nodes):
        f = frames.get(e.id)
        if e.kind == "menuitem" or not f or f[2] < 4 or f[3] < 4:
            continue
        if f[0] + f[2] < sx or f[1] + f[3] < sy or f[0] > sx + sw or f[1] > sy + sh:
            continue
        if f[2] * f[3] > 0.5 * sw * sh:
            continue
        if not e.label and e.kind not in ("field", "search"):
            continue
        k = (e.kind, e.label, round(f[0] / 6), round(f[1] / 6))
        if k in keys:
            continue
        keys.add(k)
        marks.append(Mark(0, e.kind, e.label or ("search field" if e.kind == "search" else "text field"),
                          (f[0], f[1], f[2], f[3]), e.id))
    target = max(marks, key=lambda m: _iou(m.frame, tf), default=None)
    in_tree = target is not None and _iou(target.frame, tf) >= 0.6
    if not in_tree:
        target = Mark(0, frame.target.get("kind") or "button", frame.target.get("label") or "", tuple(tf), "target")
        marks.append(target)
    marks.sort(key=lambda m: (round(m.frame[1] / 14), m.frame[0]))
    for n, m in enumerate(marks, 1):
        m.n = n
    return marks, target.n, in_tree


def _iou(a: tuple | list, b: tuple | list) -> float:
    ax0, ay0, ax1, ay1 = a[0], a[1], a[0] + a[2], a[1] + a[3]
    bx0, by0, bx1, by1 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0.0, min(ax1, bx1) - max(ax0, bx0)), max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


async def cut(marks: list[Any], goal: str) -> list[Any]:
    """Autopilot's own 40-box cut (fields kept, then the boxes sharing the goal's words)."""
    from ..agent.autopilot import Autopilot
    from ..models.cloud import hashed_vectors

    async def embed(texts):
        return hashed_vectors(texts)
    me = SimpleNamespace(decider=SimpleNamespace(embedder=True, embed=embed), goal=goal)
    return await Autopilot._shortlist(me, marks)


def screen_image(frame: Frame) -> tuple[Any, float]:
    """The screenshot as models see it (≤ Autopilot's IMAGE_EDGE) and its pixels per point."""
    from PIL import Image

    from ..agent.autopilot import fit_image

    im = Image.open(frame.screen).convert("RGB")
    return fit_image(im, im.width / frame.window[2])


def marked_image(frame: Frame, marks: list[Any], out: Path) -> Path:
    from ..agent.autopilot import draw_marks

    im, scale = screen_image(frame)
    draw_marks(im, marks, scale, (frame.window[0], frame.window[1]))
    im.save(out, "JPEG", quality=80)
    return out


# MARK: reading answers

_NUM = r"-?\d+(?:\.\d+)?"


def parse_point(text: str) -> tuple[float, float] | None:
    """A click point from a model's answer: {"point": [x, y]}, (x, y), <point>x y</point>, or a box's center."""
    if not text:
        return None
    for pat in (rf'"(?:point|coordinate|coordinates|click|position)"\s*:\s*\[\s*({_NUM})\s*,\s*({_NUM})\s*(?:,\s*({_NUM})\s*,\s*({_NUM})\s*)?\]',
                rf"<point>\s*\(?\s*({_NUM})[\s,]+({_NUM})\s*\)?\s*</point>",
                rf"\[\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})\s*\]",
                rf"\(\s*({_NUM})\s*,\s*({_NUM})\s*\)",
                rf"\[\s*({_NUM})\s*,\s*({_NUM})\s*\]"):
        m = re.search(pat, text)
        if m:
            g = [float(x) for x in m.groups() if x is not None]
            if len(g) == 4:
                return (g[0] + g[2]) / 2, (g[1] + g[3]) / 2
            return g[0], g[1]
    return None


def to_points(pt: tuple[float, float], space: str, image_size: tuple[int, int], scale: float,
              origin: tuple[float, float]) -> tuple[float, float]:
    """A model's point -> global screen points. `space`: pixels of the image it saw, 0-1000, or 0-1."""
    x, y = pt
    w, h = image_size
    if space == "norm1000" and (x > 1000 or y > 1000):     # answered in pixels after all
        space = "pixels"
    if space == "norm1000":
        x, y = x / 1000 * w, y / 1000 * h
    elif space == "norm1":
        x, y = x * w, y * h
    return origin[0] + x / scale, origin[1] + y / scale


def snap(pt: tuple[float, float], marks: list[Any]) -> Any | None:
    """Where a click at `pt` lands: the smallest box holding it (Autopilot's View.label_at), else the
    nearest box within SNAP_DISTANCE."""
    inside = [m for m in marks if _inside(pt, m.frame)]
    if inside:
        return min(inside, key=lambda m: m.frame[2] * m.frame[3])
    near = min(marks, key=lambda m: _edge_dist(pt, m.frame), default=None)
    return near if near is not None and _edge_dist(pt, near.frame) <= SNAP_DISTANCE else None


def _edge_dist(pt: tuple[float, float], f: tuple | list) -> float:
    """How far a point is from a box (0 inside it): big boxes aren't penalized for their size."""
    dx = max(f[0] - pt[0], 0.0, pt[0] - (f[0] + f[2]))
    dy = max(f[1] - pt[1], 0.0, pt[1] - (f[1] + f[3]))
    return (dx * dx + dy * dy) ** 0.5


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        d = json.loads(m.group(0))
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def parse_box(text: str, valid: set[int]) -> int | None:
    d = _json(text)
    if "box" in d:
        try:
            n = int(d["box"])
        except (TypeError, ValueError):
            return None
        return n if n in valid else None
    m = re.search(r"\b(\d{1,3})\b", text or "")
    return int(m.group(1)) if m and int(m.group(1)) in valid else None


def parse_tool(text: str, names: list[str]) -> str | None:
    d = _json(text)
    got = str(d.get("tool") or "").strip() if d else ""
    if not got:
        hits = [n for n in names if n in (text or "")]
        got = max(hits, key=len) if hits else ""
    by_fn = {n.replace(".", "_"): n for n in names}                # Tool.fn: Gemma-style names
    got = by_fn.get(got, got)
    return got if got in names else None


# MARK: models

GROUND_PROMPT = {
    "norm1000": ("This is a screenshot of a Mac app. Find the element to use for: {instruction}\n"
                 "Answer with only JSON {{\"point\": [x, y]}}, x and y on a 0-1000 scale "
                 "(0,0 top left, 1000,1000 bottom right)."),
    "norm1": ("This is a screenshot of a Mac app. Find the element to use for: {instruction}\n"
              "Answer with only JSON {{\"point\": [x, y]}}, x and y between 0 and 1 of the image's width and height."),
    "pixels": ("This is a screenshot of a Mac app, {w}x{h} pixels. Find the element to use for: {instruction}\n"
               "Answer with only JSON {{\"point\": [x, y]}} in pixels."),
}
BOX_PROMPT = ("This Mac screenshot has a numbered box on each thing that can be used.\nTask: {instruction}\n"
              "App: {app}\nBoxes:\n{boxes}\nWhich box should be used next for the task? "
              "Answer with only JSON {{\"box\": <number>}}, or {{\"box\": null}} if no box fits.")
TOOL_PROMPT = ("A Mac assistant heard: \"{request}\"\nWhich tool should handle it?\n{tools}\n"
               "- none: {none}\nAnswer with only JSON {{\"tool\": \"<name>\"}}.")


def box_lines(marks: list[Any]) -> list[str]:
    return [f"[{m.n}] {m.kind} “{guard.redact(m.label)[:70]}”" for m in marks]


def _peak_gb() -> float | None:
    try:
        import mlx.core as mx
        get = getattr(mx, "get_peak_memory", None) or mx.metal.get_peak_memory
        return round(get() / 1e9, 2)
    except Exception:
        return None


def _reset_peak() -> None:
    try:
        import mlx.core as mx
        (getattr(mx, "reset_peak_memory", None) or mx.metal.reset_peak_memory)()
    except Exception:
        pass


def _clear() -> None:
    gc.collect()
    try:
        import mlx.core as mx
        (getattr(mx, "clear_cache", None) or mx.metal.clear_cache)()
    except Exception:
        pass


class EvalModel:
    """What the harness asks of a model. `tasks` lists what it can be scored on."""
    name = "model"
    tasks: set[str] = set()
    coords = "pixels"

    async def load(self) -> None: ...
    async def ground(self, image: Path, size: tuple[int, int], instruction: str) -> tuple[str, tuple[float, float] | None]:
        raise NotImplementedError
    async def pick_box(self, image: Path, marks: list[Any], instruction: str, app: str) -> int | None:
        raise NotImplementedError
    async def choose_tool(self, request: str, tools: list[Any]) -> str | None:
        raise NotImplementedError
    def close(self) -> None: ...


class ClefModel(EvalModel):
    """Clef as the app runs it: `step` for boxes (Autopilot._clef), a choice over tools (select.by_decider)."""
    name = "clef"
    tasks = {"boxes", "tools"}

    def __init__(self, path: str | None = None) -> None:
        from ..models.base import ModelWorker
        from ..models.clef import MODEL_ID, REVISION, ClefDecider
        self.decider = ClefDecider(ModelWorker(), path or MODEL_ID, None if path else REVISION)

    async def load(self) -> None:
        await self.decider.load()

    async def pick_box(self, image, marks, instruction, app):
        state = {"goal": instruction, "app": app or "nothing", "window": "", "done so far": "nothing yet"}
        s = await self.decider.step(state, box_lines(marks), images=[str(image)])
        return marks[s.target].n if s.target is not None else None

    async def choose_tool(self, request, tools):
        from .. import prompts
        criteria = {t.name: t.description for t in tools} | {"none": prompts.DECIDER_NO_TOOL}
        r = await self.decider.predict({"request": request}, {"tool": {
            "type": "choice", "instructions": prompts.DECIDER_WHICH_TOOL, "criteria": criteria}})
        probs = r["answers"]["tool"]["probabilities"]
        best = max(probs, key=probs.get)
        return None if best == "none" else best

    def close(self) -> None:
        self.decider.model = None


class VlmModel(EvalModel):
    """Any mlx-vlm model: answers are written, then parsed (parse_point / parse_box / parse_tool)."""

    def __init__(self, name: str, path: str, coords: str, tasks: set[str], prompts: dict[str, str] | None = None,
                 max_tokens: int = 64) -> None:
        from ..models.base import ModelWorker
        self.name, self.path, self.coords, self.tasks = name, path, coords, tasks
        self.prompts = prompts or {}
        self.max_tokens = max_tokens
        self.worker = ModelWorker()
        self.model = self.processor = self.config = None

    async def load(self) -> None:
        await self.worker.run(self._load)

    def _load(self) -> None:
        from mlx_vlm import load
        from mlx_vlm.utils import load_config
        self.model, self.processor = load(self.path)
        self.config = load_config(self.path)

    def _generate(self, prompt: str, images: list[str]) -> str:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template
        formatted = apply_chat_template(self.processor, self.config, prompt, num_images=len(images))
        kw: dict[str, Any] = {"max_tokens": self.max_tokens, "verbose": False}
        try:
            out = generate(self.model, self.processor, formatted, image=images or None, temperature=0.0, **kw)
        except TypeError:                                   # older mlx-vlm: `temp`
            out = generate(self.model, self.processor, formatted, image=images or None, temp=0.0, **kw)
        return getattr(out, "text", out) or ""

    async def ask(self, prompt: str, images: list[str]) -> str:
        return await self.worker.run(self._generate, prompt, images)

    async def ground(self, image, size, instruction):
        prompt = self.prompts.get("ground") or GROUND_PROMPT[self.coords]
        raw = await self.ask(prompt.format(instruction=instruction, w=size[0], h=size[1]), [str(image)])
        return raw, parse_point(raw)

    async def pick_box(self, image, marks, instruction, app):
        prompt = self.prompts.get("boxes") or BOX_PROMPT
        raw = await self.ask(prompt.format(instruction=instruction, app=app or "unknown",
                                           boxes="\n".join(box_lines(marks))), [str(image)])
        return parse_box(raw, {m.n for m in marks})

    async def choose_tool(self, request, tools):
        from .. import prompts as P
        prompt = self.prompts.get("tools") or TOOL_PROMPT
        raw = await self.ask(prompt.format(request=request, none=P.DECIDER_NO_TOOL,
                                           tools="\n".join(f"- {t.name}: {t.description}" for t in tools)), [])
        return parse_tool(raw, [t.name for t in tools])

    def close(self) -> None:
        self.model = self.processor = None


# Starting points; check them against each model card with `check` (coordinate space especially).
PRESETS: dict[str, dict] = {
    "mai-ui-2b": {"path": "Tongyi-MAI/MAI-UI-2B", "coords": "norm1000", "tasks": {"ground", "boxes"}},
    "qwen3.5-4b": {"path": "Qwen/Qwen3.5-4B", "coords": "norm1000", "tasks": {"ground", "boxes", "tools"}},
}


def make_model(name: str, paths: dict[str, str], coords: dict[str, str], prompts: dict[str, dict[str, str]]) -> EvalModel:
    if name == "clef":
        return ClefModel(paths.get("clef"))
    preset = PRESETS.get(name) or {"path": name, "coords": "norm1000", "tasks": {"ground", "boxes", "tools"}}
    return VlmModel(name, paths.get(name, preset["path"]), coords.get(name, preset["coords"]), set(preset["tasks"]),
                    prompts.get(name))


# MARK: scoring

def _lat(xs: list[float]) -> dict:
    if not xs:
        return {}
    s = sorted(xs)
    return {"p50_ms": round(statistics.median(s)), "p95_ms": round(s[min(len(s) - 1, int(0.95 * len(s)))])}


def _pct(n: int, d: int) -> float | None:
    return round(100 * n / d, 1) if d else None


async def eval_ground(model: EvalModel, frames: list[Frame], tmp: Path) -> dict:
    hits = snapped = unparsed = 0
    times, misses = [], []
    for f in frames:
        marks, target_n, _ = marks_for(f)
        im, scale = screen_image(f)
        path = tmp / f"{f.id}.png"
        im.save(path)
        t = time.perf_counter()
        raw, pt = await model.ground(path, im.size, f.instruction)
        times.append((time.perf_counter() - t) * 1000)
        if pt is None:
            unparsed += 1
            misses.append({"frame": f.id, "said": f.instruction, "answer": raw[:120]})
            continue
        p = to_points(pt, model.coords, im.size, scale, (f.window[0], f.window[1]))
        hit = _inside(p, f.target["frame"])
        landed = snap(p, marks)
        hits += hit
        snapped += landed is not None and landed.n == target_n
        if not hit:
            misses.append({"frame": f.id, "said": f.instruction, "want": f.target.get("label"),
                           "landed_on": landed.label if landed else None})
    n = len(frames)
    return {"frames": n, "hit": _pct(hits, n), "snapped_hit": _pct(snapped, n), "unparsed": unparsed,
            "latency": _lat(times), "misses": misses[:10]}


async def eval_boxes(model: EvalModel, frames: list[Frame], tmp: Path) -> dict:
    right = right_cut = cut_dropped = added = 0
    times, misses = [], []
    for f in frames:
        marks, target_n, in_tree = marks_for(f)
        added += not in_tree
        image = marked_image(f, marks, tmp / f"{f.id}-marks.jpg")
        t = time.perf_counter()
        got = await model.pick_box(image, marks, f.instruction, f.app)
        times.append((time.perf_counter() - t) * 1000)
        right += got == target_n
        if got != target_n:
            seen = next((m.label for m in marks if m.n == got), None)
            misses.append({"frame": f.id, "said": f.instruction, "want": f.target.get("label"), "got": seen})
        kept = await cut(marks, f.instruction)
        if len(kept) == len(marks):
            right_cut += got == target_n                    # nothing cut: same answer
        elif not any(m.n == target_n for m in kept):
            cut_dropped += 1                                # the cut threw the right box away
        else:
            got_cut = await model.pick_box(image, kept, f.instruction, f.app)
            right_cut += got_cut == target_n
    n = len(frames)
    return {"frames": n, "right": _pct(right, n), "right_after_cut": _pct(right_cut, n),
            "cut_dropped_target": cut_dropped, "target_missing_from_tree": added,
            "latency": _lat(times), "misses": misses[:10]}


async def eval_tools(model: EvalModel, requests: list[tuple[str, str | None]], tools: list[Any]) -> dict:
    from ..models.cloud import hashed_vectors
    from ..tools import select

    async def embed(texts):
        return hashed_vectors(texts)
    hashed = SimpleNamespace(embed=embed)
    out: dict[str, Any] = {}
    for variant in ("shortlist", "all_tools"):
        right = wrong = none = neg_ok = negs = 0
        times, wrongs = [], []
        for req, want in requests:
            pool = await select.shortlist(hashed, req, tools, TOOL_SHORTLIST) if variant == "shortlist" else tools
            t = time.perf_counter()
            got = await model.choose_tool(req, pool)
            times.append((time.perf_counter() - t) * 1000)
            if want is None:
                negs += 1
                neg_ok += got is None
            elif got == want:
                right += 1
            elif got is None:
                none += 1
            else:
                wrong += 1
                wrongs.append({"said": req, "want": want, "got": got})
        pos = len(requests) - negs
        out[variant] = {"requests": len(requests), "right": _pct(right, pos), "wrong_tool": _pct(wrong, pos),
                        "no_pick": _pct(none, pos), "left_alone": _pct(neg_ok, negs), "latency": _lat(times),
                        "wrong_examples": wrongs[:8]}
    return out


async def run_eval(models: list[EvalModel], frames: list[Frame], requests: list[tuple[str, str | None]],
                   tools: list[Any], tasks: set[str], tmp: Path) -> dict:
    result: dict[str, Any] = {"frames": len(frames), "requests": len(requests), "models": {}}
    for model in models:
        _reset_peak()
        t = time.perf_counter()
        entry: dict[str, Any] = {}
        try:
            await model.load()
        except Exception as e:                           # one model failing to load mustn't sink the rest
            log.exception("%s didn't load", model.name)
            result["models"][model.name] = {"error": f"didn't load: {type(e).__name__}: {e}"[:300]}
            continue
        entry["load_s"] = round(time.perf_counter() - t, 1)
        if "ground" in tasks and "ground" in model.tasks and frames:
            entry["ground"] = await eval_ground(model, frames, tmp)
        if "boxes" in tasks and "boxes" in model.tasks and frames:
            entry["boxes"] = await eval_boxes(model, frames, tmp)
        if "tools" in tasks and "tools" in model.tasks and requests:
            entry["tools"] = await eval_tools(model, requests, tools)
        entry["peak_memory_gb"] = _peak_gb()
        result["models"][model.name] = entry
        model.close()
        _clear()
    return result


def markdown(result: dict) -> str:
    rows = ["| Model | Load | Peak GB | Ground hit / snapped | Boxes (all / after cut) | Tools 12-shortlist "
            "right / wrong | Tools all right / wrong | p50 ground / boxes / tools |",
            "|---|---|---|---|---|---|---|---|"]

    def v(x: Any) -> str:
        return "—" if x is None else f"{x}"
    for name, e in result["models"].items():
        if "error" in e:
            rows.append(f"| {name} | {e['error'][:60]} | | | | | | |")
            continue
        g, b, t = e.get("ground", {}), e.get("boxes", {}), e.get("tools", {})
        s, a = t.get("shortlist", {}), t.get("all_tools", {})
        p50 = " / ".join(v(x.get("latency", {}).get("p50_ms")) for x in (g, b, s))
        rows.append(f"| {name} | {v(e.get('load_s'))} s | {v(e.get('peak_memory_gb'))} | "
                    f"{v(g.get('hit'))} / {v(g.get('snapped_hit'))} | {v(b.get('right'))} / {v(b.get('right_after_cut'))} | "
                    f"{v(s.get('right'))} / {v(s.get('wrong_tool'))} | {v(a.get('right'))} / {v(a.get('wrong_tool'))} | {p50} |")
    head = f"{result['frames']} frames, {result['requests']} tool requests. Percentages; p50 in ms."
    return head + "\n\n" + "\n".join(rows) + "\n"


# MARK: commands

def _pairs(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items or []:
        k, _, v = it.partition("=")
        out[k.strip()] = v.strip()
    return out


def _prompts(items: list[str]) -> dict[str, dict[str, str]]:
    """name:task=@file or name:task=text"""
    out: dict[str, dict[str, str]] = {}
    for it in items or []:
        key, _, val = it.partition("=")
        name, _, task = key.partition(":")
        out.setdefault(name, {})[task] = Path(val[1:]).read_text() if val.startswith("@") else val
    return out


def label(root: Path | None = None) -> None:
    """Ask what you'd have said for each unlabeled frame (enter skips, q stops)."""
    from PIL import Image, ImageDraw

    todo = [f for f in load_frames(root, labeled_only=False) if not f.instruction]
    print(f"{len(todo)} frames to label")
    for i, f in enumerate(todo, 1):
        preview = f.folder / "target.jpg"
        if not preview.exists():
            im, scale = screen_image(f)
            x, y, w, h = f.target["frame"]
            x0, y0 = (x - f.window[0]) * scale, (y - f.window[1]) * scale
            ImageDraw.Draw(im).rectangle([x0, y0, x0 + w * scale, y0 + h * scale], outline=(255, 59, 48), width=3)
            im.save(preview, "JPEG", quality=85)
            preview.chmod(0o600)
        print(f"\n[{i}/{len(todo)}] {f.app}: you clicked {f.target.get('kind')} “{f.target.get('label')}”\n  {preview}")
        said = input("What would you say to have Autm do it? (enter skips, q quits) ").strip()
        if said.lower() == "q":
            break
        if said:
            f.instruction = said
            f.save()


async def check(names: list[str], paths: dict[str, str], coords: dict[str, str], prompts: dict) -> None:
    """Load each model, one grounding answer on the first labeled frame, peak memory."""
    try:
        import mlx_vlm
        print(f"mlx-vlm {getattr(mlx_vlm, '__version__', '?')}")
    except ImportError:
        print("mlx-vlm isn't installed")
    frames = load_frames()
    for name in names:
        model = make_model(name, paths, coords, prompts)
        _reset_peak()
        t = time.perf_counter()
        try:
            await model.load()
        except Exception as e:
            print(f"{name}: didn't load ({type(e).__name__}: {e})")
            continue
        print(f"{name}: loaded in {time.perf_counter() - t:.1f} s, peak {_peak_gb()} GB, coords {model.coords}")
        if frames and "ground" in model.tasks:
            f = frames[0]
            im, scale = screen_image(f)
            tmp = f.folder / "check.png"
            im.save(tmp)
            raw, pt = await model.ground(tmp, im.size, f.instruction)
            tmp.unlink(missing_ok=True)
            where = to_points(pt, model.coords, im.size, scale, (f.window[0], f.window[1])) if pt else None
            print(f"  “{f.instruction}” -> {raw[:160]!r}\n  parsed {pt}, on screen {where}, "
                  f"target {f.target['frame']} ({'hit' if where and _inside(where, f.target['frame']) else 'miss'})")
        model.close()
        _clear()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("check", "run"):
        p = sub.add_parser(cmd)
        p.add_argument("--models", default="clef,mai-ui-2b,qwen3.5-4b")
        p.add_argument("--path", action="append", default=[], help="name=local path or HF id (e.g. a 4-bit conversion)")
        p.add_argument("--coords", action="append", default=[], help="name=pixels|norm1000|norm1")
        p.add_argument("--prompt", action="append", default=[], help="name:ground|boxes|tools=@file")
        if cmd == "run":
            p.add_argument("--tasks", default="ground,boxes,tools")
            p.add_argument("--limit", type=int, default=0, help="at most this many tool requests (0 = all)")
            p.add_argument("--seed", type=int, default=11)
            p.add_argument("--out", type=Path)
            p.add_argument("--log", type=Path, help="append the table to this markdown file (e.g. docs/TEST-LOG.md)")
    sub.add_parser("label")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    if a.cmd == "label":
        label()
        return
    names = [n.strip() for n in a.models.split(",") if n.strip()]
    paths, coords, prompts = _pairs(a.path), _pairs(a.coords), _prompts(a.prompt)
    if a.cmd == "check":
        asyncio.run(check(names, paths, coords, prompts))
        return

    from .benchmark import heldout_requests
    from .tool_data import decider_tools

    frames = load_frames()
    requests = heldout_requests(random.Random(a.seed))
    if a.limit:
        requests = random.Random(a.seed).sample(requests, min(a.limit, len(requests)))
    tmp = guard.private_dir(data_dir() / "vision" / "tmp")
    models = [make_model(n, paths, coords, prompts) for n in names]
    result = asyncio.run(run_eval(models, frames, requests, list(decider_tools()), set(a.tasks.split(",")), tmp))
    shutil.rmtree(tmp, ignore_errors=True)
    result["date"] = time.strftime("%Y-%m-%d %H:%M")
    out = a.out or guard.private_dir(data_dir() / "bench") / f"vision-{time.strftime('%Y%m%d-%H%M')}.json"
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False))
    table = markdown(result)
    print(table)
    print(f"saved {out}")
    if a.log:
        with a.log.open("a") as fh:
            fh.write(f"\n## Vision eval — {result['date']}\n\n{table}")


if __name__ == "__main__":
    main()
