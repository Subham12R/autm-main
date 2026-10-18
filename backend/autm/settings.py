"""Backend side of the Settings window: what Autm stores, and what you can do about it.

Swift sends `settings_action` (refresh, delete a skill, forget every taught skill, clear the
decision log, delete the old on-device model downloads, turn the decision log on/off) and gets
back a `settings_info` snapshot. Preferences live in `<data>/settings.json`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from . import guard
from .actor.log import data_dir
from .agent import mcp_client
from .learn import store
from .learn.workflow import slug
from .protocol import ConnectorInfo, MemoryItem, ModelInfo, SettingsAction, SettingsActionKind, SettingsInfo, SkillInfo

if TYPE_CHECKING:
    from .server import Backend

log = logging.getLogger("autm.settings")

# Clef is the one model on this Mac (it decides). Earlier versions also downloaded these two;
# nothing loads them any more, so Settings lists any still on disk and "Remove" frees the space.
CLEF = ("Clef", "mlx-community/clef-flash-4bit")
OLD_MODELS = {"Encoder": "mlx-community/all-MiniLM-L6-v2-4bit", "Gemma": "mlx-community/gemma-4-e2b-it-4bit"}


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

def _hf_folder(repo: str) -> Path:
    """Where the Hugging Face cache keeps a model (no huggingface_hub needed to find it)."""
    import os
    home = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache/huggingface") / "hub")
    return home / ("models--" + repo.replace("/", "--"))


def _folder_size(folder: Path) -> int:
    total = 0
    for f in folder.rglob("*"):
        try:
            if f.is_file() and not f.is_symlink():
                total += f.stat().st_size
        except OSError:
            continue
    return total


def _model_sizes(repos: list[str]) -> dict[str, int]:
    return {r: size for r in repos if (size := _folder_size(_hf_folder(r)))}


def _decision_count(path: Path) -> int:
    try:
        with path.open("rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


async def info(backend: Backend, message: str | None = None) -> SettingsInfo:
    sizes = await asyncio.to_thread(_model_sizes, [CLEF[1], *OLD_MODELS.values()])
    clef = getattr(backend, "clef", None)
    return SettingsInfo(
        skills=[SkillInfo(name=wf.name, description=wf.description, triggers=list(wf.triggers))
                for wf in backend.skills.all()],
        models=[ModelInfo(name=CLEF[0], repo=CLEF[1], size_bytes=sizes.get(CLEF[1], 0),
                          loaded=bool(clef is not None and clef.ready.is_set()))]
               + [ModelInfo(name=name, repo=repo, size_bytes=sizes[repo], loaded=False)
                  for name, repo in OLD_MODELS.items() if sizes.get(repo)],
        decision_log=backend.decisions.enabled,
        store=store.items(backend.skills),
        autopilot=bool(load_prefs().get("autopilot", True)),
        autopilot_driver=str(load_prefs().get("autopilot_driver", "autm")),
        browser_tool=bool(load_prefs().get("browser_tool", True)),
        memory_on=bool(load_prefs().get("memory", True)),
        live_answers=bool(load_prefs().get("live_answers", True)),
        clef_on=bool(load_prefs().get("clef", True)),
        memory=[MemoryItem(id=str(e.id), kind=e.kind, task=e.task, summary=(e.fix if e.kind == "reflection" else e.summary)
                           or None, ok=e.ok, count=e.count, tool=e.tool or None)
                for e in (backend.memory.items(60) if getattr(backend, "memory", None) is not None else [])],
        browser_cdp=bool(load_prefs().get("browser_cdp", False)),
        autopilot_mcp=await asyncio.to_thread(mcp_client.status),
        decision_count=await asyncio.to_thread(_decision_count, backend.decisions.path),
        data_dir=str(data_dir()),
        connectors=await connectors(),
        message=message,
    )


async def connectors() -> list[ConnectorInfo]:
    """Settings › Connectors: each app and whether Autm can reach it now."""
    from .connectors.composio import CLIENT, TOOLKITS
    try:
        accounts = await CLIENT.accounts(refresh=True) if CLIENT.ready else {}
        problem = None
    except Exception as e:
        accounts, problem = {}, str(e)[:100]
    out = []
    for slug, t in TOOLKITS.items():
        status = accounts.get(slug, "")
        state = ("needs_key" if not CLIENT.ready else "connected" if status == "ACTIVE" else
                 "connecting" if status in ("INITIATED", "INITIALIZING") or slug in CLIENT._pending and
                 not CLIENT._pending[slug].done() else "off")
        out.append(ConnectorInfo(slug=slug, name=t.name, status=state, detail=problem or t.blurb))
    out.append(ConnectorInfo(slug="apple_mail", name="Apple Mail", status="on_mac",
                             detail="Reads and sends with the accounts in Mail, on this Mac"))
    out.append(ConnectorInfo(slug="discord", name="Discord", status="on_screen",
                             detail="Messages go through the Discord app on screen (Discord has no API for your own DMs)"))
    return out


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

        case SettingsActionKind.FORGET_LEARNING:
            for wf in list(backend.skills.all()):
                delete_skill(backend, wf.name)
            return "Forgot every taught skill"

        case SettingsActionKind.CLEAR_DECISIONS:
            for p in (backend.decisions.path, backend.decisions.path.with_suffix(".jsonl.1")):
                p.unlink(missing_ok=True)
            return "Cleared the decision log"

        case SettingsActionKind.REMOVE_GEMMA:              # "Remove" on the old downloads (Clef stays)
            freed = 0
            for repo in OLD_MODELS.values():
                freed += await asyncio.to_thread(_delete_download, repo)
            return f"Removed the old models ({freed / 1e9:.1f} GB freed)" if freed else \
                "No old models are downloaded"

        case SettingsActionKind.INSTALL_SKILL:
            if not action.name:
                return "Which one?"
            return store.install(backend.skills, action.name)

        case SettingsActionKind.SET_CLEF:
            on = bool(action.value)
            save_prefs(load_prefs() | {"clef": on})
            if on and getattr(backend, "clef", None) is not None:
                asyncio.create_task(backend.clef.load())
            return ("Clef decides on this Mac" if on else
                    "Clef off after a restart: decisions use your cloud model (an API key in Models)")

        case SettingsActionKind.CONNECT_APP:
            from .agent import osa
            from .connectors.composio import CLIENT, TOOLKITS
            if action.name not in TOOLKITS:
                return "Which app?"
            await osa.open_url(await CLIENT.connect(action.name))
            return f"Sign in to {TOOLKITS[action.name].name} in your browser, then come back here"

        case SettingsActionKind.DISCONNECT_APP:
            from .connectors.composio import CLIENT, TOOLKITS
            if action.name not in TOOLKITS:
                return "Which app?"
            n = await CLIENT.disconnect(action.name)
            return f"Disconnected {TOOLKITS[action.name].name}" if n else f"{TOOLKITS[action.name].name} wasn't connected"

        case SettingsActionKind.SET_AUTOPILOT:
            on = bool(action.value)
            save_prefs(load_prefs() | {"autopilot": on})
            return "Autopilot takes multi-step tasks" if on else "Autopilot off: multi-step tasks use Autm's own plans only"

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
                from .memory import Memory
                backend.memory = Memory()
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
    for p in (folder / f"{slug(name)}.yaml", folder / f"{slug(name)}.examples.jsonl"):   # .examples: older versions
        if p.exists():
            p.unlink()
            gone = True
    backend.skills.invalidate()
    return gone


def _delete_download(repo: str) -> int:
    import shutil
    folder = _hf_folder(repo)
    freed = _folder_size(folder)
    if not folder.exists():
        return 0
    shutil.rmtree(folder, ignore_errors=True)
    log.info("removed %s (%d bytes)", repo, freed)
    return freed
