"""Complete flows: what a companion is asked to do, start to finish, with a check.

Like a cua-bench task, each flow has phrasings (train / held-out), the steps it should take (tool or
skill, with the arguments that must come through), and the check is the run itself: the tools the
agent ran, in order, with those arguments.

    python -m autm.learn.flows labels      write clause-level training labels (<data>/labels/flows.jsonl)
    python -m autm.learn.flows bench       run every held-out phrasing through the whole agent loop
                                           (real Laya and Gemma, a simulated Mac and browser) and score it;
                                           every run's trajectory goes to <data>/flows/trajectories.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from dataclasses import dataclass, field


@dataclass
class Flow:
    id: str
    steps: list[tuple[str, dict]]          # (tool name, args that must contain these values)
    train: list[str]
    heldout: list[str]
    note: str = ""


def S(tool: str, **args) -> tuple[str, dict]:
    return (tool, args)


FLOWS: list[Flow] = [
    # the web, in whatever browser is yours
    Flow("youtube-play-first", [S("web.open", site="youtube"), S("page.pick")],
         ["open youtube and play the first song", "go to youtube then play the first video", "open yt and play the top one"],
         ["open youtube and play the first video there"]),
    Flow("youtube-search-play", [S("youtube.search", query="lo-fi"), S("page.pick")],
         ["search lo-fi on youtube and play the first one", "find lo-fi beats on youtube then play the first video",
          "look up lo-fi on yt and play the top result"],
         ["search lo-fi music on youtube and then play the second one"]),
    Flow("google-search", [S("web.search", query="laptops")],
         ["open google and search best laptops 2026", "google best laptops 2026", "search best laptops 2026 on google"],
         ["look up the best laptops of 2026 on the web"]),
    Flow("browser-search", [S("web.search", query="flights to goa")],
         ["open dia and search for flights to goa", "open my browser and search flights to goa"],
         ["open the browser and look up flights to goa"]),
    Flow("search-open-first", [S("web.search", query="weather in tokyo"), S("page.pick")],
         ["google the weather in tokyo then open the first result", "search the weather in tokyo on google and open the first link"],
         ["look up the weather in tokyo on google and then open the top result"]),
    Flow("open-site-browser", [S("web.open", site="youtube")],
         ["open youtube in safari", "open yt in my browser", "take me to youtube"], ["can you pull up youtube in dia"]),
    Flow("open-gmail", [S("web.open", site="gmail")], ["open gmail", "go to gmail"], ["take me to my gmail"]),
    Flow("directions", [S("maps.directions", destination="airport")],
         ["directions to the airport", "how do i get to the airport", "navigate to the airport"],
         ["show me the route to the airport"]),
    # Google Workspace
    Flow("sheet-expenses", [S("sheets.create")],
         ["make a google sheet of my expenses: rent 20000, food 8000, travel 3000",
          "create a spreadsheet with my expenses rent 20000 food 8000 and travel 3000"],
         ["put my monthly expenses into a new google sheet: rent 20000, food 8000, travel 3000"]),
    Flow("sheet-template", [S("sheets.create")],
         ["make a budget spreadsheet for october", "create a google sheet to track job applications"],
         ["start a new sheet listing the planets and their moons"]),
    Flow("doc-write", [S("docs.write", about="launch plan")],
         ["write a google doc about our launch plan", "create a document about the launch plan"],
         ["draft a google doc on the launch plan"]),
    Flow("gmail-draft", [S("gmail.draft", to="priya")],
         ["email priya that the report is ready", "write a gmail to priya saying the report is ready"],
         ["draft an email to priya that the report is ready"]),
    # focus and the Mac
    Flow("timer-and-music", [S("notch.start_timer"), S("spotify.liked")],
         ["set a 25 minute timer and play my liked songs on spotify", "start a 25 minute timer then play my liked songs on spotify"],
         ["set a timer for 25 minutes and then play my liked songs on spotify"]),
    Flow("focus-mode", [S("mac.do_not_disturb"), S("timer.pomodoro")],
         ["turn on do not disturb and start a pomodoro", "enable do not disturb then start a pomodoro"],
         ["switch on do not disturb and then begin a pomodoro"]),
    Flow("dim-and-youtube", [S("mac.brightness"), S("youtube.search", query="lo-fi")],
         ["dim the screen and play lo-fi on youtube", "lower the brightness then search lo-fi on youtube"],
         ["make the screen darker and find lo-fi on youtube"]),
    Flow("wifi-off", [S("mac.wifi")], ["turn off my wifi", "wifi off", "disable wifi"], ["switch the wifi off"]),
    Flow("hide-all", [S("mac.hide_all")], ["minimise all the apps", "show the desktop", "hide everything"],
         ["minimize every window I have open"]),
    Flow("screenshot-hide", [S("mac.screenshot"), S("mac.hide_all")],
         ["take a screenshot and hide all apps", "take a screenshot then show the desktop"],
         ["grab a screenshot and then hide everything"]),
    # organizing
    Flow("todo-and-reminder", [S("notch.add_todo"), S("notch.add_reminder")],
         ["add buy milk to my todos and remind me to call mom at 6",
          "add pay rent to my to-do list then remind me to call the bank tomorrow"],
         ["put renew passport on my to do list and remind me to book flights tonight"]),
    Flow("agenda", [S("calendar.agenda")], ["what do I have tomorrow", "show my calendar for friday"],
         ["what's on my calendar on monday"]),
    Flow("move-event", [S("calendar.move_event", title="dentist")],
         ["move my dentist to friday at 3", "reschedule the dentist to friday at 3"], ["push the dentist to friday at 3"]),
    Flow("delete-event", [S("notch.delete")],
         ["delete the exam event", "remove the dentist appointment from my calendar"], ["cancel my dentist appointment"]),
    Flow("notes-find", [S("notes.find", query="wifi")], ["search my notes for wifi", "find notes about wifi"],
         ["which notes mention wifi"]),
    Flow("teleprompter", [S("prompter.write", topic="autm")],
         ["write a 1 minute teleprompter script about autm", "write a teleprompter script about autm and start it"],
         ["write me a 30 second teleprompter script about autm"]),
    Flow("weather", [S("notch.show_weather")], ["what's the weather", "is it going to rain today"],
         ["how's the weather looking today"]),
    # from the v5 test session
    Flow("page-play-it", [S("page.pick")], ["play it", "open that one", "play this one"], ["play that one"]),
    Flow("page-nth", [S("page.pick")], ["play the first song in youtube", "open the second result", "play the third video"],
         ["play the first video in youtube"]),
    Flow("browser-back", [S("browser.back")], ["go back", "go back a page", "previous page"], ["back"]),
    Flow("browser-close-tab", [S("browser.close_tab")], ["close this tab", "close the duplicate youtube tab"],
         ["close the extra tab"]),
    Flow("browser-scroll", [S("browser.scroll_down")], ["scroll down", "scroll down a bit"], ["scroll the page down"]),
    Flow("youtube-home", [S("web.open", site="youtube")], ["go back to youtube homepage", "go to the youtube home page"],
         ["back to youtube home"]),
    Flow("search-video-here", [S("youtube.search", query="karpathy")],
         ["search for andrej karpathy agentic engineering video", "find andrej karpathy agentic engineering videos"],
         ["look up the andrej karpathy agentic engineering video"]),
    Flow("music-play-any", [S("media.play")], ["play me some music", "start the music in spotify", "play my spotify songs"],
         ["play the song I have in spotify"]),
    Flow("music-stop", [S("media.pause")], ["stop the spotify music", "pause the music", "stop the music"],
         ["can you stop the music that's playing in the background"]),
    Flow("volume-full", [S("mac.volume")], ["turn the volume full", "volume full", "max volume"], ["set the volume full"]),
    Flow("sheets-open-make", [S("sheets.create")],
         ["open google sheets and make an expense sheet", "open sheets and create a budget sheet"],
         ["go to google sheets and just make an expense sheet"]),
    Flow("sheets-blank", [S("sheets.create")], ["create a blank spreadsheet", "make a new empty sheet"],
         ["open a blank google sheet"]),
    Flow("sheets-rename", [S("files.rename", name="expenses")], ["name the spreadsheet expenses", "rename this sheet to expenses"],
         ["call the spreadsheet expenses"]),
    Flow("sheets-fill-open", [S("sheets.fill")],
         ["fill this sheet with my expenses for the month", "populate the spreadsheet that's open with 10 rows of sample data"],
         ["put a month of expense data in the current untitled spreadsheet"]),
    Flow("spotify-playlist", [S("media.new_playlist")], ["create a playlist in spotify", "open spotify and create a playlist for me"],
         ["make me a new spotify playlist"]),
    Flow("calendar-delete-today", [S("notch.delete")],
         ["remove the event from today's calendar", "delete today's event from my calendar"],
         ["can you remove the event from today's calendar"]),
    Flow("calendar-move-today", [S("calendar.move_event")],
         ["move the event from today's calendar to tomorrow at 5", "move today's event to tomorrow at 5"],
         ["move the event on today's calendar to tomorrow at 5"]),
    Flow("small-talk", [S("answer.chat")], ["how's it going", "what's up", "hi autm"], ["so how it's going"]),
    Flow("music-volume", [S("spotify.search", query="arijit"), S("mac.volume")],
         ["play arijit singh on spotify and turn the volume up", "play arijit singh on spotify then make it louder"],
         ["put on arijit singh in spotify and turn it up"]),
    # Round 3 (v5 session, 2026-10-06): tabs and videos in a browser that isn't in front, the Mac's basics
    Flow("youtube-pause-play-video", [S("media.pause"), S("youtube.search", query="workout")],
         ["pause the music and play a workout video on youtube", "stop spotify and play a workout video"],
         ["pause spotify and in youtube play a workout video"]),
    Flow("close-site-tab", [S("browser.close_site_tab")],
         ["close youtube", "close the youtube tab", "quit the youtube tab in my browser", "close youtube in dia"],
         ["can you quit the youtube tab in the active browser"]),
    Flow("close-current-tab", [S("browser.close_current_tab")],
         ["close the current tab", "close the tab that's open in my browser", "close this tab in dia"],
         ["can you close the current tab that I have"]),
    Flow("private-window", [S("browser.private_window")],
         ["open an incognito window", "open a private window in my browser", "go incognito"],
         ["open incognito mode in my browser"]),
    Flow("scroll-youtube", [S("browser.scroll")],
         ["scroll down in youtube", "scroll down the browser tab", "scroll up in dia"],
         ["can you scroll down the page in youtube"]),
    Flow("mute-video", [S("media.video_mute")], ["mute the browser", "mute youtube", "unmute the video"],
         ["the youtube video is muted"]),
    Flow("stop-youtube-music", [S("media.pause")],
         ["stop the youtube music", "pause the youtube video playing in the browser"],
         ["can you stop the youtube music that's playing"]),
    Flow("clock", [S("mac.clock")], ["what's the time", "what time is it", "what's today's date"],
         ["what's the current time"]),
    Flow("empty-trash", [S("finder.empty_trash")], ["empty the trash", "clear my trash can"], ["empty my recycle bin"]),
    Flow("tile-window", [S("window.tile")],
         ["make my terminal half my screen", "split the screen", "put this window on the left"],
         ["make a split layout on my screen"]),
    Flow("last-notification", [S("notch.show_notices")],
         ["tell me my last notification", "read my latest notification", "any new notifications"],
         ["what was my last notification"]),
    Flow("github-repos", [S("web.github")], ["check my repos", "open my github and check the PRs", "show my pull requests"],
         ["check my repositories on github"]),
]


# MARK: training labels

def labels() -> list[dict]:
    """Clause-level labels from the train phrasings: each part of a multi-step phrasing gets its step's tool."""
    from ..agent import rules
    from ..tools import select

    out = []
    for f in FLOWS:
        for said in f.train:
            parts = select.clauses(rules.clean(said) or said) or [said]
            if len(parts) != len(f.steps):
                parts = [said] if len(f.steps) == 1 else []
            for part, (tool, _) in zip(parts, f.steps):
                out.append({"request": part, "expect": tool, "source": "flow", "flow": f.id})
    return out


# MARK: the simulated Mac and browser

class _World:
    """What the agent sees and does: a browser in front with a results page, and a record of every
    action. Nothing touches the real Mac."""

    def __init__(self):
        self.actions: list[tuple] = []

    def tree(self):
        from ..protocol import AXNode
        from tests.test_loop import Tree

        def link(i, label, y, x=320):
            return AXNode(id=f"r{i}", role="AXLink", kind="link", label=label, frame=[x, y, 360, 40], enabled=True,
                          focused=False, children=[])
        nodes = [link(0, "Home", 120, 10), link(1, "Subscriptions", 160, 10), link(9, "YouTube Home", 20, 10),
                 AXNode(id="title", role="AXTextField", kind="field", label="Untitled spreadsheet", frame=[60, 8, 200, 24],
                        enabled=True, focused=False, children=[])]
        nodes += [link(i, t, 200 + 210 * i) for i, t in enumerate(
            ["Lo-fi beats to study and relax", "Rainy night jazz for focus", "Chill hip hop mix 2026"], start=2)]
        return Tree(app="company.thebrowser.dia", nodes=nodes)


async def _run_one(world: _World, laya, gemma, said: str) -> dict:
    from ..actor.log import NullLog
    from ..agent.loop import AgentLoop
    from ..protocol import WidgetResult
    from tests.test_loop import APPS, FakeControl, FakeSession

    class Control(FakeControl):
        def __init__(self):
            super().__init__([world.tree()] * 80)

        async def get_tree(self, app="frontmost", **_):
            return world.tree()

        async def click(self, node_id=None, **kw):
            world.actions.append(("click", node_id))

        async def key(self, combo, **_):
            world.actions.append(("key", combo))

        async def type_text(self, text, **_):
            world.actions.append(("type", text))

        async def widget(self, widget, action="show", text=None, seconds=None, **kw):
            world.actions.append(("widget", widget, action, text, seconds, kw.get("value")))
            if action == "remove" and kw.get("value") == "find":
                return WidgetResult(ok=True, summary=json.dumps([{"id": "E1", "title": "Dentist", "when": "Fri 9 Oct, 3:00 PM"}]))
            return WidgetResult(ok=True, summary=f"{widget} {action}")

    s = FakeSession(approve=True, answer="the first one")
    loop = AgentLoop(s, laya, gemma, APPS, control=Control(), decisions=NullLog())
    t0 = time.perf_counter()
    await loop.run(said)
    trace = dict(getattr(loop, "trace", {}))
    trace["ms_total"] = round((time.perf_counter() - t0) * 1000)
    trace["actions"] = world.actions[:]
    return trace


def _check(f: Flow, trace: dict) -> tuple[bool, str]:
    ran = trace.get("ran") or []
    names = [r["tool"] for r in ran]
    want = [t for t, _ in f.steps]
    if names != want:
        return False, f"ran {names or [trace.get('route')]}, expected {want}"
    for r, (_, args) in zip(ran, f.steps):
        for k, v in args.items():
            got = str((r.get("args") or {}).get(k, "")).lower()
            if got and str(v).lower() not in got:
                return False, f"{r['tool']}.{k} = {got!r}, expected it to contain {v!r}"
    return bool(trace.get("ok")), "ok" if trace.get("ok") else f"failed: {trace.get('summary')}"


async def bench(adapter: str = "current") -> dict:
    from pathlib import Path

    from ..actor.log import data_dir
    from ..agent import osa
    from ..models.base import ModelWorker
    from ..models.gemma import GemmaWriter
    from ..models.laya import LayaDecider
    from ..tools import registry
    from ..tools.domains import google, web

    w = ModelWorker()
    laya, gemma = LayaDecider(w), GemmaWriter(w)
    await laya.load()
    if adapter not in ("current", "base"):
        await laya.use_adapter(Path(adapter), Path(adapter).stem)
    await gemma.ensure_loaded()

    world = _World()

    async def fake_osa(script, language="AppleScript", timeout=10):
        if "player state" in script:
            return "playing"
        if "bundle identifier of first process" in script:
            return "company.thebrowser.dia"
        if "name of front window" in script:
            return "Untitled spreadsheet - Google Sheets / Untitled document - Google Docs"
        if "every shortcut" in script:
            return "Do Not Disturb On, Do Not Disturb Off"
        if "every note" in script:
            return "Home wifi, Router setup"
        world.actions.append(("osa", script[:80]))
        return ""

    async def fake_open(url, browser):
        world.actions.append(("open", url, browser))

    async def fake_pb(text=None):
        if text is not None:
            world.actions.append(("pbcopy", text[:200]))
        return ""

    saved = (osa.run, web._open, google._open, google._pb)
    osa.run, web._open, google._open, google._pb = fake_osa, fake_open, fake_open, fake_pb
    stubbed = {}
    for name in ("mac.screenshot", "mac.wifi", "mac.keep_awake", "files.find", "files.open"):
        t = registry.BY_NAME[name]
        stubbed[name] = t.run

        async def fake(ctx, _n=name):
            world.actions.append(("tool", _n))
            return f"[{_n}]"
        t.run = fake

    out_dir = data_dir() / "flows"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, passed, steps_right, steps_total = [], 0, 0, 0
    try:
        with (out_dir / "trajectories.jsonl").open("a") as traj:
            for f in FLOWS:
                for said in f.heldout:
                    world.actions.clear()
                    trace = await _run_one(world, laya, gemma, said)
                    ok, why = _check(f, trace)
                    names = [r["tool"] for r in trace.get("ran") or []]
                    want = [t for t, _ in f.steps]
                    steps_total += len(want)
                    steps_right += sum(a == b for a, b in zip(names, want))
                    passed += ok
                    rows.append({"flow": f.id, "said": said, "ok": ok, "why": why, "ms": trace["ms_total"]})
                    traj.write(json.dumps({"flow": f.id, "adapter": laya.adapter, "check": ok, **trace},
                                          ensure_ascii=False, default=str) + "\n")
    finally:
        osa.run, web._open, google._open, google._pb = saved
        for name, run in stubbed.items():
            registry.BY_NAME[name].run = run
    n = len(rows)
    ms = sorted(r["ms"] for r in rows)
    return {"adapter": laya.adapter, "flows": len(FLOWS), "runs": n,
            "complete": round(100 * passed / max(1, n), 1), "steps_right": round(100 * steps_right / max(1, steps_total), 1),
            "p50_ms": ms[n // 2] if ms else 0, "failures": [r for r in rows if not r["ok"]]}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=["labels", "bench"])
    ap.add_argument("--adapter", default="current")
    args = ap.parse_args(argv)
    if args.what == "labels":
        from ..actor.log import data_dir
        rows = labels()
        path = data_dir() / "labels" / "flows.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        print(f"{len(rows)} labels -> {path}")
    else:
        print(json.dumps(asyncio.run(bench(args.adapter)), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
