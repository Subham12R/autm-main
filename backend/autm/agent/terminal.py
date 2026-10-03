"""Headless command runner: no TTY, home folder, clean environment, 20 s limit, 8 KB of output."""

from __future__ import annotations

import asyncio
import os
import signal
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_S = 20.0
MAX_OUTPUT = 8 * 1024
SAFE_ENV_KEYS = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "SHELL")


@dataclass
class RunResult:
    code: int | None        # None if it timed out
    output: str
    truncated: bool


def _env() -> dict[str, str]:
    env = {k: os.environ[k] for k in SAFE_ENV_KEYS if k in os.environ}
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    env["TERM"] = "dumb"
    env["NO_COLOR"] = "1"
    env["PAGER"] = "cat"
    env["GIT_PAGER"] = "cat"
    return env                     # deliberately no AUTM_TOKEN / AUTM_PORT


async def run(cmd: str, timeout: float = TIMEOUT_S) -> RunResult:
    proc = await asyncio.create_subprocess_exec(
        "/bin/zsh", "-f", "-c", cmd,
        cwd=str(Path.home()), env=_env(),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,    # own process group, so a timeout kills the whole pipeline
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        code: int | None = proc.returncode
    except (asyncio.TimeoutError, asyncio.CancelledError):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await proc.wait()
        if asyncio.current_task() and asyncio.current_task().cancelling():
            raise
        out, code = b"", None
    text = out.decode("utf-8", "replace")
    return RunResult(code, text[:MAX_OUTPUT], len(text) > MAX_OUTPUT)
