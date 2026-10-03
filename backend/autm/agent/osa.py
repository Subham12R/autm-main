"""Run AppleScript / JXA and open URLs. Child processes of the app count as Autm for macOS
permissions, so the "Autm wants to control Spotify" prompt appears once per app.

Only fixed templates from adapters run here; user text goes in through `quote()`.
"""

from __future__ import annotations

import asyncio

TIMEOUT_S = 10.0


class OsaError(Exception):
    def __init__(self, message: str, not_allowed: bool = False):
        super().__init__(message)
        self.not_allowed = not_allowed


def quote(text: str) -> str:
    """AppleScript string literal."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


async def run(script: str, language: str = "AppleScript", timeout: float = TIMEOUT_S) -> str:
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/osascript", "-l", language, "-e", script,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise OsaError("the app didn't answer in time")
    if proc.returncode != 0:
        msg = err.decode("utf-8", "replace").strip()
        # -1743: not authorised to send Apple events; -600: app isn't running
        raise OsaError(msg or "script failed", not_allowed="-1743" in msg)
    return out.decode("utf-8", "replace").strip()


async def open_url(url: str) -> None:
    proc = await asyncio.create_subprocess_exec("/usr/bin/open", url, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise OsaError(err.decode("utf-8", "replace").strip() or f"couldn't open {url}")
