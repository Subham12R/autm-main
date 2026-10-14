"""Writing through the AI command lines you're already signed in to (Settings › Models › Writing).

Claude Code (`claude -p`), Codex (`codex exec`) and the Gemini CLI (`gemini -p`) each run on your
subscription login, so Autm can write with them without an API key. Autm only starts the program you
installed with a prompt on stdin and reads its answer; it never reads or copies their login tokens.

Each call runs in an empty temporary folder with the CLI's file and shell tools turned off or
read-only, so the model can only answer. A call takes seconds (`claude -p` ~9 s on an M-series Mac),
so this is for writing, not for decisions: Clef keeps deciding on this Mac, and screenshots never go
through a CLI. If the CLI is missing, signed out or slow, Gemma on this Mac writes instead.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

log = logging.getLogger("autm.cli")

TIMEOUT_S = 90
KINDS = ("claude_cli", "codex_cli", "gemini_cli")
PROGRAM = {"claude_cli": "claude", "codex_cli": "codex", "gemini_cli": "gemini"}
LOGIN = {"claude_cli": "run `claude` once in Terminal and sign in",
         "codex_cli": "run `codex login` in Terminal",
         "gemini_cli": "run `gemini` once in Terminal and sign in with Google"}
# An app opened from Finder gets a short PATH; these are where the installers put the programs.
EXTRA_PATH = ["/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin", "~/.npm-global/bin", "~/.bun/bin",
              "~/.volta/bin", "~/.claude/local", "/usr/bin", "/bin"]


# Shown under Settings › Model › Pick; any model the CLI takes works when typed in.
MODELS = {"claude_cli": ["sonnet", "opus", "haiku"],
          "codex_cli": ["gpt-5-codex", "gpt-5", "gpt-5-mini"],
          "gemini_cli": ["gemini-2.5-pro", "gemini-2.5-flash"]}


class CliError(RuntimeError):
    pass


def _path() -> str:
    extra = [os.path.expanduser(p) for p in EXTRA_PATH]
    nvm = sorted(Path("~/.nvm/versions/node").expanduser().glob("*/bin"))
    return os.pathsep.join([os.environ.get("PATH", ""), *extra, *map(str, nvm[-1:])])


def find(kind: str) -> str | None:
    """The program's full path, or None if it isn't installed."""
    return shutil.which(PROGRAM[kind], path=_path())


def argv(kind: str, program: str, system: str, model: str | None, out: Path) -> list[str]:
    """The command line; the prompt itself goes on stdin."""
    m = ["--model", model] if model else []
    if kind == "claude_cli":                            # print mode: no tool runs without a permission prompt
        return [program, "-p", *m, "--output-format", "text", "--system-prompt", system,
                "--disallowedTools", "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch,Task"]
    if kind == "codex_cli":
        return [program, "exec", *m, "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never",
                "--output-last-message", str(out), "-"]
    return [program, *m]                                # gemini: stdin that isn't a terminal = one answer


def prompt(kind: str, system: str, user: str) -> str:
    """Claude Code takes the system prompt as a flag; the others get it ahead of the request."""
    if kind == "claude_cli":
        return user
    return f"{system}\n\n---\n\n{user}"


def clean(text: str) -> str:
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text or "")       # colour codes
    return text.strip()


async def run(kind: str, system: str, user: str, model: str | None = None, timeout: float = TIMEOUT_S) -> str:
    program = find(kind)
    if not program:
        raise CliError(f"{PROGRAM[kind]} isn't installed")
    with tempfile.TemporaryDirectory(prefix="autm-cli-") as folder:
        out = Path(folder) / "answer.txt"
        env = {**os.environ, "PATH": _path(), "NO_COLOR": "1", "TERM": "dumb"}
        proc = await asyncio.create_subprocess_exec(
            *argv(kind, program, system, model, out), cwd=folder, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(prompt(kind, system, user).encode()), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise CliError(f"{PROGRAM[kind]} took longer than {timeout:.0f} s")
        text = out.read_text() if out.exists() else stdout.decode(errors="replace")
    if proc.returncode != 0 or not text.strip():
        err = clean(stderr.decode(errors="replace"))[-300:]
        raise CliError(hint(kind, err) or f"{PROGRAM[kind]} failed ({proc.returncode})")
    return clean(text)


def hint(kind: str, err: str) -> str:
    """A short, useful reason from a CLI's error output."""
    e = err.lower()
    if any(w in e for w in ("login", "log in", "sign in", "not authenticated", "unauthorized", "401", "api key",
                            "gemini_api_key", "credentials")):
        return f"not signed in: {LOGIN[kind]}"
    if "not supported" in e and "model" in e:
        return "that model isn't on your plan: pick another model"
    if "rate" in e and "limit" in e or "usage limit" in e or "quota" in e:
        return "your plan's limit is used up for now"
    return err.splitlines()[-1][:160] if err else ""


def tools_prompt(request: str, declarations: list[dict], context: str = "") -> str:
    """Tool calling for programs without a function-calling API: the tools as JSON, the calls back as JSON."""
    tools = [{"name": d["function"]["name"], "description": d["function"]["description"],
              "parameters": d["function"]["parameters"]} for d in declarations]
    return ((f"{context}\n\n" if context else "")
            + "Tools:\n" + json.dumps(tools, ensure_ascii=False)
            + f"\n\nRequest: {request}\n\nReply with JSON only: "
              '{"calls": [{"name": "<tool>", "arguments": {...}}]} (an empty list if no tool fits).')


def parse_calls(text: str) -> list[tuple[str, dict]]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in the reply")
    data = json.loads(m.group())
    return [(str(c["name"]), dict(c.get("arguments") or {})) for c in data.get("calls", []) if c.get("name")]
