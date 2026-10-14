"""Decision log: every actor decision, and how it turned out, as local JSONL.

`~/Library/Application Support/Autm/decisions.jsonl` (override the folder with AUTM_DATA_DIR).
Each decision records the snapshot slice it saw, the question, the options, the choice, the
confidence and how it was made. Outcomes are appended later as `{"ref": id, "outcome": ...}`
lines: ok, failed, denied, corrected (with the element the user picked), redone.
Answers to "which one?" and corrections show where the matcher and Clef went wrong.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterator

from .. import guard
from .matcher import Element

log = logging.getLogger("autm.decisions")

MAX_BYTES = 50 * 1024 * 1024          # rotate past this (keeps one .1 backup)


def data_dir() -> Path:
    if d := os.environ.get("AUTM_DATA_DIR"):
        return Path(d).expanduser()
    return Path.home() / "Library" / "Application Support" / "Autm"


def _el(e: Element) -> dict[str, Any]:
    d = {k: v for k, v in asdict(e).items() if v not in (None, (), "", False) or k in ("enabled",)}
    d.pop("id", None)                 # ids are only valid within one tree
    if e.kind in ("field", "search"):
        d.pop("value", None)          # what's typed in a field (drafts, messages, codes) stays off disk
    for k, v in list(d.items()):
        if isinstance(v, str):
            d[k] = guard.redact(v)
    if "actions" in d:
        d["actions"] = list(d["actions"])
    return d


class DecisionLog:
    def __init__(self, path: Path | None = None, enabled: bool = True):
        self.path = path or data_dir() / "decisions.jsonl"
        self.enabled = enabled            # Settings › Privacy can turn it off

    def _write(self, entry: dict) -> None:
        if not self.enabled:
            return
        try:
            guard.private_dir(self.path.parent)
            if self.path.exists() and self.path.stat().st_size > MAX_BYTES:
                self.path.replace(self.path.with_suffix(".jsonl.1"))
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            log.warning("decision log write failed: %s", e)

    def decision(self, *, task: str, step: str, app: str | None, options: list[Element], choice: Element | None,
                 how: str, confidence: float, scores: list[float] | None = None, yes: list[float] | None = None,
                 snapshot: list[Element] | None = None) -> str:
        id_ = uuid.uuid4().hex[:12]
        self._write({
            "id": id_, "ts": round(time.time(), 3), "task": guard.redact(task), "step": guard.redact(step), "app": app,
            "question": f"Which element to use to {step}?",
            "options": [_el(e) for e in options],
            "choice": options.index(choice) if choice in options else (_el(choice) if choice else None),
            "how": how, "confidence": round(confidence, 4),
            "scores": [round(s, 4) for s in (scores or [])], "yes": [round(y, 4) for y in (yes or [])],
            "snapshot": [_el(e) for e in (snapshot or [])][:60],
        })
        return id_

    def route(self, *, kind: str, task: str, options: list[str], choice: int, how: str, confidence: float,
              **extra: Any) -> str:
        """A request-level decision (which tool): one choice among labels, plus e.g. the tool's name."""
        id_ = uuid.uuid4().hex[:12]
        self._write({"id": id_, "ts": round(time.time(), 3), "kind": kind, "task": guard.redact(task),
                     "options": options, "choice": choice, "how": how, "confidence": round(confidence, 4), **extra})
        return id_

    def outcome(self, ref: str, outcome: str, **extra: Any) -> None:
        entry = {"ref": ref, "ts": round(time.time(), 3), "outcome": outcome}
        for k, v in extra.items():
            entry[k] = _el(v) if isinstance(v, Element) else (guard.redact(v) if isinstance(v, str) else v)
        self._write(entry)

    def read(self) -> Iterator[dict]:
        """Decisions with their latest outcome merged in (`outcome`, plus `picked` for corrections)."""
        if not self.path.exists():
            return iter(())
        decisions: dict[str, dict] = {}
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "ref" in entry:
                    if d := decisions.get(entry["ref"]):
                        d.update({k: v for k, v in entry.items() if k not in ("ref", "ts")})
                elif "id" in entry:
                    decisions[entry["id"]] = entry
        return iter(decisions.values())


class NullLog(DecisionLog):
    """For tests and when logging is off."""

    def __init__(self) -> None:
        super().__init__(Path(os.devnull))
        self.entries: list[dict] = []

    def _write(self, entry: dict) -> None:
        self.entries.append(entry)
