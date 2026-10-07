"""The "learn this" skill: you demonstrate, Autm writes it down and practices.

"Hey Autm, learn this" (or "watch me", "learn how to <name>") starts recording; the notch shows
a red "Learning…" state. "done" (or ⌥Esc) ends it. Then:
  1. Gemma writes the workflow (skills/<name>.yaml) from the recording,
  2. Gemma writes synthetic training data from the recorded snapshots,
  3. Laya trains on it (plus the decision log and a replay set) in the background, and the new
     weights are kept only if they score better.
Saying a trigger phrase later runs the workflow through the Laya-first actor.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..actor.log import data_dir
from ..protocol import ActResult, Recording, RecordStart, RecordStop
from . import author, jobs
from .data import save
from .workflow import Library, slug

log = logging.getLogger("autm.teach")

_TEACH = re.compile(
    r"^(?:(?:(?:turn on|enable|start|enter|begin|open|go into|switch to) )?(?:the )?(?:teach|teaching|learning|learn) mode"
    r"|learn (?:this|these(?: steps)?|the (?:following|next) steps|what i do|from me)(?: steps)?(?: (?:how|what) i do(?: it| this)?)?"
    r"|watch (?:me|this|how i do (?:it|this))(?: and learn)?|watch and learn|learn (?:how )?to (?P<a>.+?)"
    r"|remember (?:these steps|how i do (?:it|this)|what i do)|record (?:these steps|what i do)"
    r"|let me show you(?: how to (?P<b>.+?))?"
    r"|i'?ll show you(?: how to (?P<c>.+?))?|record (?:this|a (?:new )?skill)|learn (?:a )?new skill"
    r"|(?:i want to |let me |can i |i'?ll )?teach you(?: something| a (?:new )?skill| how to (?P<d>.+?))?"
    r"|(?:start )?(?:teaching|recording) (?:a )?(?:new )?skill)[.!?]?$", re.I)
_DONE = re.compile(r"^(?:(?:ok(?:ay)?|so|yeah|alright),? )?(?:done|i'?m done|it'?s done|it is done|we'?re done|all done|"
                   r"that'?s it|that'?s all|finished|i'?m finished|i'?ve finished|stop learning|done learning|stop recording|"
                   r"finish(?: recording| learning)?|end recording)[.!]?$", re.I)
_TRAIN = re.compile(r"^(?:practi[cs]e|train(?: yourself)?|learn from (?:my )?corrections|get better(?: at clicking)?|"
                    r"improve(?: yourself)?)[.!]?$", re.I)
_ROLLBACK = re.compile(r"^(?:undo (?:the )?(?:last )?(?:training|learning)|roll ?back(?: (?:the )?training)?|"
                       r"forget what you (?:just )?learned)[.!]?$", re.I)


# "create a workflow that when I say start dev, you open Cursor, my terminal and Spotify and play music"
_ROUTINE = re.compile(
    r"^(?:(?:create|make|set up|add|save|build)(?: me)? (?:a |an )?(?:new )?(?:workflow|routine|shortcut|macro|voice command|command)"
    r"(?: (?:called|named) [\"“]?(?P<name>[^,\"”]+?)[\"”]?)?,?(?: (?:that|which|so that|where|for))?,? )?"
    r"when(?:ever)? i say [\"“']?(?P<trigger>[^,\"”']+?)(?:[\"”']\s*,?|,|\s+(?=(?:you|autm|then|it)\b))\s*"
    r"(?:(?:uh+|um+|so|okay)[,.]?\s+)*"
    r"(?:(?:you|autm) (?:will|should|can|must|need to|have to) |(?:you )?(?:then |please |just )|(?:it|that) (?:should|will) )?"
    r"(?P<steps>.+)$", re.I)


def routine(text: str) -> tuple[str, str] | None:
    """(trigger phrase, the steps as said) for a spoken routine, else None."""
    m = _ROUTINE.match(text.strip())
    if not m:
        return None
    trigger = re.sub(r"\s+", " ", m["trigger"]).strip(" .,'\"").lower()
    if len(trigger.split()) > 6 or not trigger:
        return None
    return trigger, m["steps"].strip(" .")


_FILLER = re.compile(r"^(?:(?:ok(?:ay)?|so|hey|hi|yeah|alright|right|um+|uh+|(?:hey )?autm|please|can you|could you)[,.!]?\s+)+", re.I)


def is_teach(text: str) -> str | None:
    """'' for a plain "learn this", the skill's name for "learn how to X", None otherwise."""
    m = _TEACH.match(_FILLER.sub("", text.strip()))
    if not m:
        return None
    return (m["a"] or m["b"] or m["c"] or m["d"] or "").strip()


def is_done(text: str) -> bool:
    return bool(_DONE.match(text.strip()))


def is_train(text: str) -> bool:
    return bool(_TRAIN.match(text.strip()))


def is_rollback(text: str) -> bool:
    return bool(_ROLLBACK.match(text.strip()))


class Teacher:
    """One recording at a time; `finish()` is called by "done" or ⌥Esc from the server."""

    def __init__(self) -> None:
        self._done: asyncio.Event | None = None
        self.training: asyncio.Task | None = None

    @property
    def recording(self) -> bool:
        return self._done is not None

    def finish(self) -> bool:
        if self._done is None:
            return False
        self._done.set()
        return True

    async def run(self, session: Any, laya: Any, gemma: Any, hint: str,
                  progress: Callable[[str], Awaitable[None]], library: Library | None = None,
                  on_trained: Callable[[dict], Awaitable[None]] | None = None,
                  max_seconds: float = 600, ask: Callable[[str], Awaitable[str]] | None = None) -> str:
        library = library or Library()
        self._done = asyncio.Event()
        try:
            _, reply = await session.request("record_start", RecordStart(screenshots=True), timeout=6)
            if isinstance(reply, ActResult) and not reply.ok:
                raise RuntimeError(reply.error or "the recorder didn't start")
            await progress("Learning… say “done” when finished")
            try:
                await asyncio.wait_for(self._done.wait(), max_seconds)
            except TimeoutError:
                log.info("teach: stopped after %ds", max_seconds)
            _, reply = await session.request("record_stop", RecordStop(), timeout=12)
        except asyncio.CancelledError:
            try:
                await session.request("record_stop", RecordStop(discard=True), timeout=3)
            except Exception:
                pass
            raise
        finally:
            self._done = None
        if not isinstance(reply, Recording) or not reply.steps:
            return "I didn't see you do anything, so there's nothing to learn"
        log.info("teach: %d recorded events", len(reply.steps))
        raw = keep_recording(reply, library.folder)     # on disk before anything can fail
        log.info("teach: recording kept at %s", raw.name)

        await progress("Writing it down")
        if not gemma.loaded:
            gemma.prewarm()
        try:
            wf = await author.workflow(reply, gemma, hint or None)
        except ValueError as e:                         # nothing usable in it (only window events)
            return f"I couldn't learn from that: {e}"[:120]
        if getattr(wf, "unnamed", False) and ask is not None:
            named = (await ask("What should I call this skill?") or "").strip(" .!?\"'“”")
            if named:
                wf.name, wf.triggers = named[:60], [named[:60]] + [t for t in wf.triggers if t != wf.name][:7]
        path = library.save(wf)
        raw.rename(raw.with_name(f"{path.stem}.recording.json"))
        log.info("teach: saved %s (%d steps, triggers %s)", path.name, len(wf.steps), wf.triggers)

        await progress("Making practice examples")
        others = [o for o in library.all() if slug(o.name) != slug(wf.name)]
        ex = await author.examples(wf, reply, gemma, others)
        data_path = data_dir() / "skills" / f"{slug(wf.name)}.examples.jsonl"
        save(ex, data_path)
        _delete_screenshots(reply)

        trigger = wf.triggers[0]
        from ..settings import load_prefs
        if not load_prefs().get("auto_practice", False):       # Manual (default): no training until you ask
            return f"Learned “{wf.name}”. Say “{trigger}” to run it. Practice it from Settings › Skills"[:120]
        # Auto: practice in the background; Autm stays usable while Laya trains (minutes)
        all_data = sorted((data_dir() / "skills").glob("*.examples.jsonl"))
        self.training = asyncio.create_task(self._train(laya, all_data, on_trained))
        return f"Learned “{wf.name}”. Say “{trigger}” to run it"[:120]

    async def _train(self, laya: Any, data: list[Path], on_trained: Callable[[dict], Awaitable[None]] | None) -> None:
        try:
            result = await jobs.train_and_swap(laya, data, from_log=True)
        except Exception as e:
            log.exception("training failed")
            result = {"accepted": False, "reason": f"training failed: {e}"}
        log.info("teach: training result %s", {k: v for k, v in result.items() if k != "loss_history"})
        if on_trained is not None:
            await on_trained(result)


def keep_recording(rec: Recording, folder: Path | None = None) -> Path:
    """The raw demonstration, saved first: if writing the skill fails or Autm quits, it isn't lost
    (skills/<name>.recording.json once named; recordings/ until then). Screenshots aren't kept."""
    from .. import guard
    import json
    import time
    folder = folder or data_dir() / "skills"
    guard.private_dir(folder)
    data = rec.model_dump(mode="json", exclude_none=True)
    for s in data.get("steps", []):
        s.pop("screenshot", None)
    path = folder / f"unnamed-{time.strftime('%Y%m%d-%H%M%S')}.recording.json"
    path.write_text(json.dumps(data))
    path.chmod(0o600)
    return path


def _delete_screenshots(rec: Recording) -> None:
    folders = set()
    for s in rec.steps:
        if s.screenshot:
            p = Path(s.screenshot)
            folders.add(p.parent)
            p.unlink(missing_ok=True)
    for f in folders:
        if f.name == "autm-learn":
            shutil.rmtree(f, ignore_errors=True)
