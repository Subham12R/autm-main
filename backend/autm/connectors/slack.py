"""Slack through Composio: find a channel or person by name, read a channel, send a message."""

from __future__ import annotations

from typing import Any

from .composio import CLIENT, ComposioError


def _items(data: Any) -> list[dict]:
    """The first list of dicts with an "id" in a Slack tool's reply."""
    if isinstance(data, list) and data and all(isinstance(x, dict) for x in data) and any("id" in x for x in data):
        return data
    if isinstance(data, dict):
        for v in data.values():
            if found := _items(v):
                return found
    return []


def _best(items: list[dict], name: str) -> dict | None:
    """Exact name first, then a name that starts with it, then one that contains it."""
    want = name.lower().lstrip("#@").strip()
    def names(x: dict) -> list[str]:
        prof = x.get("profile") if isinstance(x.get("profile"), dict) else {}
        return [str(v).lower() for v in (x.get("name"), x.get("real_name"), x.get("display_name"),
                                         prof.get("real_name"), prof.get("display_name")) if v]
    for test in (lambda n: n == want, lambda n: n.startswith(want), lambda n: want in n):
        for x in items:
            if any(test(n) for n in names(x)):
                return x
    return None


async def find(name: str) -> tuple[str, str]:
    """(id, how to say it) for "#general", "general" or a person's name."""
    name = name.strip()
    person = name.startswith("@")
    if not person:
        ch = _best(_items(await CLIENT.run("SLACK_FIND_CHANNELS", query=name.lstrip("#"))), name)
        if ch:
            return ch["id"], f"#{ch.get('name') or name.lstrip('#')}"
    if not name.startswith("#"):
        u = _best(_items(await CLIENT.run("SLACK_FIND_USERS", query=name.lstrip("@"))), name)
        if u:
            prof = u.get("profile") if isinstance(u.get("profile"), dict) else {}
            return u["id"], str(u.get("real_name") or prof.get("real_name") or u.get("name") or name)
    raise ComposioError(f"I couldn't find {name} in your Slack")


async def send(to_id: str, text: str) -> None:
    await CLIENT.run("SLACK_SEND_MESSAGE", channel=to_id, text=text)


async def history(channel_id: str, limit: int = 5) -> list[str]:
    data = await CLIENT.run("SLACK_FETCH_CONVERSATION_HISTORY", channel=channel_id, count=limit)
    def walk(v: Any):
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and any("text" in x for x in v):
            return v
        if isinstance(v, dict):
            for x in v.values():
                if (f := walk(x)) is not None:
                    return f
        return None
    return [" ".join(str(m.get("text", "")).split())[:160] for m in (walk(data) or [])[:limit] if m.get("text")]
