"""Autm's long-term memory: what it did, what worked, what failed and why. Local SQLite + sqlite-vec.

<data>/memory.db, embeddings from the small sentence encoder (models/embedder.py, always loaded; 384
numbers per task). A memory.db written with vectors of another size (the old 1024-d ones) is
re-embedded on first use. Kinds:

  outcome     a task, how it was routed, which tool ran with what, ok or not and the summary
  reflection  after a failure: the cause, what to do instead ("avoid notch.add_todo for this"),
              written by the agent loop. The next similar request reads it before routing
  shortcut    after the same task succeeded the same way PROMOTE times: run that route directly

Before routing, `advice(task)` recalls the closest episodes (cosine distance <= NEAR): tools to avoid,
a shortcut to take, notes for the planner. After the task, `remember(...)` writes the outcome (deduped:
the same task, route and result just counts up), a reflection on failure, a shortcut on repeat success.

Growth is capped: duplicates merge, every row's weight decays (half-life 30 days; reflections and
shortcuts 90), rows that decay below FLOOR are dropped, and past MAX_ROWS the oldest failures of a task
fold into one summary row. Settings › Memory lists it and wipes it (one row or everything).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from . import guard
from .models.embedder import DIM

log = logging.getLogger("autm.memory")

NEAR = 0.12                 # cosine distance for "the same kind of request"; set for the old 1024-d encoder,
                            # strict for MiniLM (a close paraphrase ~0.05-0.1): re-measure on real sessions
PROMOTE = 3                 # successes the same way before it becomes a shortcut
HALF_LIFE_DAYS = {"outcome": 30.0, "reflection": 90.0, "shortcut": 90.0, "summary": 60.0}
FLOOR = 0.05
MAX_ROWS = 2000
KEEP_PER_TASK = 5           # past MAX_ROWS: failures of one task beyond this fold into a summary

Embed = Callable[[list[str]], Awaitable[Any]]


@dataclass
class Episode:
    id: int
    kind: str
    task: str
    route: str = ""
    tool: str = ""
    args: dict = field(default_factory=dict)
    ok: bool = False
    summary: str = ""
    cause: str = ""
    fix: str = ""
    count: int = 1
    created: float = 0.0
    used: float = 0.0
    distance: float = 0.0

    def weight(self, now: float | None = None) -> float:
        age = ((now or time.time()) - (self.used or self.created)) / 86400
        return self.count * 0.5 ** (age / HALF_LIFE_DAYS.get(self.kind, 30.0))


@dataclass
class Advice:
    avoid_tools: set[str] = field(default_factory=set)
    avoid_routes: set[str] = field(default_factory=set)
    shortcut: Episode | None = None
    notes: list[str] = field(default_factory=list)
    recalled: list[Episode] = field(default_factory=list)


def norm(task: str) -> str:
    return re.sub(r"[^\w\s]", "", task.lower()).strip()


class Memory:
    def __init__(self, path: Path | None = None, embed: Embed | None = None, dim: int = DIM):
        if path is None:
            from .actor.log import data_dir
            path = data_dir() / "memory.db"
        self.path = path
        self.embed = embed or hashed_embed(dim)
        self.dim = dim
        self._db: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._stale = False                     # vectors table rebuilt: re-embed the stored tasks

    # MARK: storage

    @property
    def db(self) -> sqlite3.Connection:
        if self._db is None:
            import sqlite_vec
            guard.private_dir(self.path.parent)
            db = sqlite3.connect(str(self.path), check_same_thread=False)
            db.enable_load_extension(True)
            sqlite_vec.load(db)
            db.enable_load_extension(False)
            old = db.execute("select sql from sqlite_master where name='vectors'").fetchone()
            if old and f"float[{self.dim}]" not in old[0]:       # another encoder's vectors: unusable
                log.info("memory: vectors are not %d-d; rebuilding them", self.dim)
                db.execute("drop table vectors")
                self._stale = True
            db.executescript(f"""
                create table if not exists episodes (
                  id integer primary key, kind text not null, task text not null, norm text not null,
                  route text default '', tool text default '', args text default '{{}}', ok integer default 0,
                  summary text default '', cause text default '', fix text default '', count integer default 1,
                  created real not null, used real not null);
                create index if not exists episodes_norm on episodes(norm, kind);
                create virtual table if not exists vectors using vec0(embedding float[{self.dim}] distance_metric=cosine);
            """)
            db.commit()
            self.path.chmod(0o600)
            self._db = db
        return self._db

    async def _reembed(self) -> None:
        """After a rebuild: one vector per stored row, from its task (call with the lock held)."""
        if not self._stale:
            return
        rows = self.db.execute("select id, task from episodes").fetchall()
        self.db.execute("delete from vectors")                  # a retry after a failed embed starts over
        for i in range(0, len(rows), 64):
            for (rid, _), vec in zip(rows[i:i + 64], await self._vectors([t for _, t in rows[i:i + 64]])):
                self.db.execute("insert into vectors(rowid, embedding) values (?, ?)", (rid, vec))
        self.db.commit()
        self._stale = False
        log.info("memory: re-embedded %d rows", len(rows))

    async def _vectors(self, texts: list[str]) -> list[bytes]:
        import numpy as np
        import sqlite_vec
        v = np.asarray(await self.embed(texts), dtype=np.float32).reshape(len(texts), -1)[:, : self.dim]
        return [sqlite_vec.serialize_float32(r.tolist()) for r in v]

    async def _vector(self, text: str) -> bytes:
        return (await self._vectors([text]))[0]

    def _row(self, r: tuple, distance: float = 0.0) -> Episode:
        return Episode(id=r[0], kind=r[1], task=r[2], route=r[4], tool=r[5], args=json.loads(r[6] or "{}"),
                       ok=bool(r[7]), summary=r[8], cause=r[9], fix=r[10], count=r[11], created=r[12], used=r[13],
                       distance=distance)

    def _add(self, kind: str, task: str, vec: bytes, **f: Any) -> int:
        now = time.time()
        cur = self.db.execute(
            "insert into episodes(kind, task, norm, route, tool, args, ok, summary, cause, fix, count, created, used) "
            "values (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (kind, guard.redact(task)[:300], norm(task), f.get("route", ""), f.get("tool", ""),
             json.dumps(f.get("args") or {}, default=str)[:2000], int(bool(f.get("ok"))),
             guard.redact(f.get("summary", ""))[:300], guard.redact(f.get("cause", ""))[:300],
             guard.redact(f.get("fix", ""))[:300], f.get("count", 1), now, now))
        self.db.execute("insert into vectors(rowid, embedding) values (?, ?)", (cur.lastrowid, vec))
        return int(cur.lastrowid)

    # MARK: recall

    async def recall(self, task: str, k: int = 8, near: float = NEAR) -> list[Episode]:
        async with self._lock:
            await self._reembed()
            vec = await self._vector(task)
            rows = self.db.execute(
                "select e.*, v.distance from vectors v join episodes e on e.id = v.rowid "
                "where v.embedding match ? and k = ? order by v.distance", (vec, k)).fetchall()
        out = [self._row(r[:-1], r[-1]) for r in rows if r[-1] <= near]
        now = time.time()
        return sorted(out, key=lambda e: (e.distance, -e.weight(now)))

    async def advice(self, task: str) -> Advice:
        a = Advice()
        try:
            eps = await self.recall(task)
        except Exception:
            log.exception("memory recall failed")
            return a
        a.recalled = eps
        for e in eps:
            if e.kind == "reflection":
                if e.tool:
                    a.avoid_tools.add(e.tool)
                if e.route and not e.tool:
                    a.avoid_routes.add(e.route)
                a.notes.append(f"Last time: {e.cause}" + (f". Instead: {e.fix}" if e.fix else ""))
            elif e.kind == "shortcut" and a.shortcut is None and norm(e.task) == norm(task):
                # only the same request: "start my focus timer" shouldn't replay for "a 5 minute timer"
                a.shortcut = e
        if a.shortcut and a.shortcut.tool in a.avoid_tools:
            a.shortcut = None
        return a

    # MARK: write

    async def remember(self, task: str, ok: bool, route: str = "", tool: str = "", args: dict | None = None,
                       summary: str = "", denied: bool = False) -> None:
        """One finished task: its outcome; a reflection when it failed on its own; a shortcut after
        PROMOTE identical successes. A step you said no to isn't the agent's failure: no reflection."""
        if not task.strip():
            return
        async with self._lock:
            await self._reembed()
            vec = await self._vector(task)
            n = norm(task)
            same = self.db.execute("select id, count from episodes where kind='outcome' and norm=? and route=? "
                                   "and tool=? and ok=?", (n, route, tool, int(ok))).fetchone()
            if same:
                self.db.execute("update episodes set count=count+1, used=?, summary=? where id=?",
                                (time.time(), guard.redact(summary)[:300], same[0]))
                count = same[1] + 1
            else:
                self._add("outcome", task, vec, route=route, tool=tool, args=args, ok=ok, summary=summary)
                count = 1
            if ok:
                # it worked: earlier reflections about this exact tool for this task no longer apply
                self.db.execute("delete from episodes where kind='reflection' and norm=? and tool=? and tool!=''",
                                (n, tool))
                if count >= PROMOTE and route and not self.db.execute(
                        "select 1 from episodes where kind='shortcut' and norm=?", (n,)).fetchone():
                    self._add("shortcut", task, vec, route=route, tool=tool, args=args, ok=True,
                              summary=f"worked {count} times via {tool or route}")
                    log.info("memory: %r is now a shortcut to %s", task, tool or route)
            elif not denied:
                fix = f"don't use {tool}; try another way" if tool else f"don't route it to {route}; try another way"
                self._add("reflection", task, vec, route=route, tool=tool, ok=False, cause=summary or "it failed",
                          fix=fix)
                log.info("memory: reflection for %r: %s", task, fix)
            self.db.commit()
            self._prune()

    def _prune(self) -> None:
        now = time.time()
        rows = [self._row(r) for r in self.db.execute("select * from episodes").fetchall()]
        drop = [e.id for e in rows if e.weight(now) < FLOOR]
        if len(rows) - len(drop) > MAX_ROWS:
            by_task: dict[str, list[Episode]] = {}
            for e in rows:
                if e.kind == "outcome" and not e.ok and e.id not in drop:
                    by_task.setdefault(norm(e.task), []).append(e)
            for n, eps in by_task.items():
                old = sorted(eps, key=lambda e: e.used)[:-KEEP_PER_TASK]
                if not old:
                    continue
                total = sum(e.count for e in old)
                causes = "; ".join(sorted({e.summary for e in old if e.summary}))[:280]
                vec = self.db.execute("select embedding from vectors where rowid=?", (old[-1].id,)).fetchone()
                if vec:
                    self._add("summary", old[-1].task, vec[0], route=old[-1].route, tool=old[-1].tool, ok=False,
                              summary=f"failed {total} times earlier: {causes}", count=1)
                drop += [e.id for e in old]
        for i in drop:
            self.db.execute("delete from episodes where id=?", (i,))
            self.db.execute("delete from vectors where rowid=?", (i,))
        if drop:
            log.info("memory: dropped %d faded or folded rows", len(drop))
        self.db.commit()

    # MARK: inspect / wipe (Settings › Memory)

    def items(self, limit: int = 50) -> list[Episode]:
        rows = self.db.execute("select * from episodes order by used desc limit ?", (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def stats(self) -> dict[str, int]:
        return dict(self.db.execute("select kind, count(*) from episodes group by kind").fetchall())

    def forget(self, episode_id: int) -> None:
        self.db.execute("delete from episodes where id=?", (episode_id,))
        self.db.execute("delete from vectors where rowid=?", (episode_id,))
        self.db.commit()

    def wipe(self) -> None:
        self.db.execute("delete from episodes")
        self.db.execute("delete from vectors")
        self.db.commit()


def hashed_embed(dim: int = DIM) -> Embed:
    """A stand-in when the encoder isn't loaded (tests, first seconds after launch): hashed word and word-pair
    counts, normalised. Close wordings land close; it's no substitute for the encoder."""
    import hashlib

    import numpy as np

    async def embed(texts: list[str]):
        out = np.zeros((len(texts), dim), dtype=np.float32)
        for i, t in enumerate(texts):
            words = norm(t).split()
            for tok in words + [f"{a} {b}" for a, b in zip(words, words[1:])]:
                h = int(hashlib.md5(tok.encode()).hexdigest()[:8], 16)
                out[i, h % dim] += 1.0 if h & 1 else -1.0
            n = np.linalg.norm(out[i])
            if n:
                out[i] /= n
        return out
    return embed


def encoder_embed(decider: Any, wait_s: float = 20.0) -> Embed:
    """The sentence encoder's vectors (through the decider). One encoder for every row (mixing two kinds
    of vectors would make distances meaningless), so while the models are still loading this waits a
    little, then gives up: that task just isn't remembered."""
    async def embed(texts: list[str]):
        import numpy as np
        await asyncio.wait_for(decider.ready.wait(), wait_s)
        v = np.asarray(await decider.embed(texts), dtype=np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    return embed
