"""Backend side of the Settings window: what Autm stores, and what you can do about it.

Swift sends `settings_action` (refresh, clear the decision log, delete old model downloads, memory,
connectors, toggles) and gets back a `settings_info` snapshot. Preferences live in
`<data>/settings.json`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from . import guard
from .actor.log import data_dir
from .protocol import ConnectorInfo, MemoryItem, ModelInfo, SettingsAction, SettingsActionKind, SettingsInfo

if TYPE_CHECKING:
    from .server import Backend

log = logging.getLogger("autm.settings")

# Earlier versions downloaded these; nothing loads them any more, so Settings lists any still on disk
# and "Remove" frees the space.
OLD_MODELS = {"Clef": "mlx-community/clef-flash-4bit", "Encoder": "mlx-community/all-MiniLM-L6-v2-4bit",
              "Gemma": "mlx-community/gemma-4-e2b-it-4bit"}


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


def current_models(backend: Backend) -> list[tuple[str, str, bool]]:
    """(name, repo, loaded) for every model this Mac runs now."""
    from .models import kev
    out = []
    k = getattr(backend, "kev", None)
    if k is not None:
        name = k.model_name
        out.append((name.replace("kev-", "Kev ").replace("b", "B"), kev.MODELS.get(name, name), k.ready.is_set()))
    q = getattr(backend, "qwen", None)
    if q is not None:
        out.append(("Qwen3.5-4B", q.repo, q.loaded))
    return out


async def info(backend: Backend, message: str | None = None) -> SettingsInfo:
    now = current_models(backend)
    sizes = await asyncio.to_thread(_model_sizes, [repo for _, repo, _ in now] + list(OLD_MODELS.values()))
    return SettingsInfo(
        models=[ModelInfo(name=name, repo=repo, size_bytes=sizes.get(repo, 0), loaded=loaded) for name, repo, loaded in now]
               + [ModelInfo(name=f"{name} (old)", repo=repo, size_bytes=sizes[repo], loaded=False)
                  for name, repo in OLD_MODELS.items() if sizes.get(repo)],
        decision_log=backend.decisions.enabled,
        memory_on=bool(load_prefs().get("memory", True)),
        live_answers=bool(load_prefs().get("live_answers", True)),
        memory=[MemoryItem(id=str(e.id), kind=e.kind, task=e.task, summary=(e.fix if e.kind == "reflection" else e.summary)
                           or None, ok=e.ok, count=e.count, tool=e.tool or None)
                for e in (backend.memory.items(60) if getattr(backend, "memory", None) is not None else [])],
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
                             detail="Read and send with the accounts in Mail"))
    out.append(ConnectorInfo(slug="discord", name="Discord", status="on_screen",
                             detail="Works through the Discord app on screen"))
    return out


# MARK: actions

async def apply(backend: Backend, action: SettingsAction) -> str | None:
    """Do it; returns a short line for the Settings window (None for a plain refresh)."""
    match action.action:
        case SettingsActionKind.REFRESH:
            return None

        case SettingsActionKind.CLEAR_DECISIONS:
            for p in (backend.decisions.path, backend.decisions.path.with_suffix(".jsonl.1")):
                p.unlink(missing_ok=True)
            return "Cleared the decision log"

        case SettingsActionKind.REMOVE_OLD_MODELS:         # "Remove" on the old downloads (Kev and Qwen stay)
            freed = 0
            for repo in OLD_MODELS.values():
                freed += await asyncio.to_thread(_delete_download, repo)
            return f"Removed the old models ({freed / 1e9:.1f} GB freed)" if freed else \
                "No old models are downloaded"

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

        case SettingsActionKind.SET_LIVE_ANSWERS:
            on = bool(action.value)
            save_prefs(load_prefs() | {"live_answers": on})
            return ("Questions about right now (rates, prices, news) are looked up online" if on
                    else "Questions are answered on this Mac only; nothing is looked up online")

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


def _delete_download(repo: str) -> int:
    import shutil
    folder = _hf_folder(repo)
    freed = _folder_size(folder)
    if not folder.exists():
        return 0
    shutil.rmtree(folder, ignore_errors=True)
    log.info("removed %s (%d bytes)", repo, freed)
    return freed
