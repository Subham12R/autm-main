"""Versioned Laya head weights: `<data>/laya-adapters/vN.safetensors` (+ vN.json metrics).

`current` names the version in use ("base" = the shipped checkpoint). Every accepted training
run adds a version; older ones stay on disk, so rolling back is just moving the pointer.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..actor.log import data_dir

BASE = "base"


@dataclass
class Version:
    name: str                 # "v3"
    weights: Path
    metrics: dict


class Adapters:
    def __init__(self, folder: Path | None = None, suffix: str = ".safetensors"):
        self.folder = folder or data_dir() / "laya-adapters"
        self.suffix = suffix                       # Needle's versions are whole .cact files

    def versions(self) -> list[Version]:
        out = []
        for w in self.folder.glob(f"v*{self.suffix}") if self.folder.is_dir() else []:
            if not re.fullmatch(r"v\d+", w.stem):
                continue
            m = w.with_suffix(".json")
            out.append(Version(w.stem, w, json.loads(m.read_text()) if m.exists() else {}))
        return sorted(out, key=lambda v: int(v.name[1:]))

    def next_name(self) -> str:
        vs = self.versions()
        return f"v{int(vs[-1].name[1:]) + 1 if vs else 1}"

    def path(self, name: str) -> Path:
        return self.folder / f"{name}{self.suffix}"

    @property
    def current(self) -> str:
        p = self.folder / "current"
        name = p.read_text().strip() if p.exists() else BASE
        return name if name == BASE or self.path(name).exists() else BASE

    def set_current(self, name: str) -> None:
        if name != BASE and not self.path(name).exists():
            raise FileNotFoundError(name)
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "current").write_text(name + "\n")

    def current_weights(self) -> Path | None:
        name = self.current
        return None if name == BASE else self.path(name)

    def previous(self) -> str:
        """The version before the current one (for rollback)."""
        names = [BASE] + [v.name for v in self.versions()]
        cur = self.current
        i = names.index(cur) if cur in names else 0
        return names[max(0, i - 1)]

    def record(self, name: str, metrics: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path(name).with_suffix(".json").write_text(json.dumps(metrics, indent=2) + "\n")
