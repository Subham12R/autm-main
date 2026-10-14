"""A small sentence encoder (all-MiniLM-L6-v2, 4-bit MLX, ~20 MB): vectors for shortlists, the
element matcher and agent memory. ~10 ms per sentence; Clef makes the decisions.

On the requests from test sessions, the right tool is in its top 8 of ~100 every time, which is
what lets Clef choose from a short list (~0.5 s) instead of all of them (~4 s).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from .base import ModelWorker

log = logging.getLogger("autm.embedder")

MODEL_ID = "mlx-community/all-MiniLM-L6-v2-4bit"
DIM = 384
CACHE_MAX = 4000


class Embedder:
    def __init__(self, worker: ModelWorker, model_id: str = MODEL_ID):
        self.worker = worker
        self.model_id = model_id
        self.model: Any = None
        self.tokenizer: Any = None
        self._cache: dict[str, Any] = {}
        self.ready = asyncio.Event()

    async def load(self) -> None:
        if self.ready.is_set():
            return
        await self.worker.run(self._load_sync)
        self.ready.set()
        log.info("embedder ready")

    def _load_sync(self) -> None:
        from mlx_embeddings.utils import load

        self.model, self.tokenizer = load(self.model_id)

    async def embed(self, texts: list[str]):
        await self.ready.wait()
        return await self.worker.run(self._embed_sync, list(texts))

    def _embed_sync(self, texts: list[str]):
        import mlx.core as mx
        import numpy as np

        for s in texts:
            if s not in self._cache:
                ids = self.tokenizer.encode(s, return_tensors="mlx")
                self._cache[s] = np.asarray(self.model(ids).text_embeds[0].astype(mx.float32))
        if len(self._cache) > CACHE_MAX:            # labels churn per app; keep it bounded
            self._cache = {s: self._cache[s] for s in texts}
        return np.stack([self._cache[s] for s in texts]) if texts else np.zeros((0, DIM), np.float32)
