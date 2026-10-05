"""Voice models kept only while they're in use: dropped after a few idle minutes (like Gemma), so
trying Parakeet or Kokoro once doesn't hold their memory for the rest of the day."""

from __future__ import annotations

import gc
import logging
import threading
import time
from typing import Any, Callable

log = logging.getLogger("autm.voice")

IDLE_S = 300


class IdleCache:
    def __init__(self, idle_s: float = IDLE_S):
        self.idle_s = idle_s
        self._items: dict[str, tuple[Any, float]] = {}
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None

    def get(self, key: str, load: Callable[[], Any]) -> Any:
        with self._lock:
            hit = self._items.get(key)
        value = hit[0] if hit else load()                 # loading can take seconds: outside the lock
        with self._lock:
            self._items[key] = (value, time.monotonic())
            self._arm()
        return value

    def __contains__(self, key: str) -> bool:
        with self._lock:
            return key in self._items

    def sweep(self) -> list[str]:
        now = time.monotonic()
        with self._lock:
            gone = [k for k, (_, used) in self._items.items() if now - used >= self.idle_s]
            for k in gone:
                del self._items[k]
            if self._items:
                self._arm()
        if gone:
            gc.collect()
            try:                                           # give MLX's buffers back too
                import mlx.core as mx
                mx.clear_cache()
            except Exception:
                pass
            log.info("unloaded %s after %ds idle", ", ".join(gone), self.idle_s)
        return gone

    def _arm(self) -> None:
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(self.idle_s + 1, self.sweep)
        self._timer.daemon = True
        self._timer.start()
