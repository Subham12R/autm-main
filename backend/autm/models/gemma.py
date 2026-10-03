"""Gemma 4 E2B (mlx-lm, text-only, thinking off): writes text when a task needs new words.

Loaded on demand (2-3 s from cache), unloaded after a few idle minutes. Each skill's system
prompt is pre-filled into a KV cache once; requests only pay for their own tokens.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

from .base import ModelWorker

log = logging.getLogger("autm.gemma")

MODEL_ID = "mlx-community/gemma-4-e2b-it-4bit"
IDLE_UNLOAD_S = 300

SYSTEM = {
    "compose": (
        "You write text that will be typed into the user's app. Output only the text itself: "
        "no quotes, no preamble, no markdown. Match the requested tone and length; default to short."
    ),
    "command": (
        "You turn a request into ONE macOS shell command (zsh, BSD tools). Prefer read-only commands. "
        'Reply with JSON only: {"cmd": "<command>", "why": "<max 8 words>"}. '
        'If it can\'t be done safely in one command, reply {"cmd": "", "why": "<reason>"}.'
    ),
    "answer": (
        "Answer the user's question in one short sentence using only the command output given. "
        "Plain text, no markdown."
    ),
    "fill": (
        "You fill in form fields. Given the user's request and a list of fields as `id: label`, reply "
        'with JSON only mapping field ids to values, e.g. {"n4": "Ada", "n7": "ada@example.com"}. '
        "Only include fields the request gives a value for."
    ),
    "author": (
        "You turn a recorded demonstration on a Mac into a reusable skill. Reply with JSON only: "
        '{"name": "<2-5 words>", "description": "<one sentence>", '
        '"triggers": ["<5 short ways the user would ask for it; use {param} for parts that change>"], '
        '"params": {"<param>": "<what it is>"}, '
        '"steps": [{"say": "<the step as a short instruction>", '
        '"value_from": "fixed|param|write", "param": "<param name if value_from is param>", '
        '"prompt": "<what to write, if value_from is write>"}]}. '
        "One entry in steps per recorded step, in order. A typed value is `param` if it would change "
        "next time (a name, an address, a date), `write` if it's prose to compose fresh each time, else `fixed`."
    ),
    "paraphrase": (
        "Rewrite the instruction in different ways a person might say it to a Mac assistant: varied "
        "wording, short and long, casual and formal, same meaning. "
        'Reply with JSON only: {"phrases": ["...", "..."]}'
    ),
    "rerank": (
        "You pick the on-screen element to use next for the user's task. Options are numbered. "
        'Reply with JSON only: {"pick": <number or null>, "why": "<max 8 words>"}. Use null if none fits.'
    ),
}


@dataclass
class Generation:
    text: str
    ttft_ms: float
    tokens: int
    tps: float


class GemmaWriter:
    def __init__(self, worker: ModelWorker, model_id: str = MODEL_ID, idle_unload_s: float = IDLE_UNLOAD_S):
        self.worker = worker
        self.model_id = model_id
        self.idle_unload_s = idle_unload_s
        self.model: Any = None
        self.tok: Any = None
        self._prefix: dict[str, tuple[list[int], Any]] = {}     # skill -> (prefix ids, KV cache)
        self._loading: asyncio.Task | None = None
        self._last_used = 0.0
        self._reaper: asyncio.Task | None = None

    # MARK: lifecycle

    @property
    def loaded(self) -> bool:
        return self.model is not None

    def prewarm(self) -> asyncio.Task:
        """Start loading now (e.g. as soon as routing says we'll need words). Idempotent."""
        if self._loading is None or (self._loading.done() and not self.loaded):
            self._loading = asyncio.create_task(self._load())
        return self._loading

    async def ensure_loaded(self) -> None:
        if not self.loaded:
            await self.prewarm()

    async def _load(self) -> None:
        t = time.perf_counter()
        await self.worker.run(self._load_sync)
        log.info("gemma loaded in %.1fs", time.perf_counter() - t)
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.create_task(self._reap_when_idle())

    def _load_sync(self) -> None:
        from mlx_lm import load, stream_generate
        from mlx_lm.sample_utils import make_sampler

        self.model, self.tok = load(self.model_id)
        self._prefix.clear()
        # first generation compiles (~1.8 s); do it now
        for _ in stream_generate(self.model, self.tok, self._render("compose", "Say hi."), max_tokens=2,
                                 sampler=make_sampler(temp=0.0)):
            pass

    async def _reap_when_idle(self) -> None:
        while self.loaded:
            await asyncio.sleep(30)
            if time.monotonic() - self._last_used > self.idle_unload_s:
                await self.worker.run(self._unload_sync)
                log.info("gemma unloaded after %ds idle", self.idle_unload_s)

    def _unload_sync(self) -> None:
        import mlx.core as mx
        self.model = self.tok = None
        self._prefix.clear()
        mx.clear_cache()

    # MARK: generation

    def _render(self, skill: str, user: str) -> list[int]:
        msgs = [{"role": "system", "content": SYSTEM[skill]}, {"role": "user", "content": user}]
        return self.tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=True, enable_thinking=False)

    def _prefix_cache(self, skill: str):
        """System-prompt tokens pre-filled into a reusable KV cache (None if the cache can't be trimmed)."""
        if skill in self._prefix:
            return self._prefix[skill]
        import mlx.core as mx
        from mlx_lm.models.cache import can_trim_prompt_cache, make_prompt_cache

        a, b = self._render(skill, "A"), self._render(skill, "B")
        n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        prefix = a[:n]
        cache = make_prompt_cache(self.model)
        if not can_trim_prompt_cache(cache) or n == 0:
            self._prefix[skill] = (prefix, None)
            return self._prefix[skill]
        self.model(mx.array(prefix)[None], cache=cache)
        mx.eval([c.state for c in cache])
        self._prefix[skill] = (prefix, cache)
        return self._prefix[skill]

    def _generate_sync(self, skill: str, user: str, max_tokens: int) -> Generation:
        from mlx_lm import stream_generate
        from mlx_lm.models.cache import trim_prompt_cache
        from mlx_lm.sample_utils import make_sampler

        ids = self._render(skill, user)
        prefix, cache = self._prefix_cache(skill)
        use_cache = cache is not None and ids[: len(prefix)] == prefix
        prompt = ids[len(prefix):] if use_cache else ids

        t = time.perf_counter()
        ttft = None
        text, n, tps = "", 0, 0.0
        try:
            for r in stream_generate(self.model, self.tok, prompt, max_tokens=max_tokens,
                                     sampler=make_sampler(temp=0.0),
                                     prompt_cache=cache if use_cache else None):
                if ttft is None:
                    ttft = (time.perf_counter() - t) * 1000
                text += r.text
                n += 1
                tps = r.generation_tps
        finally:
            if use_cache:   # rewind to just the system prompt for the next request
                extra = cache[0].offset - len(prefix)
                if extra > 0:
                    trim_prompt_cache(cache, extra)
        return Generation(text.strip(), ttft or 0.0, n, tps)

    async def generate(self, skill: str, user: str, max_tokens: int = 160) -> Generation:
        await self.ensure_loaded()
        self._last_used = time.monotonic()
        g = await self.worker.run(self._generate_sync, skill, user, max_tokens)
        self._last_used = time.monotonic()
        log.info("gemma %s: ttft=%.0fms tokens=%d %.0f tok/s", skill, g.ttft_ms, g.tokens, g.tps)
        return g

    async def generate_json(self, skill: str, user: str, max_tokens: int = 120) -> dict:
        g = await self.generate(skill, user, max_tokens)
        try:
            return parse_json(g.text)
        except ValueError:
            g = await self.generate(skill, user + "\n\nReply with the JSON object only.", max_tokens)
            return parse_json(g.text)

    # MARK: skills

    async def compose(self, task: str, context: str | None = None) -> str:
        user = task if not context else f"{task}\n\n(It will be typed into: {context})"
        return strip_wrappers((await self.generate("compose", user, max_tokens=220)).text)

    async def command(self, task: str) -> tuple[str, str]:
        d = await self.generate_json("command", task)
        return str(d.get("cmd") or "").strip(), str(d.get("why") or "").strip()

    async def answer(self, question: str, output: str) -> str:
        user = f"Question: {question}\n\nCommand output:\n{output[:3000]}"
        return strip_wrappers((await self.generate("answer", user, max_tokens=60)).text)

    async def fill(self, task: str, fields: dict[str, str]) -> dict[str, str]:
        listing = "\n".join(f"{fid}: {label}" for fid, label in fields.items())
        d = await self.generate_json("fill", f"Request: {task}\n\nFields:\n{listing}", max_tokens=200)
        return {k: str(v) for k, v in d.items() if k in fields and v not in (None, "")}

    async def rerank(self, task: str, done_so_far: str, options: list[str]) -> int | None:
        listing = "\n".join(f"{i}. {o}" for i, o in enumerate(options))
        d = await self.generate_json("rerank", f"Task: {task}\nDone so far: {done_so_far}\n\nOptions:\n{listing}")
        pick = d.get("pick")
        return pick if isinstance(pick, int) and 0 <= pick < len(options) else None


_FENCE = re.compile(r"^```(?:json|text)?\s*|\s*```$", re.MULTILINE)


def parse_json(text: str) -> dict:
    """Pull the first JSON object out of a reply, tolerating ```json fences and chatter."""
    cleaned = _FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(f"no JSON object in {text[:80]!r}")
    try:
        value = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as e:
        raise ValueError(str(e)) from e
    if not isinstance(value, dict):
        raise ValueError("JSON is not an object")
    return value


def strip_wrappers(text: str) -> str:
    """Drop fences and surrounding quotes the model sometimes adds."""
    t = _FENCE.sub("", text).strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'“":
        t = t[1:-1].strip()
    return t
