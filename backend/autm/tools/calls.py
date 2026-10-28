"""A model's tool call, checked against the tool's schema, with one retry - never a silent guess.

What the logs showed: Gemma's arguments were validated with `require=False` and anything invalid was
dropped without a word, so a bad enum or a number for a string quietly became "no arguments", and the
next step worked from nothing. Now:

  1. the call must name one of the offered tools, and its arguments must fit their schema
     (types coerce, enums must match, unknown keys are dropped)
  2. if not, the model is asked once more, told exactly what was wrong
  3. if it's still wrong, the error comes back to the caller (`Checked.error`) for the planner or the
     loop to act on (ask you for the missing piece, or try another route) instead of looping
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from .spec import ArgError, Tool

log = logging.getLogger("autm.tools")


@dataclass
class Checked:
    tool: Tool | None = None
    args: dict[str, Any] = field(default_factory=dict)
    error: str | None = None                 # what was still wrong after the retry
    raw: dict[str, Any] = field(default_factory=dict)   # the arguments as the model gave them (for grounding.settle)
    tries: int = 0

    @property
    def ok(self) -> bool:
        return self.tool is not None and self.error is None


def check(calls: list[tuple[str, dict]], tools: list[Tool], require: bool) -> Checked:
    """The first call, validated. No call at all is not an error: the model chose none."""
    if not calls:
        return Checked()
    by_fn = {t.fn: t for t in tools} | {t.name: t for t in tools}
    fn, args = calls[0]
    t = by_fn.get(fn)
    if t is None:
        return Checked(error=f"there is no tool called {fn}; use one of {', '.join(x.fn for x in tools)}")
    if not isinstance(args, dict):
        return Checked(t, error="the arguments must be an object")
    try:
        return Checked(t, t.validate(args, require=require), raw=dict(args))
    except ArgError as e:
        return Checked(t, error=str(e), raw=dict(args))


async def checked_call(model: Any, task: str, tools: list[Tool], context: str = "", require: bool = False) -> Checked:
    """Ask `model` (anything with tool_calls) for a call over `tools`; validate; retry once with the error."""
    decls = [t.declaration() for t in tools]
    calls = await model.tool_calls(task, decls, context)
    got = check(calls, tools, require)
    got.tries = 1
    if got.error is None:
        return got
    log.info("tool call rejected (%s); asking once more", got.error)
    retry = (f"{context}\n\n" if context else "") + (f"Your last call was invalid: {got.error}. "
                                                     "Call one tool with arguments that fit its parameters, or none.")
    again = check(await model.tool_calls(task, decls, retry), tools, require)
    again.tries = 2
    if again.error:
        log.info("tool call still invalid after a retry: %s", again.error)
    return again
