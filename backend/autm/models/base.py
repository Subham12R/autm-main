"""Shared plumbing for the local models: one MLX thread, and per-stage timings."""

from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from typing import Any, Callable, TypeVar

T = TypeVar("T")
log = logging.getLogger("autm.models")


class ModelWorker:
    """Every MLX call (load, predict, generate) runs on this one thread.

    MLX GPU work isn't safe to run concurrently, and models must be used from the thread
    that loaded them; one worker keeps that true while the asyncio server stays responsive.
    """

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mlx")

    async def run(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, partial(fn, *args, **kwargs))


class Timings:
    """Collects how long each stage of a task took; logged as one line at the end."""

    def __init__(self) -> None:
        self.stages: list[tuple[str, float]] = []
        self._start = time.perf_counter()

    @contextmanager
    def stage(self, name: str):
        t = time.perf_counter()
        try:
            yield
        finally:
            self.stages.append((name, (time.perf_counter() - t) * 1000))

    def add(self, name: str, ms: float) -> None:
        self.stages.append((name, ms))

    @property
    def total_ms(self) -> float:
        return (time.perf_counter() - self._start) * 1000

    def summary(self) -> str:
        parts = " ".join(f"{name}={ms:.0f}ms" for name, ms in self.stages)
        return f"{parts} total={self.total_ms:.0f}ms"
