"""Paraphrase labeled requests so Laya learns what they mean, not the exact words:
`python -m autm.learn.augment [--n 8]`.

For every `<data>/labels/*.jsonl` line with source "session" (what you actually said while testing),
Gemma writes n paraphrases: other ways people say the same thing, keeping app and site names and any
numbers. They're saved next to it as `<name>.paraphrases.jsonl` (source "paraphrase") and become
training data; the original sentences stay held out, so the benchmark's "your session" set measures
whether the meaning was learned.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path


_NUM = re.compile(r"\d+|\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\b", re.I)
# words that change what's asked: hiding isn't quitting, finding isn't "my history"
_SHIFTS = [(r"\b(?:minimi[sz]e|hide)", r"\b(?:close|shut|quit|kill)\b"),
           (r"\bfind\b", r"\b(?:history|recently|accessed|viewed|channel|account|session|watching)\b")]


def keeps_meaning(said: str, p: str) -> bool:
    """Drop paraphrases that add numbers (Gemma leaks the "How many: 8") or change the action."""
    if set(_NUM.findall(p.lower())) - set(_NUM.findall(said.lower())):
        return False
    return not any(re.search(a, said, re.I) and re.search(b, p, re.I) and not re.search(b, said, re.I)
                   for a, b in _SHIFTS)


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", text.lower())).strip()


def sources(folder: Path) -> list[Path]:
    return [p for p in sorted(folder.glob("*.jsonl")) if not p.name.endswith(".paraphrases.jsonl")]


async def run(n: int, only: str | None = None) -> None:
    from ..actor.log import data_dir
    from ..models.base import ModelWorker
    from ..models.gemma import GemmaWriter
    from .author import paraphrases

    folder = data_dir() / "labels"
    gemma = GemmaWriter(ModelWorker())
    await gemma.ensure_loaded()
    for src in sources(folder):
        if only and only not in src.name:
            continue
        out = src.with_name(src.stem + ".paraphrases.jsonl")
        rows, said_lines = [], {_key(json.loads(x)["request"]) for x in src.read_text().splitlines() if x.strip()}
        for line in src.read_text().splitlines():
            d = json.loads(line)
            if d.get("source") not in ("session", "flow") or not d.get("expect"):
                continue
            said = d["request"]
            for p in (await paraphrases(gemma, said, n))[1:]:          # [0] is the original
                if keeps_meaning(said, p) and _key(p) not in said_lines:     # a copy would leak the held-out set
                    rows.append({"request": p, "expect": d["expect"], "source": "paraphrase", "of": said})
        if not rows and out.exists() and out.stat().st_size:
            print(f"{src.name}: no paraphrases this time (Gemma failed?); kept the old {out.name}")
            continue
        out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        print(f"{src.name}: {len(rows)} paraphrases -> {out.name}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--file", default=None, help="only label files whose name contains this")
    args = ap.parse_args(argv)
    asyncio.run(run(args.n, args.file))


if __name__ == "__main__":
    main()
