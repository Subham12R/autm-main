"""Qwen3.5-4B on this Mac: Autm's writer and its eyes, one model (Apache-2.0, natively multimodal).

  writer  compose, answers, chat, scripts, tool arguments, dictation cleanup (`LocalWriter`)
  eyes    questions about a screenshot of the window in front (`LocalEyes`)

Decisions never come here: Kev picks (models/kev.py) in one prefill, and Qwen only writes when something
has to be written: a tool's free-text argument the rules couldn't read, a reply, a summary. Thinking is
off (`enable_thinking=False`): these are short tasks and a reply should start at once.

4-bit MLX weights, ~2.9 GB on disk and in memory, through mlx-vlm on the one MLX thread. Loaded on first
use (or `prewarm` at start) and dropped after IDLE_S without a request. AUTM_BRAIN_MODEL picks another
mlx-vlm model; AUTM_EYES_MODEL gives the eyes their own (a Qwen3-VL, say) instead of sharing the writer's.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any

from .. import prompts
from .base import ModelWorker
from .writer import Generation, Writer

log = logging.getLogger("autm.local")

BRAIN = "mlx-community/Qwen3.5-4B-MLX-4bit"
IDLE_S = 20 * 60


def _strip_thinking(text: str) -> str:
    return re.sub(r"<think>.*?(?:</think>|$)", "", text or "", flags=re.S).strip()


class QwenModel:
    """One mlx-vlm model on the MLX thread: loaded once, unloaded when idle, every call through `worker`."""

    def __init__(self, worker: ModelWorker, repo: str | None = None):
        self.worker = worker
        self.repo = repo or os.environ.get("AUTM_BRAIN_MODEL") or BRAIN
        self.model: Any = None
        self.processor: Any = None
        self.config: Any = None
        self._loading: asyncio.Task | None = None
        self._last = time.monotonic()
        self._reaper: asyncio.Task | None = None

    @property
    def loaded(self) -> bool:
        return self.model is not None

    def prewarm(self) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        if not self.loaded and self._loading is None:
            self._loading = asyncio.create_task(self.ensure_loaded())

    async def ensure_loaded(self) -> None:
        if self.loaded:
            return
        if self._loading is not None and self._loading is not asyncio.current_task():
            await self._loading
            return
        try:
            await self.worker.run(self._load)
        finally:
            self._loading = None
        if self._reaper is None:
            self._reaper = asyncio.create_task(self._reap())

    def _load(self) -> None:
        from mlx_vlm import load
        from mlx_vlm.utils import load_config
        t = time.perf_counter()
        self.model, self.processor = load(self.repo)
        self.config = load_config(self.repo)
        log.info("%s loaded in %.1fs", self.repo, time.perf_counter() - t)

    async def unload(self) -> None:
        if self.loaded:
            await self.worker.run(self._unload)

    def _unload(self) -> None:
        import mlx.core as mx
        self.model = self.processor = self.config = None
        mx.clear_cache()
        log.info("%s unloaded after %d idle minutes", self.repo, IDLE_S // 60)

    async def _reap(self) -> None:
        while True:
            await asyncio.sleep(60)
            if self.loaded and time.monotonic() - self._last > IDLE_S:
                await self.unload()

    async def chat(self, system: str, user: str, images: list[str] | None = None, max_tokens: int = 200,
                   tools: list[dict] | None = None) -> str:
        await self.ensure_loaded()
        self._last = time.monotonic()
        return await self.worker.run(self._chat, system, user, images or [], max_tokens, tools)

    def _chat(self, system: str, user: str, images: list[str], max_tokens: int, tools: list[dict] | None) -> str:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template
        kw: dict[str, Any] = {"enable_thinking": False}
        if tools:
            kw["tools"] = tools
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        prompt = apply_chat_template(self.processor, self.config, messages, num_images=len(images), **kw)
        out = generate(self.model, self.processor, prompt, image=images or None, max_tokens=max_tokens,
                       temperature=0.0, verbose=False, enable_thinking=False)
        return _strip_thinking(getattr(out, "text", out) or "")


class LocalWriter(Writer):
    """The writer on Qwen3.5-4B. A failure raises; the task says what went wrong."""

    def __init__(self, qwen: QwenModel, terms: list[str] | None = None):
        self.qwen = qwen
        self.model_id = qwen.repo
        self.terms = terms or []
        self.calls = 0
        self.failures = 0

    @property
    def loaded(self) -> bool:
        return self.qwen.loaded

    def prewarm(self) -> None:
        self.qwen.prewarm()

    async def ensure_loaded(self) -> None:
        await self.qwen.ensure_loaded()

    async def unload(self) -> None:
        await self.qwen.unload()

    def _system(self, skill: str) -> str:
        system = prompts.GEMMA_SYSTEM.get(skill, prompts.GEMMA_SYSTEM["chat"])
        if self.terms:
            system += "\n\nSpell these as written: " + ", ".join(self.terms[:60])
        return system

    async def generate(self, skill: str, user: str, max_tokens: int = 160) -> Generation:
        t = time.perf_counter()
        try:
            text = await self.qwen.chat(self._system(skill), user, max_tokens=max(max_tokens, 64))
        except Exception as e:
            self.failures += 1
            log.warning("writing %s failed (%s)", skill, type(e).__name__)
            raise
        self.calls += 1
        ms = (time.perf_counter() - t) * 1000
        log.info("wrote %s in %.0fms", skill, ms)
        return Generation(text, ms, len(text.split()), 0.0)

    async def tool_calls(self, request: str, declarations: list[dict], context: str = "",
                         max_tokens: int = 220) -> list[tuple[str, dict]]:
        system = prompts.GEMMA_SYSTEM["tools"] + (f"\n\n{context}" if context else "")
        t = time.perf_counter()
        try:
            text = await self.qwen.chat(system, request, max_tokens=max(max_tokens, 128), tools=declarations)
        except Exception as e:
            self.failures += 1
            log.warning("tool calls failed (%s)", type(e).__name__)
            raise
        calls = parse_tool_calls(text)
        log.info("tool calls in %.0fms: %s", (time.perf_counter() - t) * 1000, [c[0] for c in calls])
        return calls


class LocalEyes:
    """Screen understanding: the screenshot plus the OCR'd text, on the writer's model (or AUTM_EYES_MODEL's)."""

    remote = False

    def __init__(self, qwen: QwenModel):
        self.qwen = qwen

    @property
    def loaded(self) -> bool:
        return self.qwen.loaded

    async def unload(self) -> None:
        await self.qwen.unload()

    async def look(self, image: str, question: str, screen_text: str = "", max_tokens: int = 220) -> str:
        return await self.qwen.chat(prompts.GEMMA_SYSTEM["chat"], prompts.look(question, screen_text), [image],
                                    max_tokens=max(max_tokens, 128))

    async def see(self, image: str, system: str, prompt: str, max_tokens: int = 300) -> str:
        return await self.qwen.chat(system, prompt, [image], max_tokens=max(max_tokens, 200))


# MARK: Qwen's tool calls

_BLOCK = re.compile(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", re.S)
_FUNCTION = re.compile(r"<function=([\w.\-]+)>(.*?)(?:</function>|$)", re.S)
_PARAM = re.compile(r"<parameter=([\w.\-]+)>\s*(.*?)\s*(?:</parameter>|(?=<parameter=)|$)", re.S)


def parse_tool_calls(text: str) -> list[tuple[str, dict[str, Any]]]:
    """Every call in a Qwen reply, in order: the XML form Qwen3.5's template asks for
    (<tool_call><function=name><parameter=key>value</parameter></function></tool_call>), the JSON form older
    Qwens use ({"name": ..., "arguments": {...}}), or a bare JSON call with no markers."""
    text = _strip_thinking(text)
    blocks = _BLOCK.findall(text) or [text]
    calls: list[tuple[str, dict[str, Any]]] = []
    for block in blocks:
        fns = _FUNCTION.findall(block)
        if fns:
            calls += [(name, {k: _value(v) for k, v in _PARAM.findall(body)}) for name, body in fns]
            continue
        for obj in _json_objects(block):
            name = obj.get("name")
            args = obj.get("arguments", obj.get("parameters", {}))
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if isinstance(name, str) and isinstance(args, dict):
                calls.append((name, args))
    return calls


def _value(raw: str) -> Any:
    raw = raw.strip()
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


def _json_objects(text: str) -> list[dict]:
    """Top-level JSON objects in `text`, in order."""
    out, depth, start, in_str, esc = [], 0, -1, False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str, esc = True, False
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                try:
                    v = json.loads(text[start:i + 1])
                    if isinstance(v, dict):
                        out.append(v)
                except json.JSONDecodeError:
                    pass
    return out


async def load_local(writer: bool = True) -> tuple[Any, LocalWriter | None]:
    """For the dev benchmarks: Kev (loaded) and the writer (loaded, or None), as the app runs them."""
    from .kev import KevDecider
    worker = ModelWorker()
    kev = KevDecider(worker)
    await kev.load()
    w = LocalWriter(QwenModel(worker)) if writer else None
    if w is not None:
        await w.ensure_loaded()
    return kev, w
