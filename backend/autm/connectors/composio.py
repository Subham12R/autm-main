"""Composio (composio.dev): Gmail, Outlook and Slack through one API key (Settings › Connectors).

You sign in to each app once in your browser (Composio's own OAuth app, so there is nothing to
register); Autm then calls the app's tools over REST. Only the request's own fields go out (who,
subject, the text you approved); never a screenshot. Anything that sends asks you first on a confirm
card; reading is free.

Tool argument names differ between toolkits ("recipient_email" in Gmail, "to_email" in Outlook) and
can change between versions, so each tool's schema is fetched once and our plain fields are mapped
onto whatever it calls them (`map_args`).
"""

from __future__ import annotations

import asyncio
import getpass
import logging
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("autm.composio")

BASE = "https://backend.composio.dev/api/v3.1"
CONNECT_WAIT_S = 300            # how long a browser sign-in may take before it's given up


@dataclass(frozen=True)
class Toolkit:
    slug: str
    name: str
    blurb: str


TOOLKITS: dict[str, Toolkit] = {t.slug: t for t in [
    Toolkit("gmail", "Gmail", "Read your inbox, send email after you OK it"),
    Toolkit("outlook", "Outlook", "Read your inbox, send email after you OK it"),
    Toolkit("slack", "Slack", "Read channels, send messages after you OK them"),
]}

# our plain field -> what tools tend to call it, best first
SYNONYMS: dict[str, list[str]] = {
    "to": ["recipient_email", "to_email", "to", "recipient", "email", "to_recipients"],
    "subject": ["subject"],
    "body": ["body", "message_body", "content", "message"],
    "channel": ["channel", "channel_id", "channel_name", "conversation_id"],
    "text": ["markdown_text", "text", "message", "content"],
    "query": ["query", "q", "search_query", "query_string", "search", "name"],
    "count": ["max_results", "limit", "count", "top", "page_size"],
    "unread": ["unread", "is_unread", "only_unread"],
    "user": ["user", "user_id", "users"],
}


class ComposioError(Exception):
    pass


def map_args(fields: dict[str, Any], schema: dict | None) -> dict[str, Any]:
    """{"to": "a@b.c", "body": "..."} -> the tool's own parameter names, by its JSON schema. Without a
    schema each field takes its most likely name."""
    props = (schema or {}).get("properties") or {}
    out: dict[str, Any] = {}
    for k, v in fields.items():
        if v in (None, ""):
            continue
        names = SYNONYMS.get(k, [k])
        name = next((n for n in names if n in props and n not in out), None) if props else names[0]
        if name is None:
            continue
        if props.get(name, {}).get("type") == "array" and not isinstance(v, list):
            v = [v]
        out[name] = v
    return out


class Composio:
    def __init__(self) -> None:
        self.api_key: str | None = None
        self.user_id = f"autm-{getpass.getuser()}"   # one Composio "user" per Mac account
        self._schemas: dict[str, dict] = {}
        self._accounts: dict[str, str] | None = None   # toolkit slug -> status (ACTIVE, INITIATED, ...)
        self._pending: dict[str, asyncio.Task] = {}

    @property
    def ready(self) -> bool:
        return bool(self.api_key)

    def configure(self, api_key: str | None) -> None:
        if api_key != self.api_key:
            self.api_key, self._accounts, self._schemas = api_key or None, None, {}

    async def _call(self, method: str, path: str, **kw) -> Any:
        import httpx

        if not self.api_key:
            raise ComposioError("Add your Composio key in Settings › Connectors")
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.request(method, BASE + path, headers={"x-api-key": self.api_key}, **kw)
        if r.status_code == 401:
            raise ComposioError("Composio didn't accept the key in Settings › Connectors")
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {})
                msg = msg.get("message") if isinstance(msg, dict) else msg
            except Exception:
                msg = r.text[:120]
            raise ComposioError(f"Composio said: {msg or r.status_code}")
        return r.json() if r.content else {}

    # MARK: accounts

    async def accounts(self, refresh: bool = False) -> dict[str, str]:
        """Toolkit slug -> status of this Mac's connection, best status per toolkit."""
        if self._accounts is not None and not refresh:
            return self._accounts
        if not self.ready:
            return {}
        d = await self._call("GET", "/connected_accounts", params={"user_ids": self.user_id})
        out: dict[str, str] = {}
        for a in d.get("items", []):
            slug = (a.get("toolkit") or {}).get("slug", "")
            status = a.get("status", "")
            if out.get(slug) != "ACTIVE":
                out[slug] = status
        self._accounts = out
        return out

    async def connected(self, slug: str) -> bool:
        try:
            return (await self.accounts()).get(slug) == "ACTIVE"
        except Exception as e:
            log.info("composio accounts: %s", e)
            return False

    async def _auth_config(self, slug: str) -> str:
        d = await self._call("GET", "/auth_configs", params={"toolkit_slug": slug})
        for c in d.get("items", []):
            if (c.get("toolkit") or {}).get("slug") == slug and c.get("status", "ENABLED") == "ENABLED":
                return c["id"]
        d = await self._call("POST", "/auth_configs", json={"toolkit": {"slug": slug},
                                                           "auth_config": {"type": "use_composio_managed_auth"}})
        return (d.get("auth_config") or d)["id"]

    async def connect(self, slug: str) -> str:
        """Start a browser sign-in for `slug`; returns the URL to open. The connection is watched until
        it's ACTIVE (or given up) in the background."""
        link = await self._call("POST", "/connected_accounts/link",
                                json={"auth_config_id": await self._auth_config(slug), "user_id": self.user_id})
        url, account = link.get("redirect_url"), link.get("connected_account_id")
        if not url:
            raise ComposioError("Composio didn't give a sign-in link")
        if account:
            if (old := self._pending.pop(slug, None)) is not None:
                old.cancel()
            self._pending[slug] = asyncio.create_task(self._wait_active(slug, account))
        return url

    async def _wait_active(self, slug: str, account: str) -> bool:
        loop = asyncio.get_running_loop()
        end = loop.time() + CONNECT_WAIT_S
        while loop.time() < end:
            await asyncio.sleep(3)
            try:
                status = (await self._call("GET", f"/connected_accounts/{account}")).get("status")
            except ComposioError:
                continue
            if status in ("ACTIVE", "FAILED", "EXPIRED"):
                self._accounts = None
                log.info("composio %s: %s", slug, status)
                return status == "ACTIVE"
        return False

    async def disconnect(self, slug: str) -> int:
        d = await self._call("GET", "/connected_accounts", params={"user_ids": self.user_id, "toolkit_slugs": slug})
        n = 0
        for a in d.get("items", []):
            if (a.get("toolkit") or {}).get("slug") == slug:
                await self._call("DELETE", f"/connected_accounts/{a['id']}")
                n += 1
        self._accounts = None
        return n

    # MARK: tools

    async def schema(self, tool: str) -> dict | None:
        if tool not in self._schemas:
            try:
                self._schemas[tool] = (await self._call("GET", f"/tools/{tool}")).get("input_parameters") or {}
            except ComposioError as e:
                log.info("no schema for %s: %s", tool, e)
                return None
        return self._schemas[tool]

    async def run(self, tool: str, **fields) -> Any:
        """Run a Composio tool with our plain fields; returns its `data`, raises ComposioError."""
        args = map_args(fields, await self.schema(tool))
        d = await self._call("POST", f"/tools/execute/{tool}", json={"user_id": self.user_id, "arguments": args})
        if d.get("successful") is False or d.get("error"):
            raise ComposioError(f"{tool.split('_')[0].title()} said: {str(d.get('error') or 'it failed')[:140]}")
        return d.get("data")


CLIENT = Composio()
