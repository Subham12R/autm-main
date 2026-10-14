"""Bring-your-own models for writing and seeing (Settings › Models).

Clef always runs on this Mac and makes every decision (which tool, which element, approvals). What
can move off device, by your choice, per area:

  writer  compose, answers, chat, scripts, sheets and docs, tool arguments, planning
  eyes    understanding a screenshot of the window in front

Providers: "local" (Gemma 4 on this Mac, the default), "openai" (any OpenAI-compatible server:
OpenAI, Groq, OpenRouter, Gemini's OpenAI endpoint, LM Studio, Ollama...), "anthropic" (Claude), and
the sign-in command lines "claude_cli", "codex_cli", "gemini_cli" (your subscription, no key; cli.py;
writing only, screenshots never go through them).
`RemoteWriter` / `RemoteEyes` keep Gemma's interface, so nothing else changes; if the provider fails,
the request falls back to Gemma on this Mac and the notch says so. Keys are held in memory only and
registered with the log redactor.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

from .. import guard, prompts
from . import cli
from .gemma import Generation, GemmaWriter, parse_json

log = logging.getLogger("autm.providers")

ANTHROPIC_MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-4-5-20251001", "claude-fable-5-1"]
TIMEOUT_S = 30


@dataclass
class Provider:
    kind: str = "local"
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    voice: str | None = None

    @classmethod
    def of(cls, p: Any) -> "Provider":
        if p is None:
            return cls()
        prov = cls(kind=str(getattr(p.kind, "value", p.kind)), base_url=p.base_url or None,
                   api_key=p.api_key or None, model=p.model or None, voice=getattr(p, "voice", None) or None)
        guard.register_secret(prov.api_key)
        return prov

    @property
    def remote(self) -> bool:
        return self.kind in ("openai", "anthropic", "groq", "gemini", *cli.KINDS)

    @property
    def is_cli(self) -> bool:
        return self.kind in cli.KINDS

    @property
    def openai_base(self) -> str:
        defaults = {"openai": "https://api.openai.com/v1", "groq": "https://api.groq.com/openai/v1",
                    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/"}
        return (self.base_url or defaults.get(self.kind, "https://api.openai.com/v1")).rstrip("/")

    def label(self) -> str:
        return f"{self.kind}:{self.model or '?'}"


def _clean(text: str | None) -> str:
    """No <think>…</think> in what Autm types or says."""
    import re
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


class _Client:
    """One API, two wire formats: OpenAI chat completions, or Anthropic messages."""

    def __init__(self, p: Provider):
        self.p = p
        if p.is_cli:
            return
        if p.kind == "anthropic":
            from anthropic import AsyncAnthropic
            self.anthropic = AsyncAnthropic(api_key=p.api_key, timeout=TIMEOUT_S, max_retries=1)
        else:
            from openai import AsyncOpenAI
            self.openai = AsyncOpenAI(api_key=p.api_key or "not-needed", base_url=p.openai_base,
                                      timeout=TIMEOUT_S, max_retries=1)

    async def text(self, system: str, user: Any, max_tokens: int) -> str:
        if self.p.is_cli:
            if not isinstance(user, str):
                raise cli.CliError("the command lines don't take screenshots")
            return await cli.run(self.p.kind, system, user, self.p.model)
        if self.p.kind == "anthropic":
            r = await self.anthropic.messages.create(model=self.p.model or ANTHROPIC_MODELS[0], max_tokens=max_tokens,
                                                     system=system, messages=[{"role": "user", "content": user}])
            return "".join(b.text for b in r.content if b.type == "text").strip()
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        r = await self._chat(msgs, max_tokens)
        return _clean(r.choices[0].message.content)

    async def _chat(self, msgs: list, max_tokens: int, **kw: Any):
        """Chat completion without the model's "thinking" (these are quick tasks): local servers are asked
        up front; a cloud reply that came back empty because reasoning used the budget is asked again."""
        args = dict(model=self.p.model or "gpt-4o-mini", max_tokens=max_tokens, temperature=0, messages=msgs, **kw)
        if self.local_server:
            args["reasoning_effort"] = "none"
        r = await self.openai.chat.completions.create(**args)
        m = r.choices[0].message
        if not (m.content or "").strip() and not getattr(m, "tool_calls", None) and r.choices[0].finish_reason == "length":
            try:
                r = await self.openai.chat.completions.create(**{**args, "reasoning_effort": "none"})
            except Exception:                              # a model that doesn't take it: more room instead
                r = await self.openai.chat.completions.create(**{**args, "max_tokens": max_tokens * 6})
        return r

    @property
    def local_server(self) -> bool:
        b = self.p.openai_base
        return "localhost" in b or "127.0.0.1" in b

    async def tools(self, system: str, request: str, declarations: list[dict], max_tokens: int) -> list[tuple[str, dict]]:
        if self.p.is_cli:
            return cli.parse_calls(await cli.run(self.p.kind, system, cli.tools_prompt(request, declarations), self.p.model))
        if self.p.kind == "anthropic":
            tools = [{"name": d["function"]["name"], "description": d["function"]["description"],
                      "input_schema": d["function"]["parameters"]} for d in declarations]
            r = await self.anthropic.messages.create(model=self.p.model or ANTHROPIC_MODELS[0], max_tokens=max_tokens,
                                                     system=system, tools=tools,
                                                     messages=[{"role": "user", "content": request}])
            return [(b.name, dict(b.input or {})) for b in r.content if b.type == "tool_use"]
        r = await self._chat([{"role": "system", "content": system}, {"role": "user", "content": request}], max_tokens,
                             tools=declarations, tool_choice="auto")
        out = []
        for c in r.choices[0].message.tool_calls or []:
            try:
                out.append((c.function.name, json.loads(c.function.arguments or "{}")))
            except json.JSONDecodeError:
                continue
        return out

    async def models(self) -> list[str]:
        if self.p.is_cli:
            return cli.MODELS.get(self.p.kind, [])
        if self.p.kind == "anthropic":
            try:
                page = await self.anthropic.models.list()
                return [m.id for m in page.data] or ANTHROPIC_MODELS
            except Exception:
                return ANTHROPIC_MODELS
        page = await self.openai.models.list()
        return sorted(m.id for m in page.data)


class RemoteWriter(GemmaWriter):
    """Gemma's interface on someone else's model. Falls back to `local` when the provider fails."""

    def __init__(self, provider: Provider, local: GemmaWriter, terms: list[str] | None = None):
        # no model to load: skip GemmaWriter.__init__, keep what its helpers read
        self.provider, self.local, self.client = provider, local, _Client(provider)
        self.worker, self.model_id = local.worker, provider.label()
        self.terms = terms or []
        self.fallbacks = 0
        self.calls = 0

    @property
    def loaded(self) -> bool:
        return True

    def prewarm(self) -> None:
        pass

    async def ensure_loaded(self) -> None:
        pass

    async def unload(self) -> None:
        await self.local.unload()

    def _system(self, skill: str) -> str:
        system = prompts.GEMMA_SYSTEM.get(skill, prompts.GEMMA_SYSTEM["chat"])
        if self.terms:
            system += "\n\nSpell these as written: " + ", ".join(self.terms[:60])
        return system

    async def generate(self, skill: str, user: str, max_tokens: int = 160) -> Generation:
        t = time.perf_counter()
        try:
            text = await self.client.text(self._system(skill), user, max(max_tokens, 64))
            self.calls += 1
            ms = (time.perf_counter() - t) * 1000
            log.info("%s %s in %.0fms", self.provider.label(), skill, ms)
            return Generation(text, ms, len(text.split()), 0.0)
        except Exception as e:
            self.fallbacks += 1
            log.warning("%s failed (%s); using Gemma on this Mac", self.provider.label(), type(e).__name__)
            return await self.local.generate(skill, user, max_tokens)

    async def generate_json(self, skill: str, user: str, max_tokens: int = 120) -> dict:
        g = await self.generate(skill, user, max_tokens)
        try:
            return parse_json(g.text)
        except ValueError:
            g = await self.generate(skill, user + "\n\nReply with the JSON object only.", max_tokens)
            return parse_json(g.text)

    async def tool_calls(self, request: str, declarations: list[dict], context: str = "",
                         max_tokens: int = 220) -> list[tuple[str, dict]]:
        system = prompts.GEMMA_SYSTEM["tools"] + (f"\n\n{context}" if context else "")
        t = time.perf_counter()
        try:
            calls = await self.client.tools(system, request, declarations, max(max_tokens, 256))
            log.info("%s tool calls in %.0fms: %s", self.provider.label(), (time.perf_counter() - t) * 1000,
                     [c[0] for c in calls])
            return calls
        except Exception as e:
            self.fallbacks += 1
            log.warning("%s tool calls failed (%s); using Gemma on this Mac", self.provider.label(), type(e).__name__)
            return await self.local.tool_calls(request, declarations, context, max_tokens)


class RemoteEyes:
    """Screen understanding on a vision model you chose: the screenshot plus the OCR'd text."""

    def __init__(self, provider: Provider, local: Any):
        self.provider, self.local, self.client = provider, local, _Client(provider)

    @property
    def loaded(self) -> bool:
        return True

    async def look(self, image: str, question: str, screen_text: str = "", max_tokens: int = 220) -> str:
        prompt = prompts.look(question, screen_text)
        try:
            with open(image, "rb") as f:
                data = base64.standard_b64encode(f.read()).decode()
            if self.provider.kind == "anthropic":
                content: Any = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}},
                                {"type": "text", "text": prompt}]
            else:
                content = [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}},
                           {"type": "text", "text": prompt}]
            return await self.client.text(prompts.GEMMA_SYSTEM["chat"], content, max(max_tokens, 128))
        except Exception as e:
            log.warning("%s vision failed (%s); using Gemma on this Mac", self.provider.label(), type(e).__name__)
            if self.local is None:
                raise
            return await self.local.look(image, question, screen_text, max_tokens)

    async def see(self, image: str, system: str, prompt: str, max_tokens: int = 300) -> str:
        """Any prompt about a screenshot (Autopilot's turns). Falls back to Gemma's eyes like `look`."""
        try:
            with open(image, "rb") as f:
                data = base64.standard_b64encode(f.read()).decode()
            mime = "image/jpeg" if image.endswith((".jpg", ".jpeg")) else "image/png"
            if self.provider.kind == "anthropic":
                content: Any = [{"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}},
                                {"type": "text", "text": prompt}]
            else:
                content = [{"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
                           {"type": "text", "text": prompt}]
            return await self.client.text(system, content, max(max_tokens, 200))
        except Exception as e:
            log.warning("%s vision failed (%s); using Gemma on this Mac", self.provider.label(), type(e).__name__)
            if self.local is None:
                raise
            return await self.local.see(image, system, prompt, max_tokens)

    @property
    def remote(self) -> bool:
        return True

    def __getattr__(self, name: str) -> Any:                # anything else (unload...) goes to the local eyes
        return getattr(self.local, name)


async def test(p: Provider) -> tuple[bool, str, list[str], float]:
    """Settings › Test: one tiny request and the model list."""
    t = time.perf_counter()
    if not p.remote:
        return True, "On this Mac", [], 0.0
    if p.is_cli and not cli.find(p.kind):
        return False, f"{cli.PROGRAM[p.kind]} isn't installed on this Mac", [], 0.0
    c = _Client(p)
    try:
        models = await c.models()
    except Exception as e:
        models = []
        log.info("listing models failed: %s", type(e).__name__)
    try:
        reply = await c.text("Reply with the single word: ready", "Are you there?", 16)
    except Exception as e:
        msg = str(e)
        hint = (msg[:120] if p.is_cli else "check the API key" if "401" in msg or "auth" in msg.lower()
                else "is the server running?" if "connect" in msg.lower() else msg[:120])
        return False, f"Couldn't reach it: {hint}", models, (time.perf_counter() - t) * 1000
    ms = (time.perf_counter() - t) * 1000
    return True, f"Works ({ms:.0f} ms): {reply[:40]}", models, ms
