"""Autm's long-term memory: what it did, what worked, what failed and why. Local SQLite + sqlite-vec.

<data>/memory.db, embeddings from Laya's encoder (always loaded; 1024 numbers per task). Kinds:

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

log = logging.getLogger("autm.memory")

NEAR = 0.12                 # cosine distance for "the same kind of request" (Laya's encoder: a paraphrase
                            # ~0.06, the same job for another item ~0.08, a different job 0.2+)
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


# a tool that "ran" but said it didn't do the job is a failure, not a success to repeat
_FAILED = re.compile(r"\b(?:didn't|did not|couldn't|could not|can't|failed|no such file|not found|isn't there|"
                     r"I don't see|try double-clicking|try again|nothing happened)\b", re.I)
# not worth remembering at all: we didn't understand (often misheard speech) or you stopped it
_NOISE = re.compile(r"not sure what you mean|sounded like conversation|try saying|^stopped$|^okay, I (?:stopped|left)|"
                    r"inappropriate language", re.I)
_STOP = frozenset("""a an the to my me i you it this that these those here there of in on for with and or please can
could would will just now some it's is are be do get go""".split())


def _words(task: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z']+", task.lower()) if w not in _STOP}


def overlap(a: str, b: str) -> float:
    """Share of content words two requests have in common (Jaccard)."""
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


SAME_WORDS = 0.5            # recall also needs this much word overlap: Laya's vectors put 37% of unrelated
                            # requests within NEAR ("reply to this" ~ "hide all the windows" 0.05)


def norm(task: str) -> str:
    return re.sub(r"[^\w\s]", "", task.lower()).strip()


class Memory:
    def __init__(self, path: Path | None = None, embed: Embed | None = None, dim: int = 1024):
        if path is None:
            from .actor.log import data_dir
            path = data_dir() / "memory.db"
        self.path = path
        self.embed = embed or hashed_embed(dim)
        self.dim = dim
        self._db: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()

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

    async def _vector(self, text: str) -> bytes:
        import numpy as np
        import sqlite_vec
        v = await self.embed([text])
        v = np.asarray(v, dtype=np.float32).reshape(-1)[: self.dim]
        return sqlite_vec.serialize_float32(v.tolist())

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
            vec = await self._vector(task)
            rows = self.db.execute(
                "select e.*, v.distance from vectors v join episodes e on e.id = v.rowid "
                "where v.embedding match ? and k = ? order by v.distance", (vec, k)).fetchall()
        out = [e for e in (self._row(r[:-1], r[-1]) for r in rows if r[-1] <= near)
               if norm(e.task) == norm(task) or overlap(e.task, task) >= SAME_WORDS]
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
                # a failure steers only the same request: one "reply to this" failing mustn't ban compose for
                # "summarise my emails"; a similar request just gets the note
                if norm(e.task) != norm(task):
                    a.notes.append(f"Last time, for “{e.task[:40]}”: {e.cause}")
                    continue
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
        if _NOISE.search(summary or ""):
            log.info("memory: not kept (%s)", (summary or "")[:40])
            return
        if ok and _FAILED.search(summary or ""):
            ok = False                                      # "Found it, but Spotify didn't start it"
        async with self._lock:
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
            elif not denied and not self.db.execute(
                    "select 1 from episodes where kind='reflection' and norm=? and route=? and tool=?",
                    (n, route, tool)).fetchone():
                # says what actually went wrong; it only steers this same request (see `advice`)
                way = tool or route
                fix = f"{way} failed for this ({summary or 'no reason given'}); try a different way"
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


def hashed_embed(dim: int = 1024) -> Embed:
    """A stand-in when Laya isn't loaded (tests, first seconds after launch): hashed word and word-pair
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


def laya_embed(laya: Any, wait_s: float = 20.0) -> Embed:
    """Laya's encoder vectors. One encoder for every row (mixing two kinds of vectors would make
    distances meaningless), so while Laya is still loading this waits a little, then gives up: that
    task just isn't remembered."""
    async def embed(texts: list[str]):
        import numpy as np
        await asyncio.wait_for(laya.ready.wait(), wait_s)
        v = np.asarray(await laya.embed(texts), dtype=np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    return embed
