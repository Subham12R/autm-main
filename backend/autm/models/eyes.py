"""Gemma's eyes: the same Gemma 4 checkpoint, loaded through mlx-vlm with its vision tower, to
answer questions about a screenshot ("what's on my screen", "explain this error").

Loaded only when you ask about the screen and unloaded after a few idle minutes (it's a second
copy of Gemma in memory while it's up). Runs on the shared model thread like everything else.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from .. import prompts
from .base import ModelWorker
from .gemma import MODEL_ID, clean_reply

log = logging.getLogger("autm.eyes")

IDLE_UNLOAD_S = 180


class GemmaEyes:
    def __init__(self, worker: ModelWorker, model_id: str = MODEL_ID, idle_unload_s: float = IDLE_UNLOAD_S):
        self.worker = worker
        self.model_id = model_id
        self.idle_unload_s = idle_unload_s
        self.model: Any = None
        self.processor: Any = None
        self._last_used = 0.0
        self._reaper: asyncio.Task | None = None

    @property
    def loaded(self) -> bool:
        return self.model is not None

    async def look(self, image: str, question: str, screen_text: str = "", max_tokens: int = 220) -> str:
        """Answer `question` about the screenshot at `image`. `screen_text` (OCR) helps with small text."""
        t = time.perf_counter()
        if not self.loaded:
            await self.worker.run(self._load_sync)
            log.info("eyes loaded in %.1fs", time.perf_counter() - t)
            if self._reaper is None or self._reaper.done():
                self._reaper = asyncio.create_task(self._reap_when_idle())
        self._last_used = time.monotonic()
        text = await self.worker.run(self._look_sync, image, question, screen_text, max_tokens)
        self._last_used = time.monotonic()
        log.info("eyes answered in %.1fs", time.perf_counter() - t)
        return clean_reply(text)

    async def see(self, image: str, system: str, prompt: str, max_tokens: int = 300) -> str:
        """Any prompt about a screenshot (Autopilot's turns): `system` and `prompt` go in as one user turn."""
        if not self.loaded:
            await self.worker.run(self._load_sync)
            if self._reaper is None or self._reaper.done():
                self._reaper = asyncio.create_task(self._reap_when_idle())
        self._last_used = time.monotonic()
        text = await self.worker.run(self._see_sync, image, f"{system}\n\n{prompt}", max_tokens)
        self._last_used = time.monotonic()
        return text

    def _see_sync(self, image: str, prompt: str, max_tokens: int) -> str:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template

        rendered = apply_chat_template(self.processor, self.model.config, prompt, num_images=1)
        out = generate(self.model, self.processor, rendered, [image], max_tokens=max_tokens, verbose=False,
                       temperature=0.0)
        return getattr(out, "text", str(out))

    def _load_sync(self) -> None:
        import warnings

        from mlx_vlm import load

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")          # audio feature-extractor notice; audio isn't used
            self.model, self.processor = load(self.model_id)

    def _look_sync(self, image: str, question: str, screen_text: str, max_tokens: int) -> str:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template

        prompt = prompts.look(question, screen_text)
        rendered = apply_chat_template(self.processor, self.model.config, prompt, num_images=1)
        out = generate(self.model, self.processor, rendered, [image], max_tokens=max_tokens, verbose=False,
                       temperature=0.0)
        return getattr(out, "text", str(out))

    async def _reap_when_idle(self) -> None:
        while self.loaded:
            await asyncio.sleep(30)
            if time.monotonic() - self._last_used > self.idle_unload_s:
                await self.worker.run(self._unload_sync)
                log.info("eyes unloaded after %ds idle", self.idle_unload_s)

    def _unload_sync(self) -> None:
        import mlx.core as mx
        self.model = self.processor = None
        mx.clear_cache()
