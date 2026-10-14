"""Writing through signed-in command lines (claude -p, codex exec, gemini): fake programs on PATH."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from autm.models import cli
from autm.models import providers
from autm.models.providers import Provider, RemoteWriter, _Client


def program(folder: Path, name: str, body: str) -> None:
    p = folder / name
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def bin_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(cli, "EXTRA_PATH", [])
    return tmp_path


async def test_claude_gets_the_prompt_on_stdin_and_the_system_as_a_flag(bin_dir):
    # echoes its arguments and stdin so the test sees both
    program(bin_dir, "claude", 'echo "ARGS: $@"; echo "IN: $(cat)"\n')
    out = await cli.run("claude_cli", "be brief", "write hi to priya", model="sonnet")
    assert "IN: write hi to priya" in out
    assert "--system-prompt be brief" in out and "--model sonnet" in out and "-p" in out
    assert "Bash" in out                                    # its tools that change things are off


async def test_codex_answer_comes_from_its_last_message_file(bin_dir):
    program(bin_dir, "codex", 'for a; do last=$prev; prev=$a; done\n'
                              'while [ $# -gt 0 ]; do [ "$1" = "--output-last-message" ] && f=$2; shift; done\n'
                              'cat > /dev/null; echo "noise on stdout"; echo "the answer" > "$f"\n')
    assert await cli.run("codex_cli", "sys", "req", model="gpt-5") == "the answer"


async def test_gemini_gets_system_ahead_of_the_request(bin_dir):
    program(bin_dir, "gemini", 'cat\n')
    out = await cli.run("gemini_cli", "SYSTEM RULES", "the request")
    assert out.index("SYSTEM RULES") < out.index("the request")


async def test_signed_out_reads_as_a_sign_in_hint(bin_dir):
    program(bin_dir, "codex", 'cat > /dev/null; echo "Error: not authenticated, please login" >&2; exit 1\n')
    with pytest.raises(cli.CliError, match="codex login"):
        await cli.run("codex_cli", "s", "u")


async def test_missing_program(bin_dir, monkeypatch):
    monkeypatch.setenv("PATH", str(bin_dir))
    with pytest.raises(cli.CliError, match="isn't installed"):
        await cli.run("gemini_cli", "s", "u")
    ok, msg, _, _ = await providers.test(Provider(kind="gemini_cli"))
    assert not ok and "isn't installed" in msg


async def test_timeout_kills_it(bin_dir):
    program(bin_dir, "claude", 'sleep 5\n')
    with pytest.raises(cli.CliError, match="longer than"):
        await cli.run("claude_cli", "s", "u", timeout=0.3)


async def test_tool_calls_as_json(bin_dir):
    program(bin_dir, "claude", 'cat > /dev/null; echo \'Sure: {"calls": [{"name": "timer.set", "arguments": {"minutes": 5}}]}\'\n')
    decl = [{"type": "function", "function": {"name": "timer.set", "description": "Set a timer",
                                              "parameters": {"type": "object", "properties": {"minutes": {"type": "integer"}}}}}]
    calls = await _Client(Provider(kind="claude_cli")).tools("sys", "five minute timer", decl, 200)
    assert calls == [("timer.set", {"minutes": 5})]


async def test_failure_falls_back_to_gemma(bin_dir):
    program(bin_dir, "claude", 'exit 3\n')

    class Gemma:
        worker = None

        async def generate(self, skill, user, max_tokens=160):
            return type("G", (), {"text": "from gemma"})()

    w = RemoteWriter(Provider(kind="claude_cli"), Gemma())
    assert (await w.generate("chat", "hi")).text == "from gemma" and w.fallbacks == 1


def test_cli_kinds_are_remote_and_never_see():
    p = Provider(kind="codex_cli")
    assert p.remote and p.is_cli
    assert not Provider(kind="openai").is_cli
