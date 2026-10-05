"""Acting on the page you're looking at: "play the first song", "open the second result", "click
that video". Results are the page's content links in reading order (top to bottom, left to right),
without the site's navigation, menus and footers; the one you named is clicked. On YouTube a result
link plays the video. Used when a browser is in front and the request points at something on it."""

from __future__ import annotations

import asyncio
import re

from ..spec import Param, Tool
from .common import Ctx, WidgetFailure

ORDINALS = {"first": 1, "1st": 1, "top": 1, "one": 1, "second": 2, "2nd": 2, "two": 2, "third": 3, "3rd": 3,
            "three": 3, "fourth": 4, "4th": 4, "four": 4, "fifth": 5, "5th": 5, "five": 5, "sixth": 6, "6th": 6,
            "last": -1, "next": 0}
_ORD = "|".join(sorted(ORDINALS, key=len, reverse=True))
# "play the first song", "open the 2nd result", "click the third video", "play that one", "open it"
_NOUN = r"(?:one|song|video|result|link|item|track|search result|option|article|post|thing)s?"
PAGE_REF = re.compile(rf"(?<![\d-])\b(?:the|that|this) (?P<ord>{_ORD})\b(?! (?:minute|second|hour|min|sec)s?\b)|"
                      rf"(?<![\d\s-]\d)(?<!\d )\b(?P<ord2>{_ORD}) {_NOUN}\b|\b(?:this|that) (?:song|video|result|link|one)\b",
                      re.I)
_NAV = re.compile(r"^(?:home|shorts|subscriptions|library|history|you|explore|trending|music|gaming|news|sports|"
                  r"settings|help|sign in|search|menu|skip navigation|all|images|videos|maps|shopping|more|tools|"
                  r"next|previous|about|privacy|terms|feedback|filters?|sort by|watch later|liked videos|share|save)$", re.I)


def _results(tree) -> list:
    """Content links in reading order: titled, a real size, not navigation."""
    out = []

    def walk(nodes):
        for n in nodes:
            if n.kind == "link" or n.role in ("AXLink",):
                label = (n.label or n.title or n.value or "").strip()
                x, y, w, h = n.frame
                if len(label) >= 8 and not _NAV.match(label) and w >= 120 and h >= 12 and n.enabled:
                    out.append((round(y / 24), x, n, label))
            walk(n.children)
    walk(tree.nodes)
    # the top bar and side menus sit above / left of the content; keep what's below the first ~110 pt
    top = min((n.frame[1] for _, _, n, _ in out), default=0)
    out = [r for r in out if r[2].frame[1] > top + 40] or out
    seen, uniq = set(), []
    for row in sorted(out, key=lambda r: (r[0], r[1])):
        if row[3].lower() not in seen:                    # a video's thumbnail and title link the same thing
            seen.add(row[3].lower())
            uniq.append(row)
    return [(n, label) for _, _, n, label in uniq]


async def pick(ctx: Ctx) -> str:
    if ctx.control is None:
        raise WidgetFailure("I can't see the page from here")
    m = PAGE_REF.search(ctx.task)
    word = ((m.group("ord") or m.group("ord2") or "first") if m else "first").lower()
    n = int(ctx.args.get("index") or ORDINALS.get(word, 1) or 1)
    results: list = []
    for _ in range(16):                                    # the page may still be loading (just opened / searched)
        tree = await ctx.control.get_tree("frontmost", max_depth=40, max_nodes=900)
        results = _results(tree)
        if len(results) >= max(1, n if n > 0 else 1):
            break
        await asyncio.sleep(0.5)
    if not results:
        raise WidgetFailure("I don't see any results on this page")
    node, label = results[n - 1] if 0 < n <= len(results) else results[-1]
    await ctx.progress(f"Opening {label[:40]}")
    await ctx.control.click(node.id)
    return f"Playing {label[:60]}" if re.search(r"\b(?:play|song|video|track|music)\b", ctx.task, re.I) else f"Opened {label[:60]}"


TOOLS = [
    Tool("page.pick", "open or play one of the results on the page in front (the first song, the second link)", pick,
         [Param("index", "integer", "which one: 1 for the first, 2 for the second, -1 for the last")], risk="local",
         needs=r"\b(?:first|second|third|fourth|fifth|1st|2nd|3rd|last|top|this|that|it)\b",
         examples=(["play the first song", "open the second result", "click the third video", "play the top one",
                    "open the first link", "play that video", "open the last result", "play the 2nd one"],
                   ["the first one looks good, play it"]), spoken=False),
]


# MARK: the browser in front: keys every browser understands

BROWSER_KEYS: list[tuple[str, str, str, str]] = [   # (pattern, tool name, key combo, what to say)
    (r"^(?:go )?back(?: a page| one page)?$|^(?:go|navigate) back(?: a page)?$|^previous page$", "browser.back", "cmd+[", "Back"),
    (r"^(?:go )?forward(?: a page)?$|^next page$", "browser.forward", "cmd+]", "Forward"),
    (r"^(?:reload|refresh)(?: the| this)?(?: page| tab)?$", "browser.reload", "cmd+r", "Reloaded"),
    (r"^(?:open |make )?(?:a )?new tab$", "browser.new_tab", "cmd+t", "New tab"),
    (r"^close (?:the |this |that )?(?:current |duplicate |extra |second |other )?(?:\w+ )?tab$", "browser.close_tab", "cmd+w", "Closed the tab"),
    (r"^(?:go to |switch to )?(?:the )?next tab$", "browser.next_tab", "ctrl+tab", "Next tab"),
    (r"^(?:go to |switch to )?(?:the )?previous tab$", "browser.previous_tab", "ctrl+shift+tab", "Previous tab"),
    (r"^scroll(?: the page)? down(?: a bit| more)?$|^page down$", "browser.scroll_down", "space", "Scrolled down"),
    (r"^scroll(?: the page)? up(?: a bit| more)?$|^page up$", "browser.scroll_up", "shift+space", "Scrolled up"),
]
PLAY_IT = re.compile(r"^(?:play|open|click|start|watch)(?: on)? (?:it|that|this|that one|this one)(?: please)?$", re.I)
SEARCH_HERE = re.compile(r"^(?:search|look up|find)(?: for)? (?P<query>.+?)(?: (?:here|in (?:this|the) browser))?$", re.I)


def browser_command(task: str) -> tuple[str, str, str] | None:
    for pattern, name, combo, said in BROWSER_KEYS:
        if re.search(pattern, task.strip(" .!?"), re.I):
            return name, combo, said
    return None


def _key_tool(name: str, combo: str, said: str) -> Tool:
    async def run(ctx: Ctx) -> str:
        if ctx.control is None:
            raise WidgetFailure("I can't use the browser from here")
        await ctx.control.key(combo)
        return said
    desc = {"browser.back": "go back a page in the browser", "browser.forward": "go forward a page in the browser",
            "browser.reload": "reload the page", "browser.new_tab": "open a new browser tab",
            "browser.close_tab": "close the browser tab in front", "browser.next_tab": "switch to the next tab",
            "browser.previous_tab": "switch to the previous tab", "browser.scroll_down": "scroll the page down",
            "browser.scroll_up": "scroll the page up"}[name]
    return Tool(name, desc, run, risk="local", domain="browser")


TOOLS += [_key_tool(n, c, s) for _, n, c, s in BROWSER_KEYS]
