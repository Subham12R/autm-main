"""Small helpers the domain tools share."""

from __future__ import annotations

from ...agent.apps.base import Ctx
from ...agent.apps.notch import WidgetFailure, _widget


async def widget(ctx: Ctx, kind: str, action: str = "show", **kw) -> str:
    """One notch widget request; Swift answers in a line (raises WidgetFailure when it can't)."""
    return await _widget(ctx, kind, action, **kw)


async def arg(ctx: Ctx, name: str, describe: str) -> str | None:
    """A typed argument: from the tool call / trigger, else Gemma fills the tool's arguments."""
    return await ctx.param(name, describe)


__all__ = ["widget", "arg", "WidgetFailure", "Ctx"]
