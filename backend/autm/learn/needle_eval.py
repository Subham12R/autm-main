"""Score Needle on the held-out set: `python -m autm.learn.needle_eval [--weights F.cact] [--data F] [--out F.json]`.

The same shape as evaluate.py: accuracy per question kind and per app. A row is right when Needle's
calls are the expected ones, in order, with the expected arguments (strings compared case-blind;
rows marked "contains" pass when the expected words appear in what Needle filled in). An expected
empty list is right only when Needle makes no call. "Task success" is the share of flow rows (whole
requests, every step) that are fully right.

Calls the engine withheld (`suppressed_calls`, confidence < 0.1) count as no call, as at run time.
Run base and tuned weights in separate processes: the engine can't unload a tuned .cact.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

os.environ.setdefault("NEEDLE_TELEMETRY", "0")
os.environ.setdefault("DO_NOT_TRACK", "1")


def _norm(v: Any) -> Any:
    return v.strip().lower() if isinstance(v, str) else v


def arg_ok(want: Any, got: Any, contains: bool) -> bool:
    if isinstance(want, str) and isinstance(got, str):
        w, g = _norm(want), _norm(got)
        return w in g if contains else w == g
    if isinstance(want, (int, float)) and not isinstance(want, bool):
        try:
            return float(got) == float(want)
        except (TypeError, ValueError):
            return False
    return want == got


def calls_ok(want: list[dict], got: list[dict], contains: bool = False) -> bool:
    if len(want) != len(got):
        return False
    for w, g in zip(want, got):
        if w["name"] != g.get("name"):
            return False
        args = g.get("arguments") or {}
        for k, v in (w.get("arguments") or {}).items():
            if not arg_ok(v, args.get(k), contains):
                return False
    return True


def names_ok(want: list[dict], got: list[dict]) -> bool:
    return [w["name"] for w in want] == [g.get("name") for g in got]


def score(rows: list[dict], weights: str | None = None, floor: float = 0.0) -> dict:
    import needle

    by_kind: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])      # right, names right, n
    by_app: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    lat: list[float] = []
    wrong: list[dict] = []
    for r in rows:
        agent = needle.Needle(tools=r["tools"], weights=weights)
        t = time.perf_counter()
        try:
            out = agent.complete(r["query"])
        except (UnicodeDecodeError, RuntimeError) as err:     # engine error: counts as no call
            out = {"function_calls": [], "error": str(err)[:80]}
        lat.append((time.perf_counter() - t) * 1000)
        got = out.get("function_calls") or []
        if got and floor and (out.get("confidence") or 0) < floor:
            got = []
        contains = bool(r.get("contains")) or r["kind"] == "flow"
        ok = calls_ok(r["answers"], got, contains)
        k = by_kind[r["kind"]]
        k[0] += ok
        k[1] += names_ok(r["answers"], got)
        k[2] += 1
        if r.get("app"):
            by_app[r["app"]][0] += ok
            by_app[r["app"]][1] += 1
        if not ok and len(wrong) < 40:
            wrong.append({"query": r["query"][-160:], "want": r["answers"], "got": got,
                          "held": out.get("suppressed_calls"), "conf": out.get("confidence")})
    total = sum(v[2] for v in by_kind.values())
    right = sum(v[0] for v in by_kind.values())
    flows = by_kind.get("flow", [0, 0, 0])
    return {
        "weights": weights or "base",
        "tool_call_accuracy": round(right / total, 4) if total else None,
        "task_success": round(flows[0] / flows[2], 4) if flows[2] else None,
        "by_kind": {k: {"acc": round(v[0] / v[2], 4), "names": round(v[1] / v[2], 4), "n": v[2]}
                    for k, v in sorted(by_kind.items())},
        "by_app": {k: {"acc": round(v[0] / v[1], 4), "n": v[1]} for k, v in sorted(by_app.items())},
        "latency_ms": {"p50": round(statistics.median(lat), 1), "p95": round(sorted(lat)[int(len(lat) * .95) - 1], 1)}
        if lat else {},
        "n": total, "wrong_examples": wrong,
    }


def main(argv: list[str] | None = None) -> None:
    from ..actor.log import data_dir

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, default=data_dir() / "needle" / "needle-heldout.jsonl")
    ap.add_argument("--weights", default=None, help="a tuned .cact (default: the base Needle 3)")
    ap.add_argument("--floor", type=float, default=0.0, help="treat calls below this confidence as no call")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args(argv)
    rows = [json.loads(x) for x in a.data.read_text().splitlines() if x.strip()]
    if a.limit:
        rows = rows[: a.limit]
    result = score(rows, a.weights, a.floor)
    if a.out:
        a.out.write_text(json.dumps(result, indent=1))
    summary = {k: v for k, v in result.items() if k != "wrong_examples"}
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
