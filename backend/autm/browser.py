"""The browser tool: Playwright driving a real Chrome, read as text (aria snapshot) and acted on by ref.

Sessions
  default   Autm's own browser profile (<data>/browser-profile): its own cookies and logins, kept
            between runs, separate from yours. Uses your installed Google Chrome (no download).
  your Chrome (Settings › Browser, off by default): attach over CDP to a Chrome you started with
            `--remote-debugging-port=9222`, for sites you're already signed in to.

Observation
  `snapshot()` is Playwright's AI aria snapshot of the page as text, one line per thing on it, each
  usable element tagged [ref=eN]. Actions name a ref, so whoever decides (Gemma here) acts on what's
  really there. A screenshot is taken only when the snapshot is ambiguous (`ambiguous()`).

Safety
  Clicking or pressing Enter on anything that submits, buys, books, deletes or sends asks you first
  (`confirm`). Typed text that looks like a secret is never logged, and the page text this module
  returns is redacted. Passwords are typed only when you gave them for this task.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from . import guard
from .agent import rules

log = logging.getLogger("autm.browser")

# what "irreversible" looks like on a web page (on top of the shared risk words)
IRREVERSIBLE = re.compile(
    r"\b(?:submit|place (?:your |the )?order|order now|buy|pay|purchase|checkout|check out|book|reserve|confirm|"
    r"delete|remove|cancel (?:order|booking|subscription)|send|post|publish|transfer|sign up|register|unsubscribe)\b", re.I)
SNAPSHOT_CHARS = 12000
REF = re.compile(r"\[ref=(e\d+)\]")


class BrowserError(RuntimeError):
    pass


@dataclass
class Element:
    ref: str
    role: str
    name: str
    line: str


def elements(snapshot: str) -> list[Element]:
    """The usable lines of an AI aria snapshot: role, accessible name, ref."""
    out = []
    for line in snapshot.splitlines():
        m = REF.search(line)
        if not m:
            continue
        body = line.strip().lstrip("- ")
        role = body.split(" ", 1)[0].rstrip(":")
        name = (re.search(r'"(.*?)"', body) or [None, ""])[1]
        out.append(Element(m.group(1), role, name, line.strip()))
    return out


def risky(text: str) -> bool:
    return bool(text) and (rules.is_risky_label(text) or bool(IRREVERSIBLE.search(text)))


@dataclass
class Settings:
    profile: Path
    cdp_url: str | None = None           # attach to your Chrome (off unless you turn it on)
    headless: bool = False
    channel: str | None = "chrome"


@dataclass
class Browser:
    settings: Settings
    confirm: Callable[[str, str | None], Awaitable[bool]] | None = None
    _pw: Any = None
    _context: Any = None
    _browser: Any = None
    page: Any = None
    typed_secrets: set[str] = field(default_factory=set)

    # MARK: lifecycle

    async def start(self) -> "Browser":
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        if self.settings.cdp_url:
            self._browser = await self._pw.chromium.connect_over_cdp(self.settings.cdp_url)
            self._context = self._browser.contexts[0] if self._browser.contexts else await self._browser.new_context()
        else:
            guard.private_dir(self.settings.profile)
            kw: dict[str, Any] = {"headless": self.settings.headless, "viewport": None if not self.settings.headless else
                                  {"width": 1280, "height": 860}}
            try:
                self._context = await self._pw.chromium.launch_persistent_context(
                    str(self.settings.profile), channel=self.settings.channel, **kw)
            except Exception as e:                      # no Chrome: Playwright's own Chromium, if installed
                log.info("chrome channel unavailable (%s); trying bundled chromium", str(e)[:80])
                self._context = await self._pw.chromium.launch_persistent_context(str(self.settings.profile), **kw)
        self.page = self._context.pages[0] if self._context.pages else await self._context.new_page()
        return self

    async def close(self) -> None:
        try:
            if self._context and not self.settings.cdp_url:
                await self._context.close()
            if self._browser:
                await self._browser.close()            # CDP: disconnects, your Chrome keeps running
        finally:
            if self._pw:
                await self._pw.stop()

    # MARK: observe

    async def snapshot(self) -> str:
        """The page as text, with [ref=eN] on everything usable. Redacted, capped."""
        text = await self.page.locator("body").aria_snapshot(mode="ai")
        header = f"URL: {self.page.url}\nTitle: {await self.page.title()}\nTabs: {len(self._context.pages)}\n"
        return header + guard.redact(text)[:SNAPSHOT_CHARS]

    async def ambiguous(self, name: str) -> bool:
        """More than one element answers to this name: worth a screenshot."""
        snap = await self.page.locator("body").aria_snapshot(mode="ai")
        return sum(1 for e in elements(snap) if e.name.lower() == name.lower()) > 1

    def _el(self, ref: str):
        if not re.fullmatch(r"e\d+", ref or ""):
            raise BrowserError(f"no element {ref!r}; use a ref like e12 from the snapshot")
        return self.page.locator(f"aria-ref={ref}")

    async def _name(self, ref: str) -> str:
        loc = self._el(ref)
        try:
            return (await loc.get_attribute("aria-label") or (await loc.inner_text(timeout=1500)) or
                    await loc.get_attribute("value") or "").strip()[:80]
        except Exception:
            return ""

    async def _ok(self, what: str, label: str) -> None:
        if risky(label) and not (self.confirm and await self.confirm(f"{what} “{label[:50]}”?", self.page.url[:80])):
            raise BrowserError("you said no")

    # MARK: actions

    async def open(self, url: str) -> str:
        if not re.match(r"^[a-z]+://", url):
            url = "https://" + url
        await self.page.goto(url, wait_until="domcontentloaded")
        return f"opened {self.page.url}"

    async def click(self, ref: str) -> str:
        label = await self._name(ref)
        await self._ok("Click", label)
        await self._el(ref).click(timeout=8000)
        return f"clicked {label or ref}"

    async def type(self, ref: str, text: str, submit: bool = False, given: str = "") -> str:
        el = self._el(ref)
        password = await el.evaluate("e => e.type === 'password' || /one-time-code|cc-number|cc-csc/.test(e.autocomplete || '')")
        secret = password or guard.looks_secret(text)
        if secret and text not in given:
            raise BrowserError("that's a password field or a code only you should type")
        await el.fill(text, timeout=8000)
        if secret:
            self.typed_secrets.add(text)
        shown = "••••" if secret else f"“{text[:40]}”"
        if submit:
            label = await self._name(ref)
            await self._ok("Submit", label or "submit")
            await el.press("Enter")
            return f"typed {shown} and pressed Enter"
        return f"typed {shown}"

    async def select(self, ref: str, option: str) -> str:
        await self._el(ref).select_option(label=option, timeout=8000)
        return f"selected {option}"

    async def press(self, key: str) -> str:
        if key.lower() in ("enter", "return"):
            focused = await self.page.evaluate("document.activeElement && (document.activeElement.form ? 'submit' : document.activeElement.innerText || '')")
            await self._ok("Press Enter on", str(focused or ""))
        await self.page.keyboard.press(key)
        return f"pressed {key}"

    async def scroll(self, direction: str = "down") -> str:
        dy = -700 if direction == "up" else 700
        await self.page.mouse.wheel(0, dy)
        return f"scrolled {direction}"

    async def wait_for(self, text: str, timeout: float = 8.0) -> str:
        await self.page.get_by_text(text, exact=False).first.wait_for(timeout=timeout * 1000)
        return f"“{text[:40]}” appeared"

    async def read(self, ref: str | None = None) -> str:
        loc = self._el(ref) if ref else self.page.locator("body")
        return guard.redact(await loc.inner_text(timeout=5000))[:4000]

    async def extract(self, ref: str | None = None) -> list[dict] | dict:
        """Structured data: a table as rows of {header: cell}, a list as items, else label: value pairs."""
        root = self._el(ref) if ref else self.page.locator("body")
        data = await root.evaluate("""(el) => {
          const t = el.matches('table') ? el : el.querySelector('table');
          if (t) {
            const hs = [...t.querySelectorAll('thead th, tr:first-child th')].map(h => h.innerText.trim());
            const rows = [...t.querySelectorAll('tbody tr, tr')].filter(r => r.querySelector('td'));
            return rows.map(r => Object.fromEntries([...r.querySelectorAll('td')].map((c, i) => [hs[i] || ('col' + i), c.innerText.trim()])));
          }
          const l = el.matches('ul,ol') ? el : el.querySelector('ul,ol');
          if (l) return [...l.querySelectorAll(':scope > li')].map(li => ({item: li.innerText.trim()}));
          const out = {};
          el.querySelectorAll('dt').forEach(dt => { const dd = dt.nextElementSibling; if (dd) out[dt.innerText.trim()] = dd.innerText.trim(); });
          el.querySelectorAll('label').forEach(lb => { const i = lb.control; if (i && i.type !== 'password') out[lb.innerText.trim()] = i.value; });
          return out;
        }""")
        return json.loads(guard.redact(json.dumps(data)))

    async def back(self) -> str:
        await self.page.go_back(wait_until="domcontentloaded")
        return f"went back to {self.page.url}"

    async def tabs(self) -> list[str]:
        return [f"{i}: {await p.title()} — {p.url}" for i, p in enumerate(self._context.pages)]

    async def switch_tab(self, index: int) -> str:
        pages = self._context.pages
        if not 0 <= index < len(pages):
            raise BrowserError(f"no tab {index}")
        self.page = pages[index]
        await self.page.bring_to_front()
        return f"switched to tab {index}: {await self.page.title()}"

    async def close_tab(self, index: int | None = None) -> str:
        pages = self._context.pages
        target = pages[index] if index is not None and 0 <= index < len(pages) else self.page
        await target.close()
        self.page = self._context.pages[-1] if self._context.pages else await self._context.new_page()
        return "closed the tab"

    async def screenshot(self, path: Path) -> str:
        await self.page.screenshot(path=str(path))
        return str(path)

    async def newest_tab(self) -> None:
        """Follow a link that opened a new tab."""
        if self._context.pages and self._context.pages[-1] is not self.page:
            self.page = self._context.pages[-1]
            await self.page.wait_for_load_state("domcontentloaded")

    async def act(self, d: dict, given: str = "") -> str:
        """One action from a decision: {"action": "click", "ref": "e12"} etc."""
        a = str(d.get("action") or "").lower()
        ref = str(d.get("ref") or "")
        pages = len(self._context.pages)
        if a == "open_url":
            did = await self.open(str(d.get("url") or ""))
        elif a == "click":
            did = await self.click(ref)
        elif a == "type":
            did = await self.type(ref, str(d.get("text") or ""), bool(d.get("enter")), given)
        elif a == "select":
            did = await self.select(ref, str(d.get("option") or ""))
        elif a in ("key", "press"):
            did = await self.press(str(d.get("key") or d.get("keys") or "Enter"))
        elif a == "scroll":
            did = await self.scroll(str(d.get("direction") or "down"))
        elif a == "wait":
            did = await self.wait_for(str(d.get("text") or ""))
        elif a == "read":
            did = "read: " + (await self.read(ref or None))[:300]
        elif a == "extract":
            did = "extracted: " + json.dumps(await self.extract(ref or None))[:300]
        elif a == "back":
            did = await self.back()
        elif a == "switch_tab":
            did = await self.switch_tab(int(d.get("tab") or 0))
        elif a == "close_tab":
            did = await self.close_tab(int(d["tab"]) if d.get("tab") is not None else None)
        else:
            raise BrowserError(f"{a or 'nothing'} isn't an action I know")
        if a == "click":
            for _ in range(10):                             # a target=_blank link opens its tab a beat later
                if len(self._context.pages) > pages:
                    break
                await self.page.wait_for_timeout(100)
        if len(self._context.pages) > pages:
            await self.newest_tab()
            did += " (it opened a new tab)"
        return did


_SHARED: Browser | None = None


async def shared(confirm: Callable[[str, str | None], Awaitable[bool]] | None = None) -> Browser:
    """The one browser session the agent uses (started on first use, kept open between tasks, so
    logins and tabs carry over)."""
    global _SHARED
    if _SHARED is not None and _SHARED.page is not None and not _SHARED.page.is_closed():
        _SHARED.confirm = confirm
        return _SHARED
    _SHARED = await Browser(settings_from_prefs(), confirm=confirm).start()
    return _SHARED


def available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


def settings_from_prefs(prefs: dict | None = None) -> Settings:
    from . import settings as app_settings
    from .actor.log import data_dir
    p = prefs if prefs is not None else app_settings.load_prefs()
    cdp = (p.get("browser_cdp_url") or "http://127.0.0.1:9222") if p.get("browser_cdp") else None
    return Settings(profile=data_dir() / "browser-profile", cdp_url=cdp)


__all__ = ["Browser", "Settings", "BrowserError", "elements", "risky", "settings_from_prefs"]
