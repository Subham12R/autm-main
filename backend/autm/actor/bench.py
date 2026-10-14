"""Actor benchmark over snapshot fixtures: `python -m autm.actor.bench [--decider] [--verbose]`.

For every case, each planned step is ranked exactly as the actor ranks it. Reports:
  - top-1: the matcher alone
  - near-ties caught: wrong top-1s that the gap flagged for a double-check
  - with double-check: top-1 after the near-tie check (Clef yes/no with --decider; otherwise an
    oracle that assumes the check succeeds whenever the right element is in the top 3)
  - latency per decision (match + decide), p50 / p95
  - Gemma calls (must be 0: none of these steps write text)
Targets (plan M9): >= 85% with the double-check, <= 60 ms per decision, 0 Gemma calls.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time

from ..perception import snapshot
from . import decide
from .actor import candidates_for, query_for, rank_step
from .fixtures import Fixture, builtin, load_dir
from .intent import parse
from .log import data_dir
from .matcher import Element, cosine, embed_texts
from .text_need import TextNeed


def _ok(e: Element | None, want: str) -> bool:
    if e is None:
        return False
    label, _, ctx = (x.strip() for x in want.partition("@"))
    return e.label == label and (not ctx or e.context == ctx)


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else 0.0


async def run(fixtures: list[Fixture], decider=None, verbose: bool = False) -> dict:
    gemma_calls = TextNeed(None)
    n = top1 = checked_ok = ties = caught = wrong = 0
    ms: list[float] = []
    for fx in fixtures:
        els = snapshot.elements(fx.tree)
        for case in fx.cases:
            steps = parse(case.request).steps
            for i, (step, want) in enumerate(zip(steps, case.expect)):
                t = time.perf_counter()
                cands = candidates_for(step, els)
                sim = None
                if decider is not None:
                    sim = cosine(await decider.embed(embed_texts(query_for(step), cands)))
                ranking = rank_step(step, cands, sim)
                tie = ranking.gap < decide.GAP
                if decider is not None:
                    choice = await decide.decide(step.describe(), cands, ranking, yes_no=decider.yes_no,
                                                 state={"task": case.request, "step": step.describe()})
                    final = choice.element
                else:
                    best = cands[ranking.order[0]] if ranking.order else None
                    in_top3 = next((cands[j] for j in ranking.top(3) if _ok(cands[j], want)), None)
                    final = in_top3 if tie and in_top3 is not None else best
                ms.append((time.perf_counter() - t) * 1000)
                first = cands[ranking.order[0]] if ranking.order else None
                n += 1
                top1 += _ok(first, want)
                checked_ok += _ok(final, want)
                ties += tie
                if not _ok(first, want):
                    wrong += 1
                    caught += tie
                if verbose or not _ok(final, want):
                    mark = "ok " if _ok(final, want) else "BAD"
                    top = [f"{cands[j].label}:{s:.2f}" for j, s in zip(ranking.order[:3], ranking.scores[:3])]
                    print(f"  {mark} [{fx.name}] {case.request!r} step {i} ({step.describe()}) want {want!r}; "
                          f"gap {ranking.gap:.2f}{' TIE' if tie else ''}; top {top}")
    return {"n": n, "top1": top1 / max(1, n), "with_check": checked_ok / max(1, n), "near_ties": ties,
            "caught": f"{caught}/{wrong}", "p50_ms": statistics.median(ms) if ms else 0.0, "p95_ms": pct(ms, 0.95),
            "gemma_calls": gemma_calls.calls, "mode": "decider" if decider is not None else "oracle"}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--decider", action="store_true", help="load Clef for embeddings and the yes/no check (Mac)")
    ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args()
    fixtures = builtin() + load_dir(data_dir() / "fixtures")
    decider = None
    if args.decider:
        from ..models.base import ModelWorker
        from ..models.clef import ClefDecider
        from ..models.embedder import Embedder
        w = ModelWorker()
        decider = ClefDecider(w, Embedder(w))
        await decider.load()
    r = await run(fixtures, decider, args.verbose)
    print(f"\n{r['n']} steps over {len(fixtures)} fixtures ({r['mode']} double-check)")
    print(f"  top-1 (matcher alone)   {r['top1']:.0%}")
    print(f"  with double-check       {r['with_check']:.0%}   (target >= 85%)")
    print(f"  near-ties flagged       {r['near_ties']}   wrong top-1s caught by the gap: {r['caught']}")
    print(f"  per decision            p50 {r['p50_ms']:.1f} ms   p95 {r['p95_ms']:.1f} ms   (target <= 60 ms)")
    print(f"  Gemma calls             {r['gemma_calls']}   (target 0)")


if __name__ == "__main__":
    asyncio.run(main())
