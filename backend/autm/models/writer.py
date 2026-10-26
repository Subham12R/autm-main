"""What every writer shares: the reply types, JSON and reply cleanup, and the skills built on
`generate` (compose, command, answer, fill, rerank).

Writing runs on Qwen3.5-4B on this Mac (models/local.py). If it can't load (no download yet, too
little memory), `NoWriter` says so instead of guessing.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

from .. import prompts

log = logging.getLogger("autm.writer")

NO_WRITER = "The writing model isn't ready yet. Check Settings › Privacy › Models"


class NoModel(RuntimeError):
    """The writing model isn't loaded (still downloading, or it couldn't load)."""


@dataclass
class Generation:
    text: str
    ttft_ms: float
    tokens: int
    tps: float


class Writer:
    """Subclasses give `generate` and `tool_calls`; the rest is shared."""

    model_id = "none"

    @property
    def loaded(self) -> bool:
        return True

    def prewarm(self) -> None:
        pass

    async def ensure_loaded(self) -> None:
        pass

    async def unload(self) -> None:
        pass

    async def generate(self, skill: str, user: str, max_tokens: int = 160) -> Generation:
        raise NotImplementedError

    async def tool_calls(self, request: str, declarations: list[dict], context: str = "",
                         max_tokens: int = 220) -> list[tuple[str, dict]]:
        raise NotImplementedError

    async def generate_json(self, skill: str, user: str, max_tokens: int = 120) -> dict:
        g = await self.generate(skill, user, max_tokens)
        try:
            return parse_json(g.text)
        except ValueError:
            g = await self.generate(skill, user + "\n\nReply with the JSON object only.", max_tokens)
            return parse_json(g.text)

    # MARK: skills

    async def compose(self, task: str, context: str | None = None) -> str:
        user = task if not context else f"{task}\n\nIt will be typed into:\n{prompts.screen(context)}"
        return clean_reply((await self.generate("compose", user, max_tokens=220)).text)

    async def command(self, task: str) -> tuple[str, str]:
        d = await self.generate_json("command", task)
        return str(d.get("cmd") or "").strip(), str(d.get("why") or "").strip()

    async def answer(self, question: str, output: str) -> str:
        user = f"Question: {question}\n\nCommand output:\n{prompts.output(output[:3000])}"
        return clean_reply((await self.generate("answer", user, max_tokens=60)).text)

    async def fill(self, task: str, fields: dict[str, str]) -> dict[str, str]:
        listing = "\n".join(f"{fid}: {label}" for fid, label in fields.items())
        d = await self.generate_json("fill", f"Request: {task}\n\nFields:\n{prompts.form(listing)}", max_tokens=200)
        return {k: str(v) for k, v in d.items() if k in fields and v not in (None, "")}

    async def rerank(self, task: str, done_so_far: str, options: list[str]) -> int | None:
        listing = "\n".join(f"{i}. {o}" for i, o in enumerate(options))
        d = await self.generate_json("rerank", f"Task: {task}\nDone so far: {done_so_far}\n\nOptions:\n{prompts.screen(listing)}")
        pick = d.get("pick")
        return pick if isinstance(pick, int) and 0 <= pick < len(options) else None


_FENCE = re.compile(r"^```(?:json|text)?\s*|\s*```$", re.MULTILINE)


def parse_json(text: str) -> dict:
    """Pull the first JSON object out of a reply, tolerating ```json fences and chatter."""
    cleaned = _FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(f"no JSON object in {text[:80]!r}")
    try:
        value = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as e:
        raise ValueError(str(e)) from e
    if not isinstance(value, dict):
        raise ValueError("JSON is not an object")
    return value


def clean_reply(text: str) -> str:
    """Typed/shown text: wrappers stripped, and a refusal treated as nothing (never typed)."""
    t = strip_wrappers(text)
    if any(m in t.lower()[:80] for m in prompts.REFUSAL_MARKERS):
        log.info("the writer declined; treating as empty")
        return ""
    return t


def strip_wrappers(text: str) -> str:
    """Drop fences and surrounding quotes the model sometimes adds."""
    t = _FENCE.sub("", text).strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'“":
        t = t[1:-1].strip()
    return t


class NoWriter(Writer):
    """While the writing model can't run: every request fails with a line the notch can show."""

    async def generate(self, skill: str, user: str, max_tokens: int = 160) -> Generation:
        raise NoModel(NO_WRITER)

    async def tool_calls(self, request: str, declarations: list[dict], context: str = "",
                         max_tokens: int = 220) -> list[tuple[str, dict]]:
        raise NoModel(NO_WRITER)
