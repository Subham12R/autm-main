"""Clef-flash (Cloudflare, Apache-2.0): every decision Autm makes, on this Mac, zero-shot.

Clef reads a state (text, JSON, and screenshots) plus typed questions and returns a probability
for every allowed option in one forward pass. It never writes text; writing is the writer's job
(the cloud model or sign-in picked in Settings › Models). Same questions as the cloud brain
(`cloud.Decider`), which takes over when Clef can't load (too little memory, no download yet).

Measured on an M-series Mac: a 12-tool choice ~0.6 s, a screenshot (≤1024 px) with numbered
elements ~1-1.7 s, peak ~7 GB. On 16 GB Macs keep states short (MAX_TOKENS) and images ≤1024 px.

The model ships its own runner (`clef_mlx.py`, mlx-vlm); it's loaded from the pinned snapshot.
Shortlists and memory use hashed word vectors (`cloud.hashed_vectors`): no second model.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

from .base import ModelWorker
from .cloud import Decider, hashed_vectors, keyed, unkey

log = logging.getLogger("autm.clef")

MODEL_ID = "mlx-community/clef-flash-4bit"
REVISION = "b5adbe2c3a95200d4bf04a0727c8ec457157d5e1"      # pinned: its runner code comes with it
MAX_TOKENS = 4096          # state + questions; more costs memory (16k ≈ 8.6 GB) and seconds
IMAGE_SIDE = 1024          # longest screenshot side sent to the vision tower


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


def normalize(answers: dict) -> dict:
    """Clef says `confidence` where callers read `answer_confidence`; give both."""
    for a in answers.values():
        if isinstance(a, dict) and "confidence" in a:
            a.setdefault("answer_confidence", a["confidence"])
    return answers


class ClefDecider(Decider):
    def __init__(self, worker: ModelWorker, model_id: str = MODEL_ID, revision: str | None = REVISION):
        self.worker = worker
        self.embedder = self                  # shortlists ask for `decider.embedder`
        self.model_id = model_id
        self.revision = revision
        self.model: Any = None
        self.ready = asyncio.Event()
        self.label = "clef"

    async def load(self) -> None:
        if self.ready.is_set():
            return
        await self.worker.run(self._load_sync)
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

    async def embed(self, texts: list[str]):
        return hashed_vectors(texts)
