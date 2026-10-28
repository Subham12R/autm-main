"""What a tool is: a typed capability Kev can pick and Gemma can fill.

Every capability is a `Tool` with a name, a one-line description (the option Kev reads and
Gemma's function description), typed parameters, a risk level the policy acts on, exact trigger
phrases, and example phrasings (train / held-out). Gemma 4 sees tools as native function
declarations and answers with `<|tool_call>call:name{key:value,...}<tool_call|>`; `parse_calls`
reads that back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:
    from ..agent.apps.base import AppAdapter, Ctx

RISKS = ("read", "local", "account", "external", "destructive", "never")


@dataclass
class Param:
    name: str
    type: str = "string"                 # string | integer | number | boolean
    description: str = ""
    required: bool = False
    enum: list[str] | None = None
    source: str | None = None            # where a model-filled value must come from (tools/grounding.py); None: by type/name

    def schema(self) -> dict:
        s: dict[str, Any] = {"type": self.type, "description": self.description}
        if self.enum:
            s["enum"] = self.enum
        return s


class ArgError(ValueError):
    """Arguments Gemma (or a rule) gave don't fit the tool: what's missing, what's wrong."""

    def __init__(self, missing: list[str] | None = None, invalid: dict[str, str] | None = None):
        self.missing, self.invalid = missing or [], invalid or {}
        parts = [f"missing {', '.join(self.missing)}"] if self.missing else []
        parts += [f"{k}: {v}" for k, v in self.invalid.items()]
        super().__init__("; ".join(parts) or "bad arguments")


@dataclass
class Tool:
    name: str                                            # "spotify.play"
    description: str                                     # "play a particular song, artist, album or playlist"
    run: Callable[["Ctx"], Awaitable[str]]               # reads ctx.args / ctx.param(); returns a one-line summary
    params: list[Param] = field(default_factory=list)
    risk: str = "read"
    confirm: str = "never"                               # never | if_inferred | always
    needs: str | None = None                             # a Kev pick must contain this (the verb that makes it a change)
    triggers: list[str] = field(default_factory=list)    # exact phrases; named groups become args
    examples: tuple[list[str], list[str]] = ((), ())     # (training phrasings, held-out phrasings)
    app: "AppAdapter | None" = None                      # the app it acts on (scoping, progress, bundle id)
    named_only: bool = False                             # only when the app is named ("spotify volume up")
    spoken: bool = False                                 # read the summary aloud for voice requests
    prefill: bool = False                                # needs its args before running (it only reads them,
                                                         # it can't parse the request itself): Gemma, then ask
    domain: str = ""

    def __post_init__(self) -> None:
        assert self.risk in RISKS, self.risk
        self.domain = self.domain or self.name.split(".")[0]

    @property
    def fn(self) -> str:
        """Gemma's function name ("spotify_play"): dots aren't safe in its call syntax."""
        return self.name.replace(".", "_")

    def trigger(self, text: str) -> re.Match | None:
        for pattern in self.triggers:
            if m := re.search(pattern, text, re.I):
                return m
        return None

    def declaration(self) -> dict:
        """OpenAI-style function declaration, which Gemma 4's chat template renders natively."""
        return {"type": "function", "function": {
            "name": self.fn,
            "description": self.description[:1].upper() + self.description[1:] + ".",
            "parameters": {"type": "object",
                           "properties": {p.name: p.schema() for p in self.params},
                           "required": [p.name for p in self.params if p.required]},
        }}

    def validate(self, args: dict[str, Any], require: bool = True) -> dict[str, Any]:
        """Coerce to the declared types; unknown keys dropped. Raises ArgError."""
        out: dict[str, Any] = {}
        invalid: dict[str, str] = {}
        by_name = {p.name: p for p in self.params}
        for k, v in args.items():
            p = by_name.get(k)
            if p is None or v is None or v == "":
                continue
            try:
                if p.type == "integer":
                    v = int(float(v))
                elif p.type == "number":
                    v = float(v)
                elif p.type == "boolean":
                    v = v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "on", "1")
                else:
                    v = str(v).strip()
            except (TypeError, ValueError):
                invalid[k] = f"expected {p.type}"
                continue
            if p.enum and str(v).lower() not in [e.lower() for e in p.enum]:
                invalid[k] = f"one of {', '.join(p.enum)}"
                continue
            out[k] = v
        missing = [p.name for p in self.params if require and p.required and p.name not in out]
        if missing or invalid:
            raise ArgError(missing, invalid)
        return out


# MARK: Gemma's call syntax

_CALL = re.compile(r"<\|tool_call>call:([\w.]+)\{(.*?)\}<tool_call\|>", re.S)
_STR = '<|"|>'


def _value(raw: str) -> Any:
    raw = raw.strip()
    if raw.startswith(_STR) and raw.endswith(_STR):
        return raw[len(_STR):-len(_STR)]
    low = raw.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "none"):
        return None
    try:
        return int(raw)
    except ValueError:
        try:
            return float(raw)
        except ValueError:
            return raw.strip("\"'")


def _split_args(body: str) -> dict[str, Any]:
    """`a:1,b:<|"|>x, y<|"|>` -> {"a": 1, "b": "x, y"} (commas inside strings are kept)."""
    out: dict[str, Any] = {}
    i, n = 0, len(body)
    while i < n:
        colon = body.find(":", i)
        if colon < 0:
            break
        key = body[i:colon].strip().strip(",").strip()
        j = colon + 1
        if body.startswith(_STR, j):
            end = body.find(_STR, j + len(_STR))
            end = n if end < 0 else end + len(_STR)
        else:
            end = body.find(",", j)
            end = n if end < 0 else end
        if key:
            out[key] = _value(body[j:end])
        i = end + 1
    return out


# the call markers are special tokens and sometimes don't survive decoding: `name{...}` alone
_BARE = re.compile(r"^[ \t]*(?:call:)?([a-z][\w.]*)\{(.*)\}[ \t]*$", re.M)


def parse_calls(text: str) -> list[tuple[str, dict[str, Any]]]:
    """Every tool call in Gemma's reply, in order: [(function name, arguments)]."""
    calls = [(m.group(1), _split_args(m.group(2))) for m in _CALL.finditer(text)]
    if not calls:
        calls = [(m.group(1), _split_args(m.group(2))) for m in _BARE.finditer(text.replace("}", "}\n"))]
    return calls
