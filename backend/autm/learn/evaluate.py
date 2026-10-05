"""Benchmark Laya's head on example files: `python -m autm.learn.evaluate --data F [--data F2] [--adapter A]`.

--adapter base     the shipped head
--adapter current  whatever the app uses now (default)
--adapter PATH     a laya-adapters/vN.safetensors file

Reports accuracy per question kind (element choice, yes/no, routing, dictation guard) and per
app. With --heldout-only, only the trainer's held-out groups of each file are scored (the same
split train.py uses), so trained and untrained numbers are comparable.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import defaultdict
from pathlib import Path

from .. import prompts
from .data import Example, load, split

NOTCH_FLOOR, NOTCH_MARGIN = 0.5, 0.15        # the pipeline's YES_FLOOR / MARGIN


def kind_of(e: Example) -> str:
    if e.group.startswith(("notch", "tool:")):
        return "notch gate" if e.question["instructions"] == prompts.LAYA_IS_NOTCH else "tool pick"
    if e.group.startswith("route:"):
        return "routing"
    if e.group.startswith("guard:"):
        return "dictation guard"
    return "element choice" if e.question["type"] == "choice" else "element yes/no"


async def score(laya, examples: list[Example]) -> dict:
    by_kind: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_app: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    route_groups: dict[str, dict] = {}
    notch_groups: dict[str, list] = {}           # request -> [(p, instructions, target)]
    t = time.perf_counter()
    for e in examples:
        if e.target < 0:
            continue
        r = await laya.predict(e.state, {"q": e.question})
        a = r["answers"]["q"]
        if e.question["type"] == "choice":
            ok = a["choice"] == e.question["criteria"][e.target]
        else:
            ok = (a["noul"] >= 0.5) == bool(e.target)
        k = kind_of(e)
        if k == "tool pick":                       # judged per request, like the selector decides
            notch_groups.setdefault(json.dumps(e.state, sort_keys=True), []).append((a["noul"], e.target))
            continue
        if k == "routing":                         # routing is judged per request: did the right skill win?
            g = route_groups.setdefault(json.dumps(e.state, sort_keys=True), {"best": (-1.0, None), "right": None})
            if a["noul"] > g["best"][0]:
                g["best"] = (a["noul"], e.question["instructions"])
            if e.target == 1:
                g["right"] = e.question["instructions"]
            continue
        by_kind[k][0] += ok
        by_kind[k][1] += 1
        app = e.state.get("app", "-") if isinstance(e.state, dict) else "-"
        by_app[app][0] += ok
        by_app[app][1] += 1
    for answers in notch_groups.values():
        ranked = sorted(answers, reverse=True)
        best, second = ranked[0][0], ranked[1][0] if len(ranked) > 1 else 0.0
        picked = best >= NOTCH_FLOOR and best - second >= NOTCH_MARGIN
        right = any(t == 1 for _, t in answers)
        by_kind["tool pick"][0] += (picked and ranked[0][1] == 1) if right else not picked
        by_kind["tool pick"][1] += 1
    for g in route_groups.values():
        by_kind["routing"][0] += g["best"][1] == g["right"]
        by_kind["routing"][1] += 1
    pct = lambda v: round(100 * v[0] / v[1], 1) if v[1] else None
    return {"kinds": {k: {"acc": pct(v), "n": v[1]} for k, v in sorted(by_kind.items())},
            "apps": {k: {"acc": pct(v), "n": v[1]} for k, v in sorted(by_app.items())},
            "ms_per_question": round((time.perf_counter() - t) * 1000 / max(1, len(examples)), 1)}


async def run(paths: list[Path], adapter: str, heldout_only: bool) -> dict:
    from ..models.base import ModelWorker
    from ..models.laya import LayaDecider

    laya = LayaDecider(ModelWorker())
    await laya.load()                               # loads the current adapter
    if adapter == "base":
        await laya.use_adapter(None, "base")
    elif adapter != "current":
        await laya.use_adapter(Path(adapter), Path(adapter).stem)
    out = {"adapter": laya.adapter}
    for p in paths:
        ex = load(p)
        if heldout_only:
            ex = split(ex)[1]
        out[p.name] = await score(laya, ex)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, action="append", required=True)
    ap.add_argument("--adapter", default="current")
    ap.add_argument("--heldout-only", action="store_true")
    args = ap.parse_args(argv)
    print(json.dumps(asyncio.run(run(args.data, args.adapter, args.heldout_only)), indent=1))


if __name__ == "__main__":
    main()
