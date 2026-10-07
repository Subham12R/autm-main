"""Item 4b: the Playwright browser tool on local pages - login, form fill, multi-tab, dynamic content - each
flow run three times, plus the browser pilot's loop guard, confirmations and secret handling."""

import functools
import http.server
import json
import shutil
import threading
from pathlib import Path

import pytest

from autm.agent.autopilot import Finished
from autm.agent.browser_pilot import BrowserPilot, wants
from autm.browser import Browser, BrowserError, Settings, elements

PAGES = Path(__file__).parent / "pages"
HAVE_CHROME = Path("/Applications/Google Chrome.app").exists() or shutil.which("chromium")
pytestmark = pytest.mark.skipif(not HAVE_CHROME, reason="needs Google Chrome")


@pytest.fixture(scope="module")
def site():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(PAGES))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
async def browser(tmp_path):
    asked: list[str] = []

    async def confirm(prompt, detail=None):
        asked.append(prompt)
        return True

    b = await Browser(Settings(profile=tmp_path / "profile", headless=True), confirm=confirm).start()
    b.asked = asked
    yield b
    await b.close()


async def ref(b: Browser, role: str, name: str) -> str:
    snap = await b.page.locator("body").aria_snapshot(mode="ai")
    return next(e.ref for e in elements(snap) if e.role == role and name.lower() in e.name.lower())


@pytest.mark.parametrize("run", range(3))
async def test_login(site, browser, run):
    b = browser
    await b.open(f"{site}/login.html")
    await b.type(await ref(b, "textbox", "Username"), "ada")
    await b.type(await ref(b, "textbox", "Password"), "hunter2!Secret", given="log in as ada with hunter2!Secret")
    await b.click(await ref(b, "button", "Log in"))
    assert "Welcome, ada" in await b.read()
    assert "hunter2" not in await b.snapshot()                     # never echoed back


@pytest.mark.parametrize("run", range(3))
async def test_form_fill_and_extract(site, browser, run):
    b = browser
    await b.open(f"{site}/form.html")
    await b.type(await ref(b, "textbox", "Full name"), "Ada Lovelace")
    await b.type(await ref(b, "textbox", "City"), "London")
    await b.select(await ref(b, "combobox", "Size"), "Large")
    await b.click(await ref(b, "checkbox", "Gift wrap"))
    await b.click(await ref(b, "button", "Place order"))
    assert b.asked and "Place order" in b.asked[-1]                # irreversible: asked first
    rows = await b.extract()
    assert {r["Field"]: r["Value"] for r in rows} == {"name": "Ada Lovelace", "city": "London", "size": "Large", "gift": "yes"}


@pytest.mark.parametrize("run", range(3))
async def test_multi_tab(site, browser, run):
    b = browser
    await b.open(f"{site}/tabs.html")
    did = await b.act({"action": "click", "ref": await ref(b, "link", "Open the report")})
    assert "new tab" in did and await b.page.title() == "Report"
    assert [x["item"] for x in await b.extract()] == ["Revenue up 12%", "Churn down 2%", "Two new markets"]
    assert len(await b.tabs()) == 2
    await b.switch_tab(0)
    assert await b.page.title() == "Home"
    await b.close_tab(1)
    assert len(await b.tabs()) == 1


@pytest.mark.parametrize("run", range(3))
async def test_dynamic_content(site, browser, run):
    b = browser
    await b.open(f"{site}/dynamic.html")
    await b.type(await ref(b, "textbox", "Where to"), "the airport")
    await b.click(await ref(b, "button", "Search"))
    await b.wait_for("Rides to the airport")
    assert "Uber XL" in await b.snapshot()


async def test_secrets_not_given_are_never_typed(site, browser):
    await browser.open(f"{site}/login.html")
    with pytest.raises(BrowserError, match="password field"):
        await browser.type(await ref(browser, "textbox", "Password"), "hunter2!Secret", given="log in for me")


class ScriptedWriter:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    async def generate(self, skill, user, max_tokens=160):
        self.prompts.append(user)
        r = self.replies.pop(0) if self.replies else {"action": "fail", "reason": "script ran out"}
        return type("G", (), {"text": json.dumps(r)})()


async def test_pilot_reaches_a_goal_by_refs(site, browser):
    await browser.open(f"{site}/dynamic.html")
    snap = await browser.page.locator("body").aria_snapshot(mode="ai")
    box = next(e.ref for e in elements(snap) if e.role == "textbox")
    go = next(e.ref for e in elements(snap) if e.role == "button")
    w = ScriptedWriter([{"action": "type", "ref": box, "text": "the airport", "step": "Type destination"},
                        {"action": "click", "ref": go, "step": "Search"},
                        {"action": "wait", "text": "Rides to", "step": "Wait for rides"},
                        {"action": "done", "summary": "Found Uber Go and Uber XL"}])
    assert await BrowserPilot(browser, w).run("find a ride to the airport on this site") == "Found Uber Go and Uber XL"
    assert "[ref=" in w.prompts[0] and "<page>" in w.prompts[0]


async def test_pilot_stops_a_loop_with_a_reason(site, browser):
    await browser.open(f"{site}/tabs.html")
    w = ScriptedWriter([{"action": "scroll", "direction": "down"}] * 3 + [{"action": "back"}] * 10)
    with pytest.raises(Finished) as e:
        await BrowserPilot(browser, w).run("find the pricing page")
    assert "stuck" in e.value.summary
    assert any("Do something different" in p for p in w.prompts)


def test_routing_web_goals_to_the_browser():
    assert wants("open github.com and star the repo") and wants("book an uber to the airport")
    assert wants("in the browser, find the cheapest flight")
    assert not wants("turn on dark mode") and not wants("rename the file on my desktop")


async def test_attach_to_a_running_chrome_over_cdp_and_leave_it_running(site, tmp_path):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        yours = await p.chromium.launch(channel="chrome", headless=True, args=["--remote-debugging-port=9339"])
        page = await (await yours.new_context()).new_page()
        await page.goto(f"{site}/second.html")                      # "your" tab, already open
        b = await Browser(Settings(profile=tmp_path / "unused", cdp_url="http://127.0.0.1:9339")).start()
        assert any("Report" in t for t in await b.tabs())
        await b.close()
        assert yours.is_connected() and await page.title() == "Report"   # your browser kept running
        await yours.close()
