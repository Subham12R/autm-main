"""The questions every decision comes down to (which skill, which tool, which element, did it work),
on top of one `predict`: Kev on this Mac (models/kev.py).

`predict` takes a state and typed questions (`noul`: how likely a statement is true; `choice`: which
of a set of options) and returns {"answers": {qid: ...}} with a probability per option.

`embed` is a hashed bag of words and character trigrams (numpy, no model): enough to rank on-screen
elements by their words.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from .. import prompts

log = logging.getLogger("autm.brain")

SKILL_QUESTIONS: dict[str, str] = prompts.DECIDER_ROUTE
ROUTE_FLOOR = 0.25      # nothing above this -> ask the user what they mean
NONE_OF_THESE = "none of these"
ACTIONS = ["click", "type", "press a key", "scroll", "done", "stuck"]
DIM = 384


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


def keyed(questions: dict) -> tuple[dict, dict[str, list[str]]]:
    """A plain list of labels becomes {"0": label, ...} (short keys) and `unkey` maps answers back."""
    out, lists = {}, {}
    for qid, q in questions.items():
        c = q.get("criteria")
        if q.get("type") == "choice" and isinstance(c, (list, tuple)):
            lists[qid] = [str(x) for x in c]
            q = {**q, "criteria": {str(i): x for i, x in enumerate(lists[qid])}}
        out[qid] = q
    return out, lists


def answers_from(reply: dict, questions: dict) -> dict:
    """The model's JSON -> Kev-shaped answers, with every missing or broken value made safe."""
    out: dict[str, Any] = {}
    for qid, q in questions.items():
        a = reply.get(qid) if isinstance(reply.get(qid), dict) else {}
        if q.get("type") == "choice":
            keys = list(q["criteria"])
            raw = a.get("probabilities") if isinstance(a.get("probabilities"), dict) else {}
            probs = {k: max(0.0, _num(raw.get(k))) for k in keys}
            total = sum(probs.values())
            if total <= 0:
                probs = {k: 1.0 / len(keys) for k in keys} if keys else {}
            else:
                probs = {k: v / total for k, v in probs.items()}
            best = max(probs, key=probs.get) if probs else ""
            out[qid] = {"choice": best, "answer_confidence": probs.get(best, 0.0),
                        "confidence": probs.get(best, 0.0), "probabilities": probs}
        else:
            out[qid] = {"noul": min(1.0, max(0.0, _num(a.get("p", a.get("noul")))))}
    return out


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def unkey(answers: dict, lists: dict[str, list[str]]) -> dict:
    for qid, labels in lists.items():
        a = answers.get(qid)
        if not isinstance(a, dict) or not a.get("choice"):
            continue
        a["choice"] = labels[int(a["choice"])]
        a["probabilities"] = {labels[int(k)]: p for k, p in a.get("probabilities", {}).items()}
    return answers


def hashed_vectors(texts: list[str], dim: int = DIM):
    """Unit vectors from words and character trigrams, hashed into `dim` buckets."""
    import hashlib

    import numpy as np

    out = np.zeros((len(texts), dim), dtype=np.float32)
    for i, t in enumerate(texts):
        t = " ".join(str(t).lower().split())
        grams = t.split() + [t[j:j + 3] for j in range(max(0, len(t) - 2))]
        for g in grams:
            h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=4).digest(), "little")
            out[i, h % dim] += 1.0 if g.count(" ") or len(g) != 3 else 0.5
        n = float(np.linalg.norm(out[i]))
        if n:
            out[i] /= n
    return out


class Decider:
    """The questions every decision comes down to, on top of one `predict`."""
    ready: asyncio.Event

    async def predict(self, state: dict | str, questions: dict, images: list | None = None) -> dict:
        raise NotImplementedError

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
        return hashed_vectors(texts)
