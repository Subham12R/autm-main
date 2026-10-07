#!/usr/bin/env python3
"""UI audit: render every notch state to PNGs and check them. Kept as a regression test.

    scripts/ui_audit.py [--out DIR] [--no-build] [--baseline DIR]

1. builds the Debug app (xcodebuild, into build/dd) unless --no-build
2. launches it with -AUTMUIAudit DIR (AUTM/App/UIAudit.swift): every state - sleeping, idle, listening,
   working, done, failed, Autopilot, approvals, questions, on a meeting, a meeting soon, the HUDs, a timer,
   learning - on a notched Mac and as the floating island, every hub tab empty and full, and every
   Settings page loading and filled in
3. checks each PNG:
   - rendered at all (every state in states.json has a non-blank PNG)
   - nothing overflows the panel: the notch's black never reaches the image's left, right or bottom edge
     (the panel is larger than any state; reaching its edge means something grew past its layout)
   - with --baseline: how much each state changed against an earlier run (before/after pages)
4. writes DIR/index.html, a contact sheet, and exits non-zero if a check failed
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "build" / "dd" / "Build" / "Products" / "Debug" / "autm-main.app" / "Contents" / "MacOS" / "autm-main"
MIN_STATES = 100
EDGE = 2                     # px band at the edge that must stay background


def build() -> None:
    subprocess.run(["xcodebuild", "-project", str(ROOT / "autm-main.xcodeproj"), "-scheme", "autm-main",
                    "-configuration", "Debug", "-derivedDataPath", str(ROOT / "build" / "dd"), "build", "-quiet"],
                   check=True)


def render(out: Path, timeout: float = 240) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    for p in out.glob("*.png"):
        p.unlink()
    (out / "states.json").unlink(missing_ok=True)
    proc = subprocess.Popen([str(APP), "-AUTMUIAudit", str(out)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t = time.time()
    while proc.poll() is None and time.time() - t < timeout:
        time.sleep(0.5)
    if proc.poll() is None:
        proc.kill()
        raise SystemExit("the app didn't finish rendering in time")
    return json.loads((out / "states.json").read_text())["states"]


def load(path: Path):
    from PIL import Image
    return Image.open(path).convert("RGB")


def check(img) -> list[str]:
    """Problems with one rendered state."""
    import numpy as np
    a = np.asarray(img).astype(int)
    h, w, _ = a.shape
    problems = []
    if a.std() < 1:
        return ["blank"]
    dark = a.sum(axis=2) < 120                  # the notch's black, and anything drawn on it
    for name, band in (("left", dark[:, :EDGE]), ("right", dark[:, w - EDGE:]), ("bottom", dark[h - EDGE:, :])):
        if band.any():
            problems.append(f"overflows the {name} edge")
    return problems


def diff(a, b) -> float:
    import numpy as np
    if a.size != b.size:
        return 1.0
    x, y = np.asarray(a).astype(int), np.asarray(b).astype(int)
    return float((np.abs(x - y).sum(axis=2) > 30).mean())


def sheet(out: Path, rows: list[dict], baseline: Path | None) -> None:
    cells = []
    for r in rows:
        before = f'<img src="{os.path.relpath(baseline / (r["name"] + ".png"), out)}">' if baseline else ""
        note = ", ".join(r["problems"]) or "ok"
        changed = f' · {r["changed"]:.1%} changed' if r.get("changed") is not None else ""
        cells.append(f'<figure class="{"bad" if r["problems"] else ""}">{before}<img src="{r["name"]}.png">'
                     f'<figcaption>{r["name"]} · {note}{changed}</figcaption></figure>')
    (out / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>UI audit</title><style>body{font:13px system-ui;background:#111;"
        "color:#ddd;margin:16px}figure{display:inline-block;margin:8px;vertical-align:top}img{width:380px;display:block;"
        "border:1px solid #333}.bad figcaption{color:#f87171}</style>" + "".join(cells))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "ui-audit" / "latest")
    ap.add_argument("--baseline", type=Path, default=None)
    ap.add_argument("--no-build", action="store_true")
    a = ap.parse_args()
    if not a.no_build:
        build()
    names = render(a.out)
    rows, failed = [], 0
    for n in names:
        p = a.out / f"{n}.png"
        if not p.exists():
            rows.append({"name": n, "problems": ["missing"]})
            failed += 1
            continue
        img = load(p)
        # the overflow check is for the notch over a light backdrop; Settings pages are dark all over
        problems = check(img) if not n.startswith("settings") else (["blank"] if check(img) == ["blank"] else [])
        row = {"name": n, "problems": problems}
        if a.baseline and (a.baseline / f"{n}.png").exists():
            row["changed"] = diff(load(a.baseline / f"{n}.png"), img)
        rows.append(row)
        failed += bool(problems)
    if len(names) < MIN_STATES:
        print(f"only {len(names)} states rendered (expected at least {MIN_STATES})")
        failed += 1
    sheet(a.out, rows, a.baseline)
    (a.out / "report.json").write_text(json.dumps(rows, indent=1))
    for r in rows:
        if r["problems"]:
            print(f"FAIL {r['name']}: {', '.join(r['problems'])}")
    print(f"{len(names)} states, {failed} problems -> {a.out / 'index.html'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
