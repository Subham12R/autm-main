"""A small MCP client over stdio, for computer-use-mcp (github.com/domdomegg/computer-use-mcp).

computer-use-mcp exposes one tool, `computer`, shaped like Anthropic's computer-use tool: key, type,
mouse_move, left_click, double_click, right_click, left_click_drag, scroll, get_screenshot,
get_cursor_position. Autopilot can drive the Mac through it instead of Autm's own controls (Settings ›
Skills › Autopilot › Driver). It runs as `npx -y computer-use-mcp`, a child of the backend, so macOS
counts it as Autm for Accessibility.

The wire format is JSON-RPC 2.0, one message per line. Only what Autopilot needs is here: initialize,
tools/call, and polite answers to the server's own requests.
"""

from __future__ import annotations

import asyncio
import glob
import json
import logging
import math
import os
import shutil
from pathlib import Path
from typing import Any

log = logging.getLogger("autm.mcp")

PACKAGE = "computer-use-mcp"
START_TIMEOUT_S = 120          # the first run downloads the package (nut.js, sharp)
CALL_TIMEOUT_S = 20

# where Node usually lives when the app was opened from Finder (no shell PATH)
_NODE_DIRS = ["/opt/homebrew/bin", "/usr/local/bin", "~/.volta/bin", "~/.bun/bin",
              "~/.local/share/fnm/aliases/default/bin", "~/Library/Application Support/fnm/aliases/default/bin",
              "~/.nvm/versions/node/*/bin", "~/.local/state/fnm_multishells/*/bin"]


class McpError(Exception):
    pass


def find_npx() -> str | None:
    """npx on PATH, else in the usual Node installs, else whatever a login shell finds."""
    if found := shutil.which("npx"):
        return found
    for pattern in _NODE_DIRS:
        for d in sorted(glob.glob(os.path.expanduser(pattern)), reverse=True):    # newest nvm version first
            if os.access(p := os.path.join(d, "npx"), os.X_OK):
                return p
    return None


async def find_npx_with_shell() -> str | None:
    if found := find_npx():
        return found
    shell = os.environ.get("SHELL", "/bin/zsh")
    try:
        p = await asyncio.create_subprocess_exec(shell, "-lic", "command -v npx", stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(p.communicate(), 5)
    except (OSError, TimeoutError):
        return None
    path = out.decode().strip().splitlines()[-1] if out.strip() else ""
    return path if path and os.access(path, os.X_OK) else None


def status() -> str:
    """For Settings: ready, or what's missing."""
    npx = find_npx()
    return f"Ready (runs {PACKAGE} with {npx})" if npx else "Needs Node.js: install it (nodejs.org or Homebrew) to use computer-use-mcp"


def api_scale(width: float, height: float) -> float:
    """computer-use-mcp shrinks the screen to fit Claude's image limits (1568 px long edge, 1.15 MP) and scales
    coordinates back up by the inverse; points sent to it have to be in that smaller space."""
    long_edge = 1568 / max(width, height) if max(width, height) > 1568 else 1.0
    pixels = math.sqrt(1.15 * 1024 * 1024 / (width * height)) if width * height > 1.15 * 1024 * 1024 else 1.0
    return min(long_edge, pixels)


class McpClient:
    def __init__(self, argv: list[str]):
        self.argv = argv
        self.proc: asyncio.subprocess.Process | None = None
        self._next = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._reader: asyncio.Task | None = None
        self.tools: list[str] = []

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self) -> None:
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join([str(Path(self.argv[0]).parent), env.get("PATH", "/usr/bin:/bin")])
        env.pop("AUTM_TOKEN", None)                       # the server never needs Autm's own secret
        self.proc = await asyncio.create_subprocess_exec(*self.argv, stdin=asyncio.subprocess.PIPE,
                                                         stdout=asyncio.subprocess.PIPE,
                                                         stderr=asyncio.subprocess.DEVNULL, env=env,
                                                         limit=32 * 1024 * 1024)   # screenshots are big lines
        self._reader = asyncio.create_task(self._read())
        await self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "autm", "version": "1"}}, timeout=START_TIMEOUT_S)
        await self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        listed = await self.request("tools/list", {})
        self.tools = [t.get("name", "") for t in listed.get("tools", [])]
        log.info("%s ready: tools %s", PACKAGE, self.tools)

    async def call(self, name: str, arguments: dict[str, Any], timeout: float = CALL_TIMEOUT_S) -> dict:
        result = await self.request("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
        if result.get("isError"):
            text = " ".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
            raise McpError(text.strip() or "the tool failed")
        return result

    async def request(self, method: str, params: dict, timeout: float = CALL_TIMEOUT_S) -> dict:
        if not self.alive:
            raise McpError(f"{PACKAGE} isn't running")
        self._next += 1
        rid = self._next
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting[rid] = fut
        await self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._waiting.pop(rid, None)

    async def _send(self, msg: dict) -> None:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write((json.dumps(msg) + "\n").encode())
        await self.proc.stdin.drain()

    async def _read(self) -> None:
        assert self.proc and self.proc.stdout
        try:
            while line := await self.proc.stdout.readline():
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue                                 # npx's own chatter
                if "method" in msg and "id" in msg:          # the server asks us something (ping, roots)
                    reply = {"jsonrpc": "2.0", "id": msg["id"]}
                    reply |= {"result": {}} if msg["method"] == "ping" else \
                        {"error": {"code": -32601, "message": "not supported"}}
                    await self._send(reply)
                    continue
                fut = self._waiting.get(msg.get("id"))
                if fut and not fut.done():
                    if "error" in msg:
                        fut.set_exception(McpError(str(msg["error"].get("message", "error"))))
                    else:
                        fut.set_result(msg.get("result") or {})
        finally:
            for fut in self._waiting.values():
                if not fut.done():
                    fut.set_exception(McpError(f"{PACKAGE} stopped"))

    async def close(self) -> None:
        if self.alive:
            assert self.proc
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 3)
            except TimeoutError:
                self.proc.kill()
        if self._reader:
            self._reader.cancel()


_shared: McpClient | None = None
_lock = asyncio.Lock()


async def computer() -> McpClient:
    """The running computer-use-mcp, started on first use and restarted if it died."""
    global _shared
    async with _lock:
        if _shared and _shared.alive:
            return _shared
        command = os.environ.get("AUTM_MCP_COMMAND")              # e.g. "node /path/to/computer-use-mcp/dist/main.js"
        if command:
            argv = command.split()
        else:
            npx = await find_npx_with_shell()
            if not npx:
                raise McpError("computer-use-mcp needs Node.js. Install it, or switch Autopilot back to Autm's driver")
            argv = [npx, "-y", PACKAGE]
        client = McpClient(argv)
        try:
            await client.start()
        except Exception:
            await client.close()
            raise
        if "computer" not in client.tools:
            await client.close()
            raise McpError(f"{PACKAGE} has no `computer` tool")
        _shared = client
        return client


async def shutdown() -> None:
    global _shared
    if _shared:
        await _shared.close()
        _shared = None
