"""Terminal panes the agent (and you) can share: tmux when it's installed, a built-in equivalent when not.

tmux (the default here: `brew install tmux`):
  Autm's sessions live on their own tmux server (`tmux -L autm`), so they're separate from yours,
  they keep running when Autm quits or restarts, and you can attach to any of them from your own
  terminal (`tmux -L autm attach -t autm`, or "attach the terminal" opens it for you) and detach
  again without stopping anything. Panes split right or below, sessions are named.

built-in (no tmux): the same calls on pseudo-terminals Autm keeps itself. Splits are separate
  panes in one session, attach shows the output instead of a live terminal, and sessions end
  when Autm quits (that persistence is what tmux adds).

Every command the agent runs here goes through the terminal policy first (agent/policy.py:
read-only runs, the rest asks you, dangerous ones never run), and output is redacted before it's
shown or logged.
"""

from __future__ import annotations

import asyncio
import os
import pty
import re
import select
import shlex
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

SOCKET = "autm"
DEFAULT_SESSION = "autm"
RUN_TIMEOUT = 30.0
POLL_S = 0.1
HISTORY = 2000                          # lines kept per pane (built-in) / read back (tmux)


@dataclass
class Pane:
    id: str                              # tmux "%3", built-in "b1"
    session: str
    command: str = ""                    # what's running in it now (tmux pane_current_command)


@dataclass
class Ran:
    output: str
    exit_code: int | None                # None: still running when the wait ended
    pane: str


class TerminalError(RuntimeError):
    pass


_MARK = "__autm_done"


def _marker(token: str) -> re.Pattern:
    return re.compile(rf"^{_MARK}:(\d+):{token}$", re.M)


def _wrap(command: str, token: str) -> str:
    # printf, not echo, so the line the shell echoes back ("…$?…") never matches the finished marker
    return f"{command}; printf '\\n{_MARK}:%s:{token}\\n' $?"


def _between(text: str, command: str, token: str) -> tuple[str, int | None]:
    m = _marker(token).search(text)
    if not m:
        return text, None
    before = text[: m.start()]
    # drop everything up to and including the echoed command line
    i = before.rfind(_MARK)                # the echoed wrapper line contains the marker literal
    if i >= 0:
        before = before[before.find("\n", i) + 1:] if "\n" in before[i:] else ""
    return before.strip("\n"), int(m.group(1))


# MARK: tmux

class Tmux:
    kind = "tmux"
    persistent = True

    def __init__(self, socket: str = SOCKET, exe: str | None = None):
        self.exe = exe or shutil.which("tmux") or "tmux"
        self.socket = socket

    async def _tmux(self, *args: str, check: bool = True) -> str:
        p = await asyncio.create_subprocess_exec(self.exe, "-L", self.socket, *args, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.PIPE)
        out, err = await p.communicate()
        if check and p.returncode != 0:
            raise TerminalError((err.decode(errors="replace") or out.decode(errors="replace")).strip()[:200])
        return out.decode(errors="replace")

    async def sessions(self) -> list[str]:
        out = await self._tmux("list-sessions", "-F", "#{session_name}", check=False)
        return [s for s in out.splitlines() if s and "no server" not in s and "error" not in s.lower()]

    async def panes(self, session: str | None = None) -> list[Pane]:
        target = ["-t", session] if session else ["-a"]
        out = await self._tmux("list-panes", *target, "-F", "#{pane_id}\t#{session_name}\t#{pane_current_command}",
                               check=False)
        panes = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) == 3 and parts[0].startswith("%"):
                panes.append(Pane(parts[0], parts[1], parts[2]))
        return panes

    async def open(self, session: str = DEFAULT_SESSION, split: str | None = None, cwd: str | None = None) -> Pane:
        """A new session (or a new pane split right / below in an existing one)."""
        cwd = cwd or str(Path.home())
        if session not in await self.sessions():
            out = await self._tmux("new-session", "-d", "-s", session, "-x", "200", "-y", "50", "-c", cwd,
                                   "-P", "-F", "#{pane_id}")
            await self._tmux("set-option", "-t", session, "history-limit", str(HISTORY), check=False)
            return Pane(out.strip(), session)
        if split is None:
            panes = await self.panes(session)
            return panes[-1]
        flag = "-h" if split in ("right", "h", "horizontal", "side") else "-v"
        out = await self._tmux("split-window", flag, "-t", session, "-c", cwd, "-P", "-F", "#{pane_id}")
        return Pane(out.strip(), session)

    async def send_keys(self, pane: str, keys: str, literal: bool = False) -> None:
        if literal:
            await self._tmux("send-keys", "-t", pane, "-l", keys)
        else:
            await self._tmux("send-keys", "-t", pane, *keys.split())

    async def read(self, pane: str, lines: int = 200) -> str:
        out = await self._tmux("capture-pane", "-p", "-J", "-t", pane, "-S", f"-{max(1, lines)}")
        return out.rstrip("\n")

    async def run(self, pane: str, command: str, timeout: float = RUN_TIMEOUT) -> Ran:
        token = uuid.uuid4().hex[:8]
        await self.send_keys(pane, _wrap(command, token), literal=True)
        await self.send_keys(pane, "Enter")
        deadline = time.monotonic() + timeout
        text = ""
        while time.monotonic() < deadline:
            text = await self.read(pane, HISTORY)
            if _marker(token).search(text):
                break
            await asyncio.sleep(POLL_S)
        out, code = _between(text, command, token)
        return Ran(out, code, pane)

    async def close(self, pane: str | None = None, session: str | None = None) -> None:
        if pane:
            await self._tmux("kill-pane", "-t", pane, check=False)
        elif session:
            await self._tmux("kill-session", "-t", session, check=False)

    def attach_command(self, session: str = DEFAULT_SESSION) -> list[str]:
        return [self.exe, "-L", self.socket, "attach", "-t", session]

    async def detach(self, session: str = DEFAULT_SESSION) -> None:
        await self._tmux("detach-client", "-s", session, check=False)

    async def watched(self, session: str = DEFAULT_SESSION) -> bool:
        """Whether a terminal window is attached (else the session runs where nobody can see it)."""
        return bool((await self._tmux("list-clients", "-t", session, check=False)).strip())


# MARK: built-in

@dataclass
class _Proc:
    pane: Pane
    pid: int
    fd: int
    buffer: list[str] = field(default_factory=list)


class Builtin:
    """No tmux: a login shell per pane on a pseudo-terminal, read back like capture-pane."""
    kind = "builtin"
    persistent = False

    def __init__(self) -> None:
        self.procs: dict[str, _Proc] = {}
        self._n = 0

    async def sessions(self) -> list[str]:
        return sorted({p.pane.session for p in self.procs.values()})

    async def panes(self, session: str | None = None) -> list[Pane]:
        return [p.pane for p in self.procs.values() if session is None or p.pane.session == session]

    async def open(self, session: str = DEFAULT_SESSION, split: str | None = None, cwd: str | None = None) -> Pane:
        existing = await self.panes(session)
        if existing and split is None:
            return existing[-1]
        # spawn, not fork: the backend is multi-threaded (the model thread), where forkpty can deadlock
        fd, slave = pty.openpty()
        proc = subprocess.Popen(["/bin/zsh", "-f"], stdin=slave, stdout=slave, stderr=slave, cwd=cwd or str(Path.home()),
                                env={**os.environ, "TERM": "dumb", "PS1": "$ "}, start_new_session=True, close_fds=True)
        os.close(slave)
        self._n += 1
        pane = Pane(f"b{self._n}", session)
        self.procs[pane.id] = _Proc(pane, proc.pid, fd)
        return pane

    def _drain(self, p: _Proc) -> None:
        while True:
            r, _, _ = select.select([p.fd], [], [], 0)
            if not r:
                return
            try:
                chunk = os.read(p.fd, 65536).decode(errors="replace")
            except OSError:
                return
            if not chunk:
                return
            p.buffer.append(chunk.replace("\r\n", "\n").replace("\r", ""))
            joined = "".join(p.buffer)
            p.buffer = [joined[-200_000:]]

    def _proc(self, pane: str) -> _Proc:
        if pane not in self.procs:
            raise TerminalError(f"no pane {pane}")
        return self.procs[pane]

    async def send_keys(self, pane: str, keys: str, literal: bool = False) -> None:
        p = self._proc(pane)
        if literal:
            data = keys
        else:
            names = {"Enter": "\n", "C-c": "\x03", "C-d": "\x04", "C-z": "\x1a", "Escape": "\x1b", "Tab": "\t",
                     "Up": "\x1b[A", "Down": "\x1b[B", "C-l": "\x0c"}
            data = "".join(names.get(k, k) for k in keys.split())
        os.write(p.fd, data.encode())

    async def read(self, pane: str, lines: int = 200) -> str:
        p = self._proc(pane)
        await asyncio.sleep(0.05)
        self._drain(p)
        return "\n".join("".join(p.buffer).splitlines()[-lines:])

    async def run(self, pane: str, command: str, timeout: float = RUN_TIMEOUT) -> Ran:
        token = uuid.uuid4().hex[:8]
        await self.send_keys(pane, _wrap(command, token) + "\n", literal=True)
        deadline = time.monotonic() + timeout
        text = ""
        while time.monotonic() < deadline:
            text = await self.read(pane, HISTORY)
            if _marker(token).search(text):
                break
            await asyncio.sleep(POLL_S)
        out, code = _between(text, command, token)
        return Ran(out, code, pane)

    async def close(self, pane: str | None = None, session: str | None = None) -> None:
        for pid_ in [pane] if pane else [k for k, p in self.procs.items() if p.pane.session == session]:
            p = self.procs.pop(pid_, None)
            if p:
                try:
                    os.kill(p.pid, 9)
                    os.close(p.fd)
                    os.waitpid(p.pid, os.WNOHANG)            # reap it (no zombie shells left behind)
                except OSError:
                    pass

    def attach_command(self, session: str = DEFAULT_SESSION) -> list[str]:
        return []

    async def detach(self, session: str = DEFAULT_SESSION) -> None:
        return None

    async def watched(self, session: str = DEFAULT_SESSION) -> bool:
        return True                                          # its output shows in the notch


_MUX: Tmux | Builtin | None = None


def mux() -> Tmux | Builtin:
    """tmux when installed (sessions outlive Autm), else the built-in one."""
    global _MUX
    if _MUX is None:
        _MUX = Tmux() if shutil.which("tmux") or Path("/opt/homebrew/bin/tmux").exists() else Builtin()
        if isinstance(_MUX, Tmux) and not shutil.which("tmux"):
            _MUX.exe = "/opt/homebrew/bin/tmux"              # the app's PATH may not include Homebrew
    return _MUX


async def attach(session: str = DEFAULT_SESSION, app: str | None = None) -> str:
    """Open your terminal attached to the session (tmux only). Ghostty, iTerm or Terminal."""
    m = mux()
    cmd = m.attach_command(session)
    if not cmd:
        return "There's no tmux, so there's nothing to attach to; I'll show the output here instead"
    line = " ".join(shlex.quote(c) for c in cmd)
    from .agent import osa
    if app in (None, "ghostty") and Path("/Applications/Ghostty.app").exists():
        p = await asyncio.create_subprocess_exec("open", "-na", "Ghostty", "--args", "-e", *cmd)
        await p.wait()
        return f"Attached Ghostty to “{session}”"
    await osa.run(f'tell application "Terminal" to do script "{line}"\ntell application "Terminal" to activate')
    return f"Attached Terminal to “{session}”"


__all__ = ["Tmux", "Builtin", "Pane", "Ran", "TerminalError", "mux", "attach"]
