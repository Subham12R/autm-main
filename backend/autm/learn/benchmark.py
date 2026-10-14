"""Overall benchmark: `python -m autm.learn.benchmark [--adapter current|base|PATH] [--out F.json] [--skip-gemma]`.

Measures the code paths the app runs, on this Mac:

  rules      exact tool phrases: hit rate on the tools' own phrasings, false hits on near misses
  laya       the real selector (shortlist + yes/no + policy) on held-out phrasings it never trained
             on: right tool, wrong tool (the costly case), or no pick (falls through, safe)
  gemma      native tool calls: arguments checked field by field against what was said
  e2e        mixed requests through the whole agent loop (actions stubbed): did the right tool or
             skill run, and how long routing took
  latency    p50 / p95 per stage
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
from pathlib import Path

ARGS = [  # (request, tool, expected args: numbers exact, strings must contain)
    ("set a timer for 20 minutes for the pasta", "notch.start_timer", {"seconds": 1200, "label": "pasta"}),
    ("give me a 90 second timer", "notch.start_timer", {"seconds": 90}),
    ("remind me to call the bank tomorrow morning", "notch.add_reminder", {"text": "call the bank", "when": "tomorrow"}),
    ("add design review with Priya next tuesday at 11 for 45 minutes", "notch.add_event",
     {"title": "design review", "when": "tuesday", "minutes": 45}),
    ("put lunch with Rahul on my calendar friday at 1pm", "notch.add_event", {"title": "lunch with rahul", "when": "friday"}),
    ("push the design review with Priya to thursday at 4", "calendar.move_event",
     {"title": "design review", "new_time": "thursday"}),
    ("can the team sync happen at 5 instead", "calendar.move_event", {"title": "team sync", "new_time": "5"}),
    ("add buy oat milk to my to-dos", "notch.add_todo", {"text": "oat milk"}),
    ("where did I write down the router password", "notes.find", {"query": "router password"}),
    ("stick 'book hotel' in my trip planning note", "notes.append", {"title": "trip", "text": "book hotel"}),
    ("text archie that I'm running ten minutes late", "whatsapp.message", {"name": "archie", "text": "late"}),
    ("message mom on whatsapp saying happy birthday", "whatsapp.message", {"name": "mom", "text": "happy birthday"}),
    ("play some arijit singh", "spotify.search", {"query": "arijit singh"}),
    ("put on the lo-fi beats playlist", "spotify.search", {"query": "lo-fi", "kind": "playlist"}),
    ("set the screen brightness to 40 percent", "mac.brightness", {"level": 40}),
    ("start a 50 minute pomodoro with 10 minute breaks", "timer.pomodoro", {"work_minutes": 50, "break_minutes": 10}),
    ("jump to 1:45 in this song", "music.seek", {"position": "1:45"}),
    ("translate what I copied to spanish", "clipboard.transform", {"how": "spanish"}),
    ("copy my wifi password hunter22 to the clipboard", "clipboard.set", {"text": "hunter22"}),
    ("find the invoice pdf from last week", "files.find", {"query": "invoice", "kind": "pdf"}),
    ("I need a two minute upbeat script for the launch video", "prompter.write",
     {"topic": "launch", "minutes": 2, "tone": "upbeat"}),
    ("make the teleprompter 160 words a minute", "prompter.speed", {"wpm": 160}),
    ("keep my mac awake for 45 minutes", "mac.keep_awake", {"minutes": 45}),
    ("find me a 30 minute slot on friday", "calendar.free_time", {"day": "friday", "minutes": 30}),
    ("open the budget spreadsheet", "files.open", {"query": "budget", "kind": "spreadsheet"}),
]

E2E = [  # (request, expected: tool name, a skill name, or "chain")
    ("set a timer for 10 minutes", "notch.start_timer"), ("what's the weather", "notch.show_weather"),
    ("pause the timer", "timer.pause"), ("start a pomodoro", "timer.pomodoro"),
    ("what do I have on friday", "calendar.agenda"), ("move my dentist to friday at 3", "calendar.move_event"),
    ("when am I free tomorrow", "calendar.free_time"), ("add milk to my to-dos", "notch.add_todo"),
    ("check off the reminder to call the bank", "reminders.complete"), ("star buy milk", "todos.star"),
    ("skip forward 30 seconds", "music.seek"), ("like this song", "music.like"), ("show the lyrics", "music.lyrics"),
    ("turn the brightness up", "mac.brightness"), ("take a screenshot", "mac.screenshot"),
    ("keep my mac awake for 2 hours", "mac.keep_awake"), ("turn on do not disturb", "mac.do_not_disturb"),
    ("what's on my clipboard", "clipboard.get"), ("summarize my clipboard", "clipboard.transform"),
    ("find the pdf I downloaded yesterday", "files.find"), ("search my notes for wifi", "notes.find"),
    ("write a 30 second teleprompter script about Autm", "prompter.write"), ("start the teleprompter", "prompter.start"),
    ("play my liked songs on spotify", "spotify.liked"), ("next song on spotify", "spotify.next"),
    ("set a 25 minute timer and play my liked songs on spotify", "chain"),
    ("open textedit", "open_app"), ("how big is my downloads folder", "terminal"),
    # said differently: Laya's job
    ("is my keyboard running low", "notch.show_batteries"), ("hold the countdown for a sec", "timer.pause"),
    ("time my focus in sprints with breaks", "timer.pomodoro"), ("what was the last thing I copied", "clipboard.get"),
    ("I need something to read on camera about our new feature", "prompter.write"),
    ("where did I write down the router password", "notes.find"), ("snap what's on my screen", "mac.screenshot"),
    ("I'm presenting, don't let the screen go dark", "mac.keep_awake"),
    ("can I squeeze in a call today", "calendar.free_time"), ("how hot is it outside", "notch.show_weather"),
]


def pct(n: int, d: int) -> float | None:
    return round(100 * n / d, 1) if d else None


def lat(xs: list[float]) -> dict:
    if not xs:
        return {}
    s = sorted(xs)
    return {"p50_ms": round(statistics.median(s), 1), "p95_ms": round(s[min(len(s) - 1, int(len(s) * 0.95))], 1)}


def heldout_requests(rng: random.Random) -> list[tuple[str, str | None]]:
    from .notch_data import _fill
    from .tool_data import laya_tools, phrasings
    from .notch_data import NEGATIVES

    out = []
    for t in laya_tools():
        for p in phrasings(t)[1]:
            out.append((_fill(p, rng), t.name))
    out += [(p, None) for p in NEGATIVES[1]]
    out += [(p, None) for p in ["draft a reply to the landlord", "click the blue button", "what is a black hole",
                                "message zoya that I'm late", "tell me a joke", "skip this song"]]
    return out


def bench_rules(rng: random.Random) -> dict:
    from ..agent import rules
    from ..tools import select
    from .notch_data import _fill
    from .tool_data import laya_tools, phrasings

    hit = right = total = 0
    for t in laya_tools():
        if not t.triggers:
            continue
        for p in phrasings(t)[0]:
            req = rules.clean(_fill(p, rng)) or p
            total += 1
            if pick := select.by_rule(req):
                hit += 1
                right += pick.tool.name == t.name
    near = ["go back a page", "search for RG", "open safari", "click the send button", "faster", "message mom that the weather is nice",
            "write an email about my calendar", "open the calendar app", "play blinding lights on spotify",
            "send the meeting notes to Priya", "find the calendar invite email", "close this tab", "write a todo app in python"]
    false_hits = [n for n in near if select.by_rule(rules.clean(n) or n)]
    return {"phrasings": total, "hit_rate": pct(hit, total), "right_when_hit": pct(right, hit),
            "near_misses": len(near), "false_hits": false_hits}


async def bench_laya(laya, rng: random.Random, gemma=None) -> dict:
    from ..agent.loop import LAYA_TOOLS
    from ..tools import select

    cases = heldout_requests(rng)
    right = wrong = none = neg_ok = negs = 0
    times, wrongs, misses = [], [], []
    for req, want in cases:
        t0 = time.perf_counter()
        pick = await select.by_laya(laya, req, LAYA_TOOLS, gemma=gemma)
        times.append((time.perf_counter() - t0) * 1000)
        got = pick.tool.name if pick else None
        if want is None:
            negs += 1
            neg_ok += got is None
            if got:
                wrongs.append((req, got, None))
        elif got == want:
            right += 1
        elif got is None:
            none += 1
            misses.append((req, want))
        else:
            wrong += 1
            wrongs.append((req, got, want))
    pos = len(cases) - negs
    return {"requests": len(cases), "tool_requests": pos, "right": pct(right, pos), "wrong_tool": pct(wrong, pos),
            "no_pick": pct(none, pos), "left_alone": pct(neg_ok, negs), "latency": lat(times),
            "wrong_examples": wrongs[:12], "missed_examples": misses[:12]}


async def bench_session(laya, gemma) -> dict:
    """Your own sentences from test sessions (labels with source "session", never trained on):
    exact phrase, else Laya (+ Gemma when unsure), against what they should have done."""
    import json as _json

    from ..actor.log import data_dir
    from ..agent import rules
    from ..agent.loop import LAYA_TOOLS
    from ..tools import select
    from .tool_data import RENAMED

    cases = []
    for f in sorted((data_dir() / "labels").glob("*.jsonl")):
        for line in f.read_text().splitlines():
            d = _json.loads(line)
            if d.get("source") == "session" and d.get("expect"):
                cases.append((d["request"], RENAMED.get(d["expect"], d["expect"])))
    right, rows = 0, []
    for said, want in cases:
        task = rules.clean(said) or said
        pick = select.by_rule(task)
        if pick is None:                                   # the Mac-wide actions' own phrases, as the app checks them
            from ..agent.apps import ADAPTERS
            from ..tools import registry
            pick = next((select.Pick(registry.for_intent(i), m, "rule", 1.0) for a in ADAPTERS if a.always
                         for i in a.intents if (m := i.trigger(a.strip_mention(task)))), None)
        pick = pick or await select.by_laya(laya, task, LAYA_TOOLS, gemma=gemma)
        got = pick.tool.name if pick else "none"
        ok = got == want
        right += ok
        rows.append({"said": said, "want": want, "got": got, "how": pick.how if pick else "-", "ok": ok})
    return {"requests": len(cases), "right": pct(right, len(cases)), "wrong": [r for r in rows if not r["ok"]]}


async def bench_gemma(gemma) -> dict:
    from ..tools import registry

    fields = fields_ok = calls_ok = 0
    times, bad = [], []
    for req, name, want in ARGS:
        t = registry.BY_NAME[name]
        t0 = time.perf_counter()
        calls = await gemma.tool_calls(req, [t.declaration()])
        times.append((time.perf_counter() - t0) * 1000)
        got = next((a for fn, a in calls if fn == t.fn), None)
        try:
            got = t.validate(got or {}, require=False)
        except Exception:
            got = {}
        ok_all = got is not None
        for k, v in want.items():
            fields += 1
            g = got.get(k)
            ok = g is not None and (g == v if isinstance(v, (int, float)) and not isinstance(v, bool)
                                    else str(v).lower() in str(g).lower())
            fields_ok += ok
            ok_all = ok_all and ok
        calls_ok += ok_all
        if not ok_all:
            bad.append((req, got, want))
    return {"requests": len(ARGS), "all_fields_right": pct(calls_ok, len(ARGS)), "fields_right": pct(fields_ok, fields),
            "latency": lat(times), "misses": bad[:10]}


async def bench_e2e(laya, gemma) -> dict:
    from ..actor.log import NullLog
    from ..agent import osa
    from ..agent.loop import AgentLoop
    from ..protocol import WidgetResult
    from ..tools import registry
    from tests.test_loop import APPS, FakeControl, FakeSession, tree      # run from backend/

    class Control(FakeControl):
        def __init__(self):
            super().__init__([tree()] * 60)

        async def widget(self, widget, action="show", text=None, seconds=None, **kw):
            return WidgetResult(ok=True, summary=f"{widget} {action}")

    async def quiet_osa(script, language="AppleScript", timeout=10):
        return "playing" if "player state" in script else ""

    real_osa, osa.run = osa.run, quiet_osa
    real_skill = AgentLoop._skill

    async def stub_skill(self, name, a, prefetch):          # don't open apps or type on the real Mac
        return f"[{name}]"
    AgentLoop._skill = stub_skill
    stubbed = {}
    for name in ("mac.screenshot", "mac.keep_awake", "clipboard.get", "clipboard.transform", "files.find", "files.open"):
        t = registry.BY_NAME[name]
        stubbed[name] = t.run

        async def fake(ctx, _n=name):
            return f"[{_n}]"
        t.run = fake
    right, rows, times = 0, [], []
    try:
        for req, want in E2E:
            s = FakeSession()
            loop = AgentLoop(s, laya, gemma, APPS, control=Control(), decisions=NullLog())
            t0 = time.perf_counter()
            await loop.run(req)
            times.append((time.perf_counter() - t0) * 1000)
            skill, app, key = getattr(loop, "routed", (None, None, None))
            got = skill
            if skill == "tool":
                pick = next((t for t in registry.TOOLS if t.name.split(".", 1)[1] == key and
                             ((t.app and t.app.name == app) or t.domain == {"Mac": "mac", "Notch": "notch"}.get(app, app))), None)
                got = pick.name if pick else f"{app}.{key}"
            ok = got == want
            right += ok
            rows.append({"request": req, "want": want, "got": got, "ok": ok})
    finally:
        osa.run = real_osa
        AgentLoop._skill = real_skill
        for name, run in stubbed.items():
            registry.BY_NAME[name].run = run
    return {"requests": len(E2E), "right": pct(right, len(E2E)), "latency": lat(times),
            "wrong": [r for r in rows if not r["ok"]]}


async def run(adapter: str, skip_gemma: bool, seed: int) -> dict:
    from ..models.base import ModelWorker
    from ..models.gemma import GemmaWriter
    from ..models.laya import LayaDecider

    w = ModelWorker()
    laya = LayaDecider(w)
    await laya.load()
    if adapter == "base":
        await laya.use_adapter(None, "base")
    elif adapter != "current":
        await laya.use_adapter(Path(adapter), Path(adapter).stem)
    gemma = None if skip_gemma else GemmaWriter(w)
    if gemma:
        await gemma.ensure_loaded()
    from ..tools import registry
    out = {"adapter": laya.adapter, "tools": len(registry.TOOLS), "when": time.strftime("%Y-%m-%d %H:%M"),
           "rules": bench_rules(random.Random(seed)), "laya": await bench_laya(laya, random.Random(seed)),
           "laya_gemma": await bench_laya(laya, random.Random(seed), gemma) if gemma else None}
    if gemma:
        out["gemma"] = await bench_gemma(gemma)
    out["e2e"] = await bench_e2e(laya, gemma)
    out["session"] = await bench_session(laya, gemma)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--adapter", default="current")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--skip-gemma", action="store_true")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--shortlist", type=int, default=None, help="tools Laya scores per request (0 = all)")
    args = ap.parse_args(argv)
    if args.shortlist is not None:
        from ..tools import select
        select.SHORTLIST = args.shortlist
    result = asyncio.run(run(args.adapter, args.skip_gemma, args.seed))
    text = json.dumps(result, indent=1, default=str)
    if args.out:
        args.out.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
