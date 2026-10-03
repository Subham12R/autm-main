"""Laya (laya-mlx): fast typed decisions, ~20 ms per batched call once warm.

Laya answers `choice` / `noul` questions about a short state with calibrated probabilities.
It never writes text; that's Gemma's job. Keep states small (512-token context; dicts lose
their *end* first, so the most important keys go first).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .base import ModelWorker

log = logging.getLogger("autm.laya")

MODEL_ID = "aac6fef/laya-mlx"
SHORTLIST_K = 16
NONE_OF_THESE = "none of these"

# Routing is one yes/no question per skill, highest probability wins. Measured on a small
# labelled set this beats a single 7-way choice (15/19 vs 12/20) at the same ~20 ms.
SKILL_QUESTIONS: dict[str, str] = {
    "open_app": "This request is to open an app.",
    "ui_action": "This request is to press something in the app on screen.",
    "compose_text": "This request is to write text.",
    "terminal": "This request is a question about files or the computer.",
    "form_fill": "This request is to fill in a form.",
}
ROUTE_FLOOR = 0.25      # nothing above this -> ask the user what they mean

HEAD_PREFIXES = ("head.", "scorer.", "act_head.")   # what training may change; the encoder stays frozen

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


class LayaDecider:
    def __init__(self, worker: ModelWorker, model_id: str = MODEL_ID):
        self.worker = worker
        self.model_id = model_id
        self.agent: Any = None
        self._embed: Any = None
        self._embed_cache: dict[str, Any] = {}
        self._base_head: dict[str, Any] = {}       # shipped head weights, for rollback
        self.adapter = "base"                      # which laya-adapters version is in use
        self.ready = asyncio.Event()

    # MARK: lifecycle

    async def load(self) -> None:
        if self.ready.is_set():
            return
        await self.worker.run(self._load_sync)
        self.ready.set()
        log.info("laya ready")

    def _load_sync(self) -> None:
        import laya_mlx as laya
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)   # checkpoint temperature clamp notice
            self.agent = laya.load(self.model_id, dtype="float16", compile=True, cache_prompts=True)
        raw = laya.embed_fn_from_agent(self.agent)

        def cached_embed(labels):
            import numpy as np
            missing = [s for s in labels if s not in self._embed_cache]
            if missing:
                for s, v in zip(missing, raw(missing)):
                    self._embed_cache[s] = v
            if len(self._embed_cache) > 4000:          # labels churn per app; keep it bounded
                self._embed_cache = {s: self._embed_cache[s] for s in labels}
            return np.stack([self._embed_cache[s] for s in labels])

        self._embed = cached_embed
        from mlx.utils import tree_flatten
        self._base_head = {k: v for k, v in tree_flatten(self.agent.model.parameters())
                           if k.startswith(HEAD_PREFIXES)}
        from ..learn.adapters import Adapters
        adapters = Adapters()
        if (path := adapters.current_weights()) is not None:
            try:
                self._swap_sync(path)
                self.adapter = adapters.current
                log.info("laya using adapter %s", self.adapter)
            except Exception:
                log.exception("adapter %s failed to load; using the shipped head", adapters.current)
                self._swap_sync(None)
        # first predict compiles (~3 s); pay it now, not on the user's first task
        warm = {"q": {"type": "choice", "instructions": "warm up", "criteria": ["a", "b"]},
                "n": {"type": "noul", "instructions": "warm up"}}
        for _ in range(2):
            self.agent.predict({"task": "warm up"}, warm)

    # MARK: adapters (learned head weights)

    async def use_adapter(self, path: Path | None, name: str = "base") -> None:
        """Hot-swap the decision head: a laya-adapters/vN.safetensors file, or None for the shipped one."""
        await self.ready.wait()
        await self.worker.run(self._swap_sync, path)
        self.adapter = name
        log.info("laya now using adapter %s", name)

    def _swap_sync(self, path: Path | None) -> None:
        import mlx.core as mx

        weights = self._base_head if path is None else mx.load(str(path))
        bad = [k for k in weights if not k.startswith(HEAD_PREFIXES)]
        if bad:
            raise ValueError(f"adapter touches more than the head: {bad[:3]}")
        dtype = self.agent.dtype
        self.agent.model.load_weights([(k, v.astype(dtype)) for k, v in weights.items()], strict=False)
        mx.eval(self.agent.model.parameters())
        if self.agent._inference is not self.agent.model:      # compiled: captured weights are constants
            self.agent._inference = mx.compile(self.agent.model)

    # MARK: decisions

    async def predict(self, state: dict | str, questions: dict) -> dict:
        await self.ready.wait()
        return await self.worker.run(self._predict_sync, state, questions)

    def _predict_sync(self, state, questions) -> dict:
        import laya_mlx as laya

        if any(q.get("type") == "choice" and len(q.get("criteria", [])) > SHORTLIST_K for q in questions.values()):
            return laya.predict_shortlist(self.agent, state, questions, self._embed, k=SHORTLIST_K)
        return self.agent.predict(state, questions)

    async def route(self, task: str, app: str | None = None) -> Decision:
        r = await self.predict({"request": task},
                               {k: {"type": "noul", "instructions": q} for k, q in SKILL_QUESTIONS.items()})
        probs = {k: r["answers"][k]["noul"] for k in SKILL_QUESTIONS}
        best = max(probs, key=probs.get)
        if probs[best] < ROUTE_FLOOR:
            return Decision("ask_user", 1 - probs[best], probs)
        return Decision(best, probs[best], probs)

    async def choose(self, state: dict, instructions: str, options: list[str]) -> Decision:
        """Generic single choice (e.g. which installed app)."""
        r = await self.predict(state, {"pick": {"type": "choice", "instructions": instructions, "criteria": options}})
        a = r["answers"]["pick"]
        return Decision(a["choice"], a["answer_confidence"], a["probabilities"])

    async def step(self, state: dict, candidates: list[str]) -> StepDecision:
        """One batched call: which element, which action, done?, risky?"""
        labels = list(candidates) + [NONE_OF_THESE]
        r = await self.predict(state, {
            "target": {"type": "choice",
                       "instructions": "Which on-screen element should be used next to make progress on the task?",
                       "criteria": labels},
            "action": {"type": "choice",
                       "instructions": "What should happen next?",
                       "criteria": ACTIONS},
            "done": {"type": "noul", "instructions": "The task is already complete."},
            "risky": {"type": "noul",
                      "instructions": "The next step sends, deletes, buys, submits or changes something that cannot be undone."},
        })
        ans = r["answers"]
        target = ans["target"]["choice"]
        return StepDecision(
            target=None if target == NONE_OF_THESE else candidates.index(target),
            target_confidence=ans["target"]["answer_confidence"],
            action=ans["action"]["choice"],
            action_confidence=ans["action"]["answer_confidence"],
            done=ans["done"]["noul"],
            risky=ans["risky"]["noul"],
        )

    async def check(self, state: dict, statement: str) -> float:
        """P(statement is true about the state); used to verify a step worked."""
        r = await self.predict(state, {"check": {"type": "noul", "instructions": statement}})
        return r["answers"]["check"]["noul"]

    async def yes_no(self, state: dict, statements: list[str]) -> list[float]:
        """P(true) for several statements in one batched call (near-tie double-checks, form pairings)."""
        if not statements:
            return []
        r = await self.predict(state, {f"s{i}": {"type": "noul", "instructions": s} for i, s in enumerate(statements)})
        return [r["answers"][f"s{i}"]["noul"] for i in range(len(statements))]

    async def embed(self, texts: list[str]):
        """Encoder vectors (cached per string) for the matcher's similarity term."""
        await self.ready.wait()
        return await self.worker.run(self._embed, texts)
