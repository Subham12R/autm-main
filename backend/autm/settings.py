"""Backend side of the Settings window: what Autm stores, and what you can do about it.

Swift sends `settings_action` (refresh, delete a skill, roll back training, forget everything
learned, clear the decision log, remove Gemma's download, turn the decision log on/off) and gets
back a `settings_info` snapshot. Preferences live in `<data>/settings.json`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from . import guard
from .actor.log import data_dir
from .agent import mcp_client
from .learn import jobs, store
from .learn.adapters import BASE, Adapters
from .learn.workflow import slug
from .models import gemma as gemma_mod
from .models import laya as laya_mod
from .protocol import MemoryItem, ModelInfo, SettingsAction, SettingsActionKind, SettingsInfo, SkillInfo

if TYPE_CHECKING:
    from .server import Backend

log = logging.getLogger("autm.settings")


# MARK: preferences

def _prefs_path() -> Path:
    return data_dir() / "settings.json"


def load_prefs() -> dict:
    try:
        return json.loads(_prefs_path().read_text())
    except (OSError, ValueError):
        return {}


def save_prefs(prefs: dict) -> None:
    guard.private_dir(_prefs_path().parent)
    _prefs_path().write_text(json.dumps(prefs, indent=2) + "\n")
    _prefs_path().chmod(0o600)


# MARK: snapshot

def _model_sizes(repos: list[str]) -> dict[str, int]:
    try:
        from huggingface_hub import scan_cache_dir
        cache = scan_cache_dir()
    except Exception:
        return {}
    return {r.repo_id: r.size_on_disk for r in cache.repos if r.repo_id in repos}


def _decision_count(path: Path) -> int:
    try:
        with path.open("rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


async def info(backend: Backend, message: str | None = None) -> SettingsInfo:
    adapters = Adapters()
    repos = [laya_mod.MODEL_ID, gemma_mod.MODEL_ID]
    sizes = await asyncio.to_thread(_model_sizes, repos)
    current = adapters.current
    return SettingsInfo(
        skills=[SkillInfo(name=wf.name, description=wf.description, triggers=list(wf.triggers))
                for wf in backend.skills.all()],
        training_version=None if current == BASE else current,
        training_versions=[v.name for v in adapters.versions()],
        models=[
            ModelInfo(name="Laya", repo=laya_mod.MODEL_ID, size_bytes=sizes.get(laya_mod.MODEL_ID, 0),
                      loaded=backend.laya.ready.is_set()),
            ModelInfo(name="Gemma", repo=gemma_mod.MODEL_ID, size_bytes=sizes.get(gemma_mod.MODEL_ID, 0),
                      loaded=backend.gemma.loaded),
        ],
        decision_log=backend.decisions.enabled,
        auto_practice=bool(load_prefs().get("auto_practice", False)),
        store=store.items(backend.skills),
        autopilot=bool(load_prefs().get("autopilot", True)),
        autopilot_driver=str(load_prefs().get("autopilot_driver", "autm")),
        browser_tool=bool(load_prefs().get("browser_tool", True)),
        memory_on=bool(load_prefs().get("memory", True)),
        live_answers=bool(load_prefs().get("live_answers", True)),
        memory=[MemoryItem(id=str(e.id), kind=e.kind, task=e.task, summary=(e.fix if e.kind == "reflection" else e.summary)
                           or None, ok=e.ok, count=e.count, tool=e.tool or None)
                for e in (backend.memory.items(60) if getattr(backend, "memory", None) is not None else [])],
        browser_cdp=bool(load_prefs().get("browser_cdp", False)),
        autopilot_mcp=await asyncio.to_thread(mcp_client.status),
        decision_count=await asyncio.to_thread(_decision_count, backend.decisions.path),
        data_dir=str(data_dir()),
        message=message,
    )


# MARK: actions

async def apply(backend: Backend, action: SettingsAction) -> str | None:
    """Do it; returns a short line for the Settings window (None for a plain refresh)."""
    match action.action:
        case SettingsActionKind.REFRESH:
            return None

        case SettingsActionKind.DELETE_SKILL:
            if not action.name:
                return "Which skill?"
            return "Deleted “%s”" % action.name if delete_skill(backend, action.name) else "That skill is already gone"

        case SettingsActionKind.ROLLBACK_TRAINING:
            name = await jobs.rollback(backend.laya)
            return "Back to the original Laya" if name == BASE else f"Back to {name}"

        case SettingsActionKind.FORGET_LEARNING:
            for wf in list(backend.skills.all()):
                delete_skill(backend, wf.name)
            folder = Adapters().folder
            if folder.is_dir():
                shutil.rmtree(folder)
            await backend.laya.use_adapter(None, BASE)
            return "Forgot every taught skill and all training"

        case SettingsActionKind.CLEAR_DECISIONS:
            for p in (backend.decisions.path, backend.decisions.path.with_suffix(".jsonl.1")):
                p.unlink(missing_ok=True)
            return "Cleared the decision log"

        case SettingsActionKind.REMOVE_GEMMA:
            if backend.gemma.loaded:
                await backend.gemma.unload()
            freed = await asyncio.to_thread(_delete_download, gemma_mod.MODEL_ID)
            return f"Removed Gemma ({freed / 1e9:.1f} GB). It downloads again when needed" if freed else \
                "Gemma isn't downloaded"

        case SettingsActionKind.SET_AUTO_PRACTICE:
            on = bool(action.value)
            save_prefs(load_prefs() | {"auto_practice": on})
            return "Practices right after you teach" if on else "Practices only when you ask"

        case SettingsActionKind.PRACTICE:
            backend.tasks.submit("practice", "text")        # the same as saying "practice"
            return "Practicing in the background. Autm stays usable"

        case SettingsActionKind.INSTALL_SKILL:
            if not action.name:
                return "Which one?"
            return store.install(backend.skills, action.name)

        case SettingsActionKind.SET_AUTOPILOT:
            on = bool(action.value)
            save_prefs(load_prefs() | {"autopilot": on})
            return "Autopilot takes multi-step tasks" if on else "Autopilot off: multi-step tasks use Laya's plans only"

        case SettingsActionKind.SET_AUTOPILOT_DRIVER:
            driver = "mcp" if action.name == "mcp" else "autm"
            save_prefs(load_prefs() | {"autopilot_driver": driver})
            if driver == "autm":
                await mcp_client.shutdown()
                return "Autopilot clicks through Autm (every action passes Autm's safety gate)"
            return "Autopilot drives through computer-use-mcp" + ("" if mcp_client.find_npx() else ". It needs Node.js first")

        case SettingsActionKind.SET_BROWSER_TOOL:
            on = bool(action.value)
            save_prefs(load_prefs() | {"browser_tool": on})
            return ("Web tasks run in Autm's own browser window" if on
                    else "Web tasks use Autopilot on the screen")

        case SettingsActionKind.SET_LIVE_ANSWERS:
            on = bool(action.value)
            save_prefs(load_prefs() | {"live_answers": on})
            return ("Questions about right now (rates, prices, news) are looked up online" if on
                    else "Questions are answered on this Mac only; nothing is looked up online")

        case SettingsActionKind.SET_BROWSER_CDP:
            on = bool(action.value)
            save_prefs(load_prefs() | {"browser_cdp": on})
            return ("Autm will use your Chrome (start it with --remote-debugging-port=9222)" if on
                    else "Autm uses its own browser profile, separate from yours")

        case SettingsActionKind.WIPE_MEMORY:
            if getattr(backend, "memory", None) is not None:
                backend.memory.wipe()
            return "Autm's memory is empty"

        case SettingsActionKind.FORGET_MEMORY:
            if getattr(backend, "memory", None) is not None and action.name and action.name.isdigit():
                backend.memory.forget(int(action.name))
            return "Forgotten"

        case SettingsActionKind.SET_MEMORY:
            on = bool(action.value)
            save_prefs(load_prefs() | {"memory": on})
            if on and getattr(backend, "memory", None) is None:
                from .memory import Memory, laya_embed
                backend.memory = Memory(embed=laya_embed(backend.laya))
            elif not on:
                backend.memory = None
            return "Autm remembers what worked and what didn't" if on else "Autm won't remember new tasks"

        case SettingsActionKind.SET_DECISION_LOG:
            on = bool(action.value)
            backend.decisions.enabled = on
            save_prefs(load_prefs() | {"decision_log": on})
            return "Decision log on" if on else "Decision log off (nothing new is recorded)"

    return None


def delete_skill(backend: Backend, name: str) -> bool:
    folder = backend.skills.folder
    gone = False
    for p in (folder / f"{slug(name)}.yaml", folder / f"{slug(name)}.examples.jsonl"):
        if p.exists():
            p.unlink()
            gone = True
    backend.skills.invalidate()
    return gone


def _delete_download(repo: str) -> int:
    from huggingface_hub import scan_cache_dir
    cache = scan_cache_dir()
    revisions = [rev.commit_hash for r in cache.repos if r.repo_id == repo for rev in r.revisions]
    if not revisions:
        return 0
    strategy = cache.delete_revisions(*revisions)
    freed = strategy.expected_freed_size
    strategy.execute()
    log.info("removed %s (%d bytes)", repo, freed)
    return freed
