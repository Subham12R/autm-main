"""Latency benchmark for the local models: `python -m autm.bench`.

Prints load times, warm per-call latency (p50/p95) for the Laya decisions the loop makes,
and Gemma time-to-first-token / tokens per second per skill.
"""

from __future__ import annotations

import asyncio
import statistics
import time

from .agent.rules import AppIndex, match
from .models.base import ModelWorker
from .models.gemma import GemmaWriter
from .models.laya import LayaDecider

LABELS = [f'button "{w}"' for w in (
    "Reply", "Reply All", "Forward", "Archive", "Delete", "Junk", "Flag", "Mute", "Move", "Print",
    "New Message", "Get Mail", "Search", "Filter", "Mailboxes", "Inbox", "Sent", "Drafts", "Trash", "Settings",
)] + [f'text field "{w}"' for w in ("To", "Cc", "Subject", "Search mail")] + \
    [f'row "Message {i} from Sam"' for i in range(16)]


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


async def timed(n: int, fn) -> list[float]:
    out = []
    for _ in range(n):
        t = time.perf_counter()
        await fn()
        out.append((time.perf_counter() - t) * 1000)
    return out


def row(name: str, xs: list[float]) -> None:
    print(f"  {name:<34} p50 {statistics.median(xs):7.1f} ms   p95 {pct(xs, 0.95):7.1f} ms")


async def main() -> None:
    worker = ModelWorker()
    print("rules")
    apps = AppIndex()
    row("rule match (open Safari)", await timed(200, lambda: asyncio.sleep(0, match("open Safari", apps))))

    print("laya")
    laya = LayaDecider(worker)
    t = time.perf_counter()
    await laya.load()
    print(f"  load + warm-up                     {time.perf_counter() - t:7.2f} s")
    row("route (7 skills)", await timed(20, lambda: laya.route("archive the email from Sam", "Mail")))
    state = {"task": "archive the email from Sam", "app": "Mail", "done so far": "nothing yet", "focused": "nothing"}
    row(f"step ({len(LABELS)} elements, shortlist 16)", await timed(20, lambda: laya.step(state, LABELS)))
    row("step (12 elements, no shortlist)", await timed(20, lambda: laya.step(state, LABELS[:12])))
    row("check (1 noul)", await timed(20, lambda: laya.check(state, "The email was archived.")))
    d = await laya.step(state, LABELS)
    print(f"  -> picks {LABELS[d.target] if d.target is not None else None!r} ({d.target_confidence:.2f}), "
          f"action {d.action}, risky {d.risky:.2f}")

    print("gemma")
    gemma = GemmaWriter(worker)
    t = time.perf_counter()
    await gemma.ensure_loaded()
    print(f"  load + warm-up                     {time.perf_counter() - t:7.2f} s")
    for skill, prompt, fn in [
        ("command", "How big is my Downloads folder?", lambda: gemma.generate("command", "How big is my Downloads folder?", 60)),
        ("compose", "Write a two-line thank-you note to Sam for lunch.",
         lambda: gemma.generate("compose", "Write a two-line thank-you note to Sam for lunch.", 80)),
    ]:
        gens = []
        for _ in range(4):
            gens.append(await fn())
        warm = gens[1:]
        print(f"  {skill:<10} ttft p50 {statistics.median(g.ttft_ms for g in warm):6.0f} ms   "
              f"{statistics.median(g.tps for g in warm):5.0f} tok/s   ({warm[-1].tokens} tok)  -> {warm[-1].text[:70]!r}")
    cmd, why = await gemma.command("How big is my Downloads folder?")
    print(f"  command() -> {cmd!r} ({why})")


if __name__ == "__main__":
    asyncio.run(main())
