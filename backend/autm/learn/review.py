"""Review a test session: `python -m autm.learn.review [--log F] [--since "YYYY-MM-DD HH:MM"] [--json]`.

Reads the `review {...}` line the agent logs for every request (captured with
`log stream --predicate 'subsystem == "autm"' >> <data>/testing/session.log`), plus the app's own
errors, and prints one row per request: what was said, where it went (tool / skill, and how it was
picked), the arguments, what was asked or approved, the result, and where the time went. Flags the
ones worth a look: failures, slow requests, questions back, denied approvals, Gemma tie-breaks, and
requests that fell through to the generic routes.

`--labels` writes `<data>/testing/to-label.jsonl`: one line per flagged request with an empty
`expect` field, for labeling (a tool name, a skill name, or "none"). Labeled lines (`<data>/labels/*.jsonl`)
are what learn/benchmark.py's "session" score checks Clef's picks against.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

GENERIC = {"ui_action", "ask_user", "compose_text", "terminal", "form_fill", "answer"}
SLOW_MS = 6000
_MS = re.compile(r"(\w+)=(\d+)ms")


def data_dir() -> Path:
    from ..actor.log import data_dir as d
    return d()


def default_logs() -> list[Path]:
    """The app's own log files (oldest rotation first), then a `log stream` capture if there is one."""
    logs = data_dir() / "logs"
    files = sorted(logs.glob("autm.log*"), key=lambda p: -int(p.suffix[1:]) if p.suffix[1:].isdigit() else 0)
    files += sorted(logs.glob("app.log*"), key=lambda p: -int(p.suffix[1:]) if p.suffix[1:].isdigit() else 0)
    capture = data_dir() / "testing" / "session.log"
    return [*files, *([capture] if capture.exists() else [])]


def records(log: Path, since: str | None = None) -> tuple[list[dict], list[str]]:
    out, app_errors = [], []
    for line in log.read_text(errors="replace").splitlines():
        stamp = line[:19]
        if since and stamp < since:
            continue
        if " review {" in line:
            try:
                r = json.loads(line.split(" review ", 1)[1])
            except json.JSONDecodeError:
                continue
            r["at"] = stamp
            out.append(r)
        elif re.search(r"\s(E|F)\s+autm-main", line) or "Traceback" in line or " ERROR " in line:
            app_errors.append(line.split("py | ")[-1][:240])
    return out, app_errors


def stages(r: dict) -> dict[str, int]:
    return {k: int(v) for k, v in _MS.findall(str(r.get("ms", "")))}


def flags(r: dict) -> list[str]:
    f = []
    if not r.get("ok"):
        f.append("denied" if r.get("denied") else "failed")
    total = stages(r).get("total", 0)
    if total > SLOW_MS:
        f.append(f"slow {total / 1000:.1f}s")
    if r.get("asks"):
        f.append("asked")
    if any(c.get("approved") is False for c in r.get("confirms", [])):
        f.append("said no")
    picks = r.get("picks") or []
    if any(p.get("how") == "gemma" for p in picks):
        f.append("gemma picked")
    if any(p.get("how") == "decider" and p.get("confidence", 1) < 0.65 for p in picks):
        f.append("decider unsure")
    if r.get("route") in GENERIC:
        f.append(f"fell to {r['route']}")
    return f


def where(r: dict) -> str:
    ran = [x["tool"] for x in r.get("ran") or []]
    if ran:
        return " + ".join(ran)
    picks = [p["tool"] for p in r.get("picks") or []]
    return " + ".join(picks) or str(r.get("route"))


def table(rows: list[dict]) -> str:
    lines = []
    for i, r in enumerate(rows, 1):
        st = stages(r)
        how = ",".join(sorted({p.get("how", "") for p in r.get("picks") or []})) or "-"
        args = "; ".join(json.dumps(x.get("args"), ensure_ascii=False) for x in r.get("ran") or [] if x.get("args"))
        lines.append(f"{i:>3}. [{r['at'][11:19]}] {r.get('source', '?')[:5]:5} {'OK ' if r.get('ok') else 'BAD'} "
                     f"{r.get('said', '')!r}\n      -> {where(r)} (how: {how}) {args}\n"
                     f"      = {r.get('summary', '')!r}  [{st.get('total', 0)} ms: route {st.get('route', 0)}]"
                     + (f"\n      ! {', '.join(flags(r))}" if flags(r) else "")
                     + "".join(f"\n      ? {a['q']!r} -> {a['a']!r}" for a in r.get("asks") or [])
                     + "".join(f"\n      ✓ {c['q']!r} -> {c.get('approved')}" for c in r.get("confirms") or []))
    return "\n".join(lines)


def summary(rows: list[dict]) -> dict:
    n = len(rows) or 1
    totals = sorted(stages(r).get("total", 0) for r in rows)
    by_how: dict[str, int] = {}
    for r in rows:
        for p in r.get("picks") or [{"how": "skill:" + str(r.get("route"))}]:
            by_how[p.get("how", "?")] = by_how.get(p.get("how", "?"), 0) + 1
    return {"requests": len(rows), "ok": round(100 * sum(bool(r.get("ok")) for r in rows) / n, 1),
            "flagged": sum(bool(flags(r)) for r in rows), "voice": sum(r.get("source") == "voice" for r in rows),
            "p50_ms": totals[len(totals) // 2] if totals else 0, "p95_ms": totals[int(len(totals) * 0.95)] if totals else 0,
            "picked_by": by_how}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--log", type=Path, default=None)
    ap.add_argument("--since", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--labels", action="store_true", help="write flagged requests to testing/to-label.jsonl")
    args = ap.parse_args(argv)
    rows, errors = [], []
    for log in ([args.log] if args.log else default_logs()):
        r, e = records(log, args.since)
        rows += r
        errors += e
    seen, uniq = set(), []                       # the same request can be in the capture and the app's log
    for r in sorted(rows, key=lambda r: r["at"]):
        key = (r["at"], r.get("said"))
        if key not in seen:
            seen.add(key)
            uniq.append(r)
    rows = uniq
    if args.json:
        print(json.dumps({"summary": summary(rows), "rows": rows, "app_errors": errors}, ensure_ascii=False, indent=1))
        return
    print(json.dumps(summary(rows)))
    print(table(rows))
    if errors:
        print("\napp errors:")
        for e in dict.fromkeys(errors):
            print("  ", e)
    if args.labels:
        out = data_dir() / "testing" / "to-label.jsonl"
        with out.open("w") as f:
            for r in rows:
                if flags(r):
                    f.write(json.dumps({"request": r.get("task") or r.get("said"), "said": r.get("said"), "got": where(r),
                                        "flags": flags(r), "expect": ""}, ensure_ascii=False) + "\n")
        print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
