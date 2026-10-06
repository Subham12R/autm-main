"""The Skill Store: ready-made workflows (store/catalog.yaml) you can add instead of teaching your own.

Installing one saves it as a skill like any other (`skills/<name>.yaml`, origin "store:<id>"), so its
trigger phrases route at the top of the ladder and Settings › Skills lists it. Goals run with Autopilot,
routines as a chain of requests.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path

import yaml

from ..protocol import StoreItem
from .workflow import Library, WStep, Workflow, slug

log = logging.getLogger("autm.store")

CATALOG = Path(__file__).resolve().parent.parent / "store" / "catalog.yaml"


@lru_cache(maxsize=1)
def catalog() -> list[dict]:
    try:
        items = yaml.safe_load(CATALOG.read_text()) or []
    except (OSError, yaml.YAMLError) as e:
        log.warning("store catalog unreadable: %s", e)
        return []
    return [i for i in items if isinstance(i, dict) and i.get("id") and i.get("name")]


def _installed(library: Library) -> set[str]:
    return {wf.origin.removeprefix("store:") for wf in library.all() if wf.origin.startswith("store:")}


def items(library: Library) -> list[StoreItem]:
    have = _installed(library)
    return [StoreItem(id=i["id"], name=i["name"], description=i.get("description", ""), category=i.get("category", "Other"),
                      kind=i.get("kind", "goal"), triggers=list(i.get("triggers", [])), apps=list(i.get("apps", [])) or None,
                      symbol=i.get("symbol"), author=i.get("author", "Autm"), installed=i["id"] in have)
            for i in catalog()]


def workflow(item: dict) -> Workflow:
    if item.get("kind", "goal") == "routine":
        steps = [WStep(kind="request", app="", say=str(s)) for s in item.get("steps", [])]
    else:
        steps = [WStep(kind="goal", app="", say=str(item["goal"]))]
    return Workflow(name=item["name"], description=item.get("description", ""), triggers=list(item.get("triggers", [])),
                    steps=steps, params=dict(item.get("params") or {}), origin=f"store:{item['id']}")


def install(library: Library, item_id: str) -> str:
    item = next((i for i in catalog() if i["id"] == item_id), None)
    if item is None:
        return "That isn't in the store"
    if item_id in _installed(library):
        return f"“{item['name']}” is already added"
    taken = {slug(wf.name) for wf in library.all()}
    if slug(item["name"]) in taken:
        return f"You already have a skill called “{item['name']}”"
    library.save(workflow(item))
    first = re.sub(r"\{\w+\}", "…", (item.get("triggers") or [item["name"]])[0])
    return f"Added “{item['name']}”. Say “{first}”"
