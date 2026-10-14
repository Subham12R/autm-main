"""Clef-flash (Cloudflare, Apache-2.0): every decision Autm makes on this Mac, zero-shot.

Clef reads a state (text, JSON, and screenshots) plus typed questions and returns a probability
for every allowed option in one forward pass. It never writes text; writing is the writer's job.
The SystemOne question format (`noul` / `choice` / `score`), so callers just ask:
no head to fine-tune, no adapters. New tools and new apps work by describing them.

Measured on an M-series Mac: a 12-tool choice ~0.6 s, a screenshot (≤1024 px) with numbered
elements ~1-1.7 s, peak ~7 GB. On 16 GB Macs keep states short (MAX_TOKENS) and images ≤1024 px.

The model ships its own runner (`clef_mlx.py`, mlx-vlm); it's loaded from the pinned snapshot.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from dataclasses import dataclass, field
from typing import Any

from .base import ModelWorker
from .. import prompts

log = logging.getLogger("autm.clef")

MODEL_ID = "mlx-community/clef-flash-4bit"
REVISION = "b5adbe2c3a95200d4bf04a0727c8ec457157d5e1"      # pinned: its runner code comes with it
MAX_TOKENS = 4096          # state + questions; more costs memory (16k ≈ 8.6 GB) and seconds
IMAGE_SIDE = 1024          # longest screenshot side sent to the vision tower
NONE_OF_THESE = "none of these"

# Routing is one yes/no question per skill, highest probability wins.
SKILL_QUESTIONS: dict[str, str] = prompts.DECIDER_ROUTE
ROUTE_FLOOR = 0.25      # nothing above this -> ask the user what they mean

ACTIONS = ["click", "type", "press a key", "scroll", "done", "stuck"]


@dataclass
class Decision:
    choice: str
    confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)


@dataclass
class StepDecision:
    target: int | None          # index into the candidate list, None for "none of these"
    target_confidence: float
    action: str
    action_confidence: float
    done: float                 # P(task complete)
    risky: float                # P(this step can't be undone)


def _image(img: Any):
    """A PIL image no bigger than IMAGE_SIDE, from a path, bytes or an image."""
    from PIL import Image
    import io

    if isinstance(img, (bytes, bytearray)):
        img = Image.open(io.BytesIO(img))
    elif isinstance(img, str):
        img = Image.open(img)
    img = img.convert("RGB")
    img.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
    return img


def keyed(questions: dict) -> tuple[dict, dict[str, list[str]]]:
    """Clef's `choice` criteria are {key: description}; a plain list of labels becomes {"0": label, ...}
    (short keys, the label read once) and `unkey` maps the answer back to the labels."""
    out, lists = {}, {}
    for qid, q in questions.items():
        c = q.get("criteria")
        if q.get("type") == "choice" and isinstance(c, (list, tuple)):
            lists[qid] = [str(x) for x in c]
            q = {**q, "criteria": {str(i): x for i, x in enumerate(lists[qid])}}
        out[qid] = q
    return out, lists


def unkey(answers: dict, lists: dict[str, list[str]]) -> dict:
    for qid, labels in lists.items():
        a = answers.get(qid)
        if not isinstance(a, dict):
            continue
        a["choice"] = labels[int(a["choice"])]
        a["probabilities"] = {labels[int(k)]: p for k, p in a.get("probabilities", {}).items()}
    return answers


def normalize(answers: dict) -> dict:
    """Clef says `confidence` where callers read `answer_confidence`; give both."""
    for a in answers.values():
        if isinstance(a, dict) and "confidence" in a:
            a.setdefault("answer_confidence", a["confidence"])
    return answers


class ClefDecider:
    def __init__(self, worker: ModelWorker, embedder: Any = None, model_id: str = MODEL_ID,
                 revision: str | None = REVISION):
        self.worker = worker
        self.embedder = embedder              # small sentence encoder: shortlists, matcher, memory
        self.model_id = model_id
        self.revision = revision
        self.model: Any = None
        self.ready = asyncio.Event()

    # MARK: lifecycle

    async def load(self) -> None:
        if self.ready.is_set():
            return
        await self.worker.run(self._load_sync)
        if self.embedder is not None:
            await self.embedder.load()
        self.ready.set()
        log.info("clef ready")

    def _load_sync(self) -> None:
        from huggingface_hub import snapshot_download

        path = snapshot_download(self.model_id, revision=self.revision)
        if path not in sys.path:
            sys.path.insert(0, path)
        import clef_mlx

        self.model = clef_mlx.load(path)
        # first call compiles; pay it now, not on the user's first task
        self.model.systemone({"model": "clef-flash", "state": {"task": "warm up"},
                              "questions": {"n": {"type": "noul", "instructions": "warm up"}}})

    # MARK: decisions

    async def predict(self, state: dict | str, questions: dict, images: list | None = None) -> dict:
        await self.ready.wait()
        return await self.worker.run(self._predict_sync, state, questions, images)

    def _predict_sync(self, state, questions, images=None) -> dict:
        qs, lists = keyed(questions)
        req: dict[str, Any] = {"model": "clef-flash", "state": state, "questions": qs}
        if images:
            req["images"] = [_image(i) for i in images]
        r = self.model.systemone(req, max_length=MAX_TOKENS, truncate=True)
        unkey(r["answers"], lists)
        normalize(r["answers"])
        return r

    async def route(self, task: str, app: str | None = None) -> Decision:
        r = await self.predict({"request": task},
                               {k: {"type": "noul", "instructions": q} for k, q in SKILL_QUESTIONS.items()})
        probs = {k: r["answers"][k]["noul"] for k in SKILL_QUESTIONS}
        best = max(probs, key=probs.get)
        if probs[best] < ROUTE_FLOOR:
            return Decision("ask_user", 1 - probs[best], probs)
        return Decision(best, probs[best], probs)

    async def choose(self, state: dict, instructions: str, options: list[str] | dict[str, str],
                     images: list | None = None) -> Decision:
        """Generic single choice (which installed app, which tool, which numbered element)."""
        r = await self.predict(state, {"pick": {"type": "choice", "instructions": instructions, "criteria": options}},
                               images)
        a = r["answers"]["pick"]
        return Decision(a["choice"], a["answer_confidence"], a["probabilities"])

    async def step(self, state: dict, candidates: list[str], images: list | None = None,
                   actions: list[str] | None = None) -> StepDecision:
        """One batched call: which element, which action, done?, risky? With a screenshot when given."""
        labels = list(candidates) + [NONE_OF_THESE]
        r = await self.predict(state, {
            "target": {"type": "choice",
                       "instructions": "Which on-screen element should be used next to make progress on the task?",
                       "criteria": labels},
            "action": {"type": "choice",
                       "instructions": "What should happen next?",
                       "criteria": list(actions or ACTIONS)},
            "done": {"type": "noul", "instructions": "The task is already complete."},
            "risky": {"type": "noul",
                      "instructions": "The next step sends, deletes, buys, submits or changes something that cannot be undone."},
        }, images)
        ans = r["answers"]
        target = ans["target"]["choice"]
        return StepDecision(
            target=None if target == NONE_OF_THESE else labels.index(target),
            target_confidence=ans["target"]["answer_confidence"],
            action=ans["action"]["choice"],
            action_confidence=ans["action"]["answer_confidence"],
            done=ans["done"]["noul"],
            risky=ans["risky"]["noul"],
        )

    async def check(self, state: dict, statement: str, images: list | None = None) -> float:
        """P(statement is true about the state); used to verify a step worked."""
        r = await self.predict(state, {"check": {"type": "noul", "instructions": statement}}, images)
        return r["answers"]["check"]["noul"]

    async def yes_no(self, state: dict, statements: list[str], images: list | None = None) -> list[float]:
        """P(true) for several statements in one call (near-tie double-checks, form pairings)."""
        if not statements:
            return []
        r = await self.predict(state, {f"s{i}": {"type": "noul", "instructions": s} for i, s in enumerate(statements)},
                               images)
        return [r["answers"][f"s{i}"]["noul"] for i in range(len(statements))]

    async def embed(self, texts: list[str]):
        """Sentence vectors (unit length) from the small encoder, for shortlists and the matcher."""
        if self.embedder is None:
            raise RuntimeError("no embedder")
        return await self.embedder.embed(texts)
