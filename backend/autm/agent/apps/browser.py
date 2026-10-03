"""Safari, Chrome and Arc: open pages, search, read the current page."""

from __future__ import annotations

import re
from urllib.parse import quote_plus

from .. import osa
from .base import AppAdapter, Ctx, Intent

_URL = re.compile(r"\b((?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?)", re.I)


def _make(app: str, bundle: str, aliases: tuple[str, ...] = ()) -> AppAdapter:
    tell = f'tell application "{app}"'
    is_safari = app == "Safari"

    async def open_page(ctx: Ctx) -> str:
        url = ctx.group("url") or (m.group(1) if (m := _URL.search(ctx.task)) else None)
        if not url:
            url = await ctx.param("url", "the web address to open")
        if not url:
            return "Which website?"
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        await osa.run(f"{tell}\nactivate\nopen location {osa.quote(url)}\nend tell")
        return f"Opened {url.split('//', 1)[-1]}"

    async def search(ctx: Ctx) -> str:
        query = await ctx.param("query", "what to search the web for")
        if not query:
            return "What should I search for?"
        url = f"https://www.google.com/search?q={quote_plus(query)}"
        await osa.run(f"{tell}\nactivate\nopen location {osa.quote(url)}\nend tell")
        return f"Searching for {query}"

    async def new_tab(ctx: Ctx) -> str:
        if is_safari:
            await osa.run(f'{tell}\nactivate\ntell front window to set current tab to (make new tab)\nend tell')
        else:
            await osa.run(f'{tell}\nactivate\ntell front window to make new tab\nend tell')
        return "Opened a new tab"

    async def current_page(ctx: Ctx) -> str:
        if is_safari:
            out = await osa.run(f'{tell} to return (name of front document) & " — " & (URL of front document)')
        else:
            out = await osa.run(f'{tell} to return (title of active tab of front window) & " — " & (URL of active tab of front window)')
        return out or "No page is open"

    return AppAdapter(
        name=app,
        bundle_ids=(bundle,),
        aliases=aliases,
        intents=[
            Intent("open", "open a website", open_page,
                   [r"\b(?:open|go to|visit)\s+(?P<url>(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}\S*)"]),
            Intent("search", "search the web", search, [r"\b(?:search|google)(?: the web)? for (?P<query>.+)$"]),
            Intent("new_tab", "open a new tab", new_tab, [r"\bnew tab\b"]),
            Intent("current", "say which page is open", current_page, [r"\bwhat('?s| is) (this|the current) page\b"]),
        ],
    )


BROWSERS = [
    _make("Safari", "com.apple.Safari"),
    _make("Google Chrome", "com.google.Chrome", aliases=("chrome",)),
    _make("Arc", "company.thebrowser.Browser"),
]
