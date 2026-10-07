"""Needle (cactus-needle): the primary action selector. Text and tool schemas in, tool calls out.

Needle reads the accessibility tree as text (learn/needle_data.observation) and answers with a call to
click / toggle / type_into whose `element` is an enum of the on-screen candidates, so it can only ever
name something that is really there. Three outcomes, by design:

  act      a call at or above ACT_FLOOR: the actor uses that element
  stall    no call (Needle's "no matching tool -> []"): nothing on screen fits the step. The actor
           treats it as a stall and replans (looks again, then gives up with a reason) - never a guess
  unsure   a call below ACT_FLOOR, or one the engine withheld: the tree is ambiguous, so the old
           Laya + Gemma path decides

The engine is a small C library (no MLX), so it runs on its own thread. Tuned weights live in
<data>/needle-adapters/vN.cact (learn/needle_train.py); without one the base Needle 3 runs.
The same engine embeds text (agent memory) and, with whistle.cact, transcribes speech.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

os.environ.setdefault("NEEDLE_TELEMETRY", "0")    # nothing about the user's requests leaves the Mac
os.environ.setdefault("DO_NOT_TRACK", "1")

log = logging.getLogger("autm.needle")

ACT_FLOOR = 0.5          # calls below this are "unsure": Laya and Gemma decide instead


@dataclass
class NeedleStep:
    outcome: str                         # act | stall | unsure | error
    index: int | None = None             # into the labels given
    tool: str | None = None              # click | toggle | type_into
    args: dict = field(default_factory=dict)
    confidence: float = 0.0
    ms: float = 0.0
    reasoning: str = ""


_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="needle")


async def on_engine(fn, *args, **kwargs):
    """Every engine call (Needle and Whistle share it) runs on one thread."""
    return await asyncio.get_running_loop().run_in_executor(_POOL, partial(fn, *args, **kwargs))


class NeedleActor:
    def __init__(self, weights: Path | None = None):
        self.weights = weights
        self.version = "base"
        self.ready = asyncio.Event()
        self.failed: str | None = None

    async def load(self) -> None:
        if self.ready.is_set():
            return
        try:
            await on_engine(self._load_sync)
        except Exception as err:                       # no engine for this Mac, offline first run...
            self.failed = str(err)[:200]
            log.warning("needle unavailable: %s", self.failed)
            return
        self.ready.set()
        log.info("needle ready (%s)", self.version)

    def _load_sync(self) -> None:
        import needle

        if self.weights is None:
            from ..learn.adapters import Adapters
            from ..actor.log import data_dir
            ad = Adapters(data_dir() / "needle-adapters", suffix=".cact")
            if (path := ad.current_weights()) is not None:
                self.weights, self.version = path, ad.current
        agent = needle.Needle(tools=self._warm_tools(), weights=str(self.weights) if self.weights else None)
        agent.complete("warm up")

    @staticmethod
    def _warm_tools() -> list[dict]:
        from ..learn.needle_data import ui_tools
        return ui_tools(['button "OK" in Dialog', 'button "Cancel" in Dialog'])

    # MARK: one step

    async def step(self, *, app: str, task: str, step: str, labels: list[str], done: str = "nothing yet") -> NeedleStep:
        await self.ready.wait()
        return await on_engine(self._step_sync, app, task, step, labels, done)

    def _step_sync(self, app: str, task: str, step: str, labels: list[str], done: str) -> NeedleStep:
        from ..learn.needle_data import ascii_label, observation, ui_tools

        shown = [ascii_label(s) for s in labels]
        t = time.perf_counter()
        try:
            r = self._complete(observation(app, task, step, shown, done), ui_tools(shown))
        except Exception as err:
            log.warning("needle step failed: %s", err)
            return NeedleStep("error", ms=(time.perf_counter() - t) * 1000)
        ms = (time.perf_counter() - t) * 1000
        calls, held = r.get("function_calls") or [], r.get("suppressed_calls") or []
        conf = float(r.get("confidence") or 0.0)
        reasoning = (r.get("reasoning") or "")[:200]
        if not calls and not held:
            return NeedleStep("stall", confidence=conf, ms=ms, reasoning=reasoning)
        call = (calls or held)[0]
        el = (call.get("arguments") or {}).get("element")
        if el not in shown:
            return NeedleStep("unsure", confidence=conf, ms=ms, reasoning=reasoning)
        out = NeedleStep("act" if calls and conf >= ACT_FLOOR else "unsure", shown.index(el), call.get("name"),
                         dict(call.get("arguments") or {}), conf, ms, reasoning)
        return out

    def _complete(self, query: str, tools: list[dict]) -> dict:
        import needle

        agent = needle.Needle(tools=tools, weights=str(self.weights) if self.weights else None)
        return agent.complete(query)

    # MARK: tool calls and embeddings (memory, tool picking)

    async def calls(self, query: str, tools: list[dict]) -> dict:
        await self.ready.wait()
        return await on_engine(self._complete, query, tools)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        await self.ready.wait()
        return await on_engine(self._embed_sync, texts)

    def _embed_sync(self, texts: list[str]) -> list[list[float]]:
        import needle

        agent = needle.Needle(tools=self._warm_tools(), weights=str(self.weights) if self.weights else None)
        return [list(agent.embed(t)) for t in texts]


def _raw(declaration: dict) -> dict:
    """An OpenAI-style declaration (what Gemma takes) as the plain schema Needle takes."""
    f = declaration.get("function", declaration)
    return {"name": f["name"], "description": f.get("description", ""),
            "parameters": f.get("parameters") or {"type": "object", "properties": {}, "required": []}}


class NeedleFirst:
    """The writer the agent loop gets: Needle 3 makes every tool call (which tools, in what order, with
    which arguments, and multi-step plans); Gemma keeps only what Needle can't do - writing new text
    (messages, shell commands, answers) and looking at the screen. Laya still routes and clicks.

    Anything not overridden here goes to Gemma unchanged, so callers keep using one object.
    """

    def __init__(self, gemma: Any, needle: NeedleActor):
        self._gemma = gemma
        self.needle = needle

    def __getattr__(self, name: str) -> Any:
        return getattr(self._gemma, name)

    @property
    def needle_ready(self) -> bool:
        return self.needle.ready.is_set()

    async def tool_calls(self, request: str, declarations: list[dict], context: str = "",
                         max_tokens: int = 220) -> list[tuple[str, dict]]:
        """Same contract as GemmaWriter.tool_calls: [(function name, arguments)], [] when nothing fits."""
        if not self.needle_ready:
            return await self._gemma.tool_calls(request, declarations, context, max_tokens)
        query = request if not context else f"{request}\n\n{context}"
        t = time.perf_counter()
        try:
            r = await self.needle.calls(query, [_raw(d) for d in declarations])
        except Exception as err:                       # engine trouble: Gemma, as before
            log.warning("needle tool calls failed (%s); asking Gemma", err)
            return await self._gemma.tool_calls(request, declarations, context, max_tokens)
        calls = [(c["name"], dict(c.get("arguments") or {})) for c in r.get("function_calls") or []]
        log.info("needle tool calls in %.0fms (conf %.2f): %s", (time.perf_counter() - t) * 1000,
                 r.get("confidence") or 0, [c[0] for c in calls])
        return calls


def available() -> bool:
    try:
        import needle  # noqa: F401
        return True
    except ImportError:
        return False


__all__: list[Any] = ["NeedleActor", "NeedleStep", "ACT_FLOOR", "on_engine", "available"]
