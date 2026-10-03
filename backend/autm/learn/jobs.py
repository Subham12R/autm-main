"""Run the trainer in its own process (so Laya keeps answering), then hot-swap the result."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

from .adapters import BASE, Adapters

log = logging.getLogger("autm.learn")


async def train(data: list[Path] | None = None, from_log: bool = True, epochs: int = 4,
                timeout: float = 30 * 60) -> dict:
    """`python -m autm.learn.train ...` in a subprocess; returns its result JSON."""
    cmd = [sys.executable, "-m", "autm.learn.train", "--epochs", str(epochs)]
    for path in data or []:
        cmd += ["--data", str(path)]
    if from_log:
        cmd.append("--from-log")
    log.info("training: %s", " ".join(cmd[2:]))
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                env=os.environ.copy())
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    for line in err.decode(errors="replace").splitlines()[-20:]:
        log.info("trainer: %s", line)
    lines = [ln for ln in out.decode(errors="replace").splitlines() if ln.strip().startswith("{")]
    if proc.returncode != 0 or not lines:
        return {"accepted": False, "version": None, "reason": f"training failed (exit {proc.returncode})"}
    return json.loads(lines[-1])


async def train_and_swap(laya: Any, data: list[Path] | None = None, from_log: bool = True) -> dict:
    """Train; if the new weights won, make them current and swap them into the running Laya."""
    result = await train(data, from_log)
    if result.get("accepted") and result.get("version"):
        adapters = Adapters()
        name = result["version"]
        adapters.set_current(name)
        await laya.use_adapter(adapters.path(name), name)
    return result


async def rollback(laya: Any) -> str:
    adapters = Adapters()
    name = adapters.previous()
    adapters.set_current(name)
    await laya.use_adapter(None if name == BASE else adapters.path(name), name)
    return name


def summary(result: dict) -> str:
    if result.get("accepted"):
        return f"Learned it ({result.get('reason', 'better')}); now on {result['version']}"
    return f"Kept my old skills: {result.get('reason', 'no improvement')}"
