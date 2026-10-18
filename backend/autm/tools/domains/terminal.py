"""The agent's terminal: open a pane, run a command, read what it printed, send keys, close it.

Panes live on Autm's own tmux server when tmux is installed (autm/terminal.py), so they survive
Autm restarting and you can attach to them from your own terminal. Commands pass the terminal policy:
read-only ones run, anything that changes things asks you in the notch first, dangerous ones never run.
Output is redacted before it reaches the notch.
"""

from __future__ import annotations

import re

from ... import guard
from ...agent.policy import Verdict, check_command
from ...terminal import DEFAULT_SESSION, TerminalError, attach, mux
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure

_current: dict[str, str] = {}          # session -> the pane last used there
SHOW_LINES = 12


NOT_NAMES = {"terminal", "session", "tmux", "the", "my", "shell", "pane", "it", "me", "a", "autm"}


def _session(ctx: Ctx) -> str:
    s = str(ctx.group("session") or "").strip()
    if s.lower() in NOT_NAMES:
        s = ""
    return re.sub(r"[^\w.-]", "-", s)[:40] or DEFAULT_SESSION


async def _pane(ctx: Ctx, session: str) -> str:
    if pane := str(ctx.args.get("pane") or "").strip():
        return pane
    if session in _current and any(p.id == _current[session] for p in await mux().panes(session)):
        return _current[session]
    p = await mux().open(session)
    _current[session] = p.id
    return p.id


def _tail(text: str, n: int = SHOW_LINES) -> str:
    lines = [l for l in guard.redact(text).splitlines() if l.strip()]
    return "\n".join(lines[-n:]) or "(no output)"


async def open_pane(ctx: Ctx) -> str:
    session = _session(ctx)
    split = ctx.args.get("split")
    split = split if split in ("right", "below") else ("right" if re.search(r"\b(?:side|right|vertical)", ctx.task, re.I)
                                                        else "below" if re.search(r"\b(?:below|under|horizontal|split)", ctx.task, re.I) else None)
    m = mux()
    had = session in await m.sessions()
    p = await m.open(session, split=split if had else None)
    _current[session] = p.id
    where = f"a new pane {split} in “{session}”" if had and split else f"terminal session “{session}”"
    if m.persistent and not await m.watched(session):      # it used to open in a session nobody could see
        await attach(session)
        return f"Opened {where} in a terminal window"
    return f"Opened {where}" + ("" if m.persistent else " (built in: it ends when Autm quits)")


async def run_command(ctx: Ctx) -> str:
    cmd = str(ctx.group("command") or "").strip()
    if not cmd:
        raise WidgetFailure("Which command should I run?")
    check = check_command(cmd)
    if check.verdict == Verdict.BLOCK:
        raise WidgetFailure(f"I won't run that: it {check.reason}")
    if check.verdict == Verdict.CONFIRM and not await ctx.confirm(f"Run “{cmd[:60]}”?", f"It {check.reason}"):
        return "Okay, I didn't run it"
    session = _session(ctx)
    pane = await _pane(ctx, session)
    await ctx.progress(f"Running {cmd[:30]}")
    try:
        r = await mux().run(pane, cmd, timeout=float(ctx.args.get("timeout") or 30))
    except TerminalError as e:
        raise WidgetFailure(f"The terminal didn't take it: {e}")
    if r.exit_code is None:
        return f"Still running in {session} after 30 s. So far:\n{_tail(r.output)}"
    status = "" if r.exit_code == 0 else f" (exit {r.exit_code})"
    return f"Ran {cmd[:40]}{status}:\n{_tail(r.output)}"


async def read_output(ctx: Ctx) -> str:
    session = _session(ctx)
    pane = await _pane(ctx, session)
    return _tail(await mux().read(pane, int(ctx.args.get("lines") or 200)), int(ctx.args.get("lines") or SHOW_LINES))


KEYS = {"ctrl c": "C-c", "control c": "C-c", "interrupt": "C-c", "ctrl d": "C-d", "ctrl z": "C-z", "escape": "Escape",
        "enter": "Enter", "return": "Enter", "tab": "Tab", "up": "Up", "down": "Down", "q": "q", "y": "y", "n": "n"}


async def send_keys(ctx: Ctx) -> str:
    raw = str(ctx.group("keys") or "").strip().lower()
    if not raw:
        m = re.search(r"\b(ctrl[- ]?c|control[- ]?c|interrupt|ctrl[- ]?d|ctrl[- ]?z|escape|enter|return|tab)\b", ctx.task, re.I)
        raw = m.group(1).lower().replace("-", " ") if m else ""
    keys = KEYS.get(raw.replace("-", " "))
    if not keys:
        raise WidgetFailure("Which key? Ctrl-C, Ctrl-D, Escape, Enter, Tab, an arrow, or q / y / n")
    session = _session(ctx)
    await mux().send_keys(await _pane(ctx, session), keys)
    return f"Pressed {keys} in {session}"


async def close_pane(ctx: Ctx) -> str:
    session = _session(ctx)
    m = mux()
    if re.search(r"\b(?:session|everything|all)\b", ctx.task, re.I) or not ctx.args.get("pane") and session not in _current:
        await m.close(session=session)
        _current.pop(session, None)
        return f"Closed the terminal session “{session}”"
    pane = await _pane(ctx, session)
    await m.close(pane=pane)
    _current.pop(session, None)
    return f"Closed that pane in “{session}”"


async def list_sessions(ctx: Ctx) -> str:
    m = mux()
    sessions = await m.sessions()
    if not sessions:
        return "No terminal sessions open"
    parts = []
    for s in sessions:
        panes = await m.panes(s)
        parts.append(f"{s}: {len(panes)} pane{'s' if len(panes) != 1 else ''}"
                     + (f" ({', '.join(p.command for p in panes if p.command)})" if any(p.command for p in panes) else ""))
    return "; ".join(parts)


async def attach_session(ctx: Ctx) -> str:
    session = _session(ctx)
    if session not in await mux().sessions():
        await mux().open(session)
    return await attach(session)


async def detach_session(ctx: Ctx) -> str:
    session = _session(ctx)
    await mux().detach(session)
    return f"Detached from “{session}”; it keeps running"


S = Param("session", description="the terminal session's name, if said")
DOMAIN = "panes"                 # not "terminal": that one is the one-shot question skill (terminal.ask)

TOOLS = [
    Tool("terminal.open", "open a terminal pane or split one", open_pane,
         [S, Param("split", description="split the pane right or below", enum=["right", "below"])], risk="local", domain=DOMAIN,
         needs=r"\b(?:terminal|pane|shell|tmux|split)",
         examples=(["open a terminal pane", "split the terminal to the right", "new terminal session called build",
                    "open a shell", "split the pane below", "start a tmux session", "open another terminal pane",
                    "make a new terminal session"], ["give me a second shell next to this one"])),
    Tool("terminal.run", "run a command in the terminal pane", run_command,
         [Param("command", description="the exact shell command", required=True), S], risk="local",
         triggers=[r"^(?:please )?(?:run|execute) (?P<command>.+?) in (?:the |my )?(?:(?P<session>[\w-]+) )?(?:terminal|pane|shell|session)$",
                   r"^in (?:the |my )?(?:terminal|pane|shell),? (?:run|execute) (?P<command>.+)$"], domain=DOMAIN,
         needs=r"\b(?:run|execute|start|launch)\b.*\b(?:command|terminal|pane|shell|script|npm|git|make|python|ls)",
         examples=(["run ls in the terminal", "run npm test in the pane", "execute git status in the terminal",
                    "run make build in the build session", "run the command pwd", "in the terminal run python --version",
                    "run ls -la in the shell", "execute uptime in the terminal"], ["kick off the tests in my build pane"])),
    Tool("terminal.read", "read what the terminal pane printed", read_output, [S, Param("lines", "integer", "how many lines")],
         risk="read", domain=DOMAIN, needs=r"\b(?:read|show|what|output|printed|say|says|log)\b",
         examples=(["what did the terminal print", "read the terminal output", "show me the last lines in the pane",
                    "what does the build session say", "read the pane", "show the terminal output",
                    "what's in the terminal", "read the last 20 lines of the terminal"], ["did my build finish"])),
    Tool("terminal.keys", "send a key to the terminal pane (ctrl-c, enter, escape)", send_keys,
         [Param("keys", description="the key: ctrl c, ctrl d, escape, enter, tab, up, down, q, y, n", required=True), S],
         risk="local", domain=DOMAIN, needs=r"\b(?:ctrl|control|interrupt|escape|enter|return|press|send|key)",
         triggers=[r"^(?:send|press|hit) (?P<keys>ctrl[- ]?[cdz]|control[- ]?c|escape|enter|return|tab|up|down) "
                   r"(?:to|in) (?:the |my )?(?:(?P<session>[\w-]+) )?(?:terminal|pane|shell|session)$",
                   r"^interrupt (?:the |my )?(?:(?P<session>[\w-]+) )?(?:terminal|pane|shell|session)$"],
         examples=(["send ctrl c to the terminal", "interrupt the terminal", "press enter in the pane",
                    "send escape to the terminal", "press ctrl d in the shell", "hit tab in the terminal",
                    "send q to the pane", "press up in the terminal"], ["stop whatever's running in the build pane"])),
    Tool("terminal.close", "close a terminal pane or session", close_pane, [S, Param("pane", description="the pane id")],
         risk="local", domain=DOMAIN, needs=r"\b(?:close|kill|exit|end)\b",
         examples=(["close the terminal pane", "kill the build session", "close the terminal session", "exit the pane",
                    "close all terminal sessions", "end the tmux session", "close that pane", "kill the terminal"],
                   ["I'm done with the build shell"])),
    Tool("terminal.list", "list my terminal sessions and panes", list_sessions, risk="read", domain=DOMAIN,
         needs=r"\b(?:list|which|what|show)\b.*\b(?:sessions?|panes?|terminals?)",
         examples=(["list my terminal sessions", "which terminal sessions are open", "show my panes",
                    "what terminals are running", "list tmux sessions", "show terminal sessions", "list the panes",
                    "which panes are open"], ["what have you got running in tmux"])),
    Tool("terminal.attach", "open my terminal app attached to a session", attach_session, [S], risk="local", domain=DOMAIN,
         needs=r"\battach|\bshow me the (?:terminal|session)",
         triggers=[r"^attach(?: me)?(?: to)?(?: the| my)?(?: (?P<session>[\w-]+))?(?: terminal| session| tmux)*$"],
         examples=(["attach the terminal", "attach to the build session", "attach me to tmux",
                    "open the session in ghostty", "attach to the autm session", "attach the terminal session",
                    "let me see the build session", "attach to tmux"], ["I want to watch the build myself"])),
    Tool("terminal.detach", "detach from a terminal session (it keeps running)", detach_session, [S], risk="local", domain=DOMAIN,
         needs=r"\bdetach",
         triggers=[r"^detach(?: me)?(?: from)?(?: the| my)?(?: (?P<session>[\w-]+))?(?: terminal| session| tmux)*$"],
         examples=(["detach the terminal", "detach from the build session", "detach from tmux", "detach me",
                    "detach the session", "detach from autm session", "detach the build", "detach from it"],
                   ["leave the build running and detach"])),
]
