"""Settings window actions: what's listed, what gets deleted, what's remembered."""

import asyncio

import pytest

from autm import settings
from autm.actor.log import DecisionLog
from autm.actor.matcher import Element
from autm.protocol import SettingsAction, SettingsActionKind as K


class Kev:
    model_name = "kev-0.8b"

    def __init__(self):
        self.ready = asyncio.Event()
        self.ready.set()


class Qwen:
    repo, loaded = "mlx-community/Qwen3.5-4B-MLX-4bit", False


class Backend:
    def __init__(self, folder):
        self.decider = self.kev = Kev()
        self.qwen = Qwen()
        self.decisions = DecisionLog(folder / "decisions.jsonl")


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTM_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "_model_sizes", lambda repos: {repos[0]: 900_000_000})
    return Backend(tmp_path)


def act(kind, **kw):
    return SettingsAction(action=kind, **kw)


async def test_snapshot_lists_the_models_on_this_mac_and_storage(backend, tmp_path):
    info = await settings.info(backend)
    assert [(m.name, m.size_bytes > 0, m.loaded) for m in info.models] == \
        [("Kev 0.8B", True, True), ("Qwen3.5-4B", False, False)]     # old downloads only while still on disk
    assert info.data_dir == str(tmp_path) and info.decision_log


async def test_turning_the_decision_log_off_stops_writes_and_is_remembered(backend, tmp_path):
    await settings.apply(backend, act(K.SET_DECISION_LOG, value=False))
    backend.decisions.decision(task="t", step="s", app=None, options=[], choice=Element(id="", kind="button", label="OK"),
                               how="direct", confidence=1.0)
    assert not (tmp_path / "decisions.jsonl").exists()
    assert settings.load_prefs() == {"decision_log": False}
    assert (tmp_path / "settings.json").stat().st_mode & 0o077 == 0


async def test_clear_decisions(backend, tmp_path):
    (tmp_path / "decisions.jsonl").write_text("{}\n{}\n")
    assert (await settings.info(backend)).decision_count == 2
    await settings.apply(backend, act(K.CLEAR_DECISIONS))
    assert (await settings.info(backend)).decision_count == 0


async def test_remove_deletes_every_old_on_device_model(backend, monkeypatch):
    gone = []
    monkeypatch.setattr(settings, "_delete_download", lambda repo: gone.append(repo) or 1_300_000_000)
    msg = await settings.apply(backend, act(K.REMOVE_OLD_MODELS))
    assert sorted(gone) == sorted(settings.OLD_MODELS.values()) and "3.9 GB" in msg   # Kev and Qwen stay


async def test_memory_is_listed_forgotten_and_wiped_from_settings(backend, tmp_path):
    from autm.memory import Memory
    backend.memory = Memory(tmp_path / "memory.db", dim=256)
    await backend.memory.remember("show my calendar", True, route="tool", tool="notch.show_calendar")
    await backend.memory.remember("add manga to my cart", False, route="tool", tool="notch.add_todo", summary="wrong")
    info = await settings.info(backend)
    assert {m.kind for m in info.memory} == {"outcome", "reflection"} and info.memory_on
    one = next(m for m in info.memory if m.kind == "reflection")
    await settings.apply(backend, act(K.FORGET_MEMORY, name=one.id))
    assert "reflection" not in {m.kind for m in (await settings.info(backend)).memory}
    await settings.apply(backend, act(K.WIPE_MEMORY))
    assert (await settings.info(backend)).memory == []
