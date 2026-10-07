"""Settings window actions: what's listed, what gets deleted, what's remembered."""

import asyncio

import pytest

from autm import settings
from autm.actor.log import DecisionLog
from autm.actor.matcher import Element
from autm.learn.adapters import Adapters
from autm.learn.workflow import Library, Workflow
from autm.protocol import SettingsAction, SettingsActionKind as K


class Laya:
    def __init__(self):
        self.ready = asyncio.Event()
        self.ready.set()
        self.adapter = "v1"

    async def use_adapter(self, path, name="base"):
        self.adapter = name


class Gemma:
    loaded = True

    async def unload(self):
        self.loaded = False


class Backend:
    def __init__(self, folder):
        self.laya, self.gemma = Laya(), Gemma()
        self.skills = Library(folder / "skills")
        self.decisions = DecisionLog(folder / "decisions.jsonl")


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTM_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "_model_sizes", lambda repos: {repos[0]: 900_000_000})
    b = Backend(tmp_path)
    b.skills.save(Workflow(name="Send weekly report", description="Mail the report", triggers=["send the report"],
                           steps=[]))
    (tmp_path / "skills" / "send-weekly-report.examples.jsonl").write_text("{}\n")
    return b


def act(kind, **kw):
    return SettingsAction(action=kind, **kw)


async def test_snapshot_lists_skills_models_and_storage(backend, tmp_path):
    info = await settings.info(backend)
    assert [s.name for s in info.skills] == ["Send weekly report"]
    assert info.skills[0].triggers == ["send the report"]
    assert [(m.name, m.size_bytes > 0, m.loaded) for m in info.models] == [("Laya", True, True), ("Gemma", False, True)]
    assert info.data_dir == str(tmp_path) and info.decision_log and info.training_version is None


async def test_delete_skill_removes_workflow_and_its_training_data(backend, tmp_path):
    msg = await settings.apply(backend, act(K.DELETE_SKILL, name="Send weekly report"))
    assert msg.startswith("Deleted")
    assert not list((tmp_path / "skills").iterdir())
    assert (await settings.info(backend)).skills == []


async def test_turning_the_decision_log_off_stops_writes_and_is_remembered(backend, tmp_path):
    await settings.apply(backend, act(K.SET_DECISION_LOG, value=False))
    backend.decisions.decision(task="t", step="s", app=None, options=[], choice=Element(id="", kind="button", label="OK"),
                               how="direct", confidence=1.0)
    assert not (tmp_path / "decisions.jsonl").exists()
    assert settings.load_prefs() == {"decision_log": False}
    assert (tmp_path / "settings.json").stat().st_mode & 0o077 == 0


async def test_forget_learning_drops_skills_and_training_and_resets_laya(backend, tmp_path):
    adapters = Adapters()
    adapters.folder.mkdir(parents=True)
    adapters.path("v1").write_bytes(b"x")
    adapters.set_current("v1")
    msg = await settings.apply(backend, act(K.FORGET_LEARNING))
    assert "Forgot" in msg and backend.laya.adapter == "base"
    assert not adapters.folder.exists() and not list((tmp_path / "skills").glob("*.yaml"))


async def test_clear_decisions(backend, tmp_path):
    (tmp_path / "decisions.jsonl").write_text("{}\n{}\n")
    assert (await settings.info(backend)).decision_count == 2
    await settings.apply(backend, act(K.CLEAR_DECISIONS))
    assert (await settings.info(backend)).decision_count == 0


async def test_remove_gemma_unloads_it_first(backend, monkeypatch):
    monkeypatch.setattr(settings, "_delete_download", lambda repo: 2_600_000_000)
    msg = await settings.apply(backend, act(K.REMOVE_GEMMA))
    assert not backend.gemma.loaded and "2.6 GB" in msg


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
