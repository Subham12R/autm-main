"""Taught workflows: `<data>/skills/<name>.yaml`, written by author.py from a recording.

A workflow is trigger phrases plus steps. Each step names its element the way the semantic
snapshot does (kind, label, context, identifier), never by screen position, so it survives
layout changes. Each typed value says where it comes from:

    from: fixed   -> the text you typed while teaching
    from: param   -> a parameter of the request ("send the report to {person}")
    from: write   -> Gemma writes it at run time (the only Gemma call a workflow makes)

Running one goes through the Laya-first actor: the taught element is preferred when it's on
screen (same identifier, else same kind + label + context), otherwise the step is matched like
any other request.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .. import guard
from ..actor.actor import Actor, ActorFailure
from ..actor.intent import Step
from ..actor.log import data_dir
from ..actor.matcher import Element

log = logging.getLogger("autm.workflow")

_PARAM = re.compile(r"\{(\w+)\}")


@dataclass
class Value:
    source: str = "fixed"              # fixed | param | write
    text: str | None = None            # fixed text (also the example value for params)
    param: str | None = None
    prompt: str | None = None          # for "write": what to write, may use {params}


@dataclass
class WStep:
    kind: str                          # click | type | key | menu; request (a routine); goal (Autopilot)
    app: str                           # bundle id
    say: str = ""                      # the step in words ("click Archive in the toolbar")
    element: dict = field(default_factory=dict)    # {kind, label, context, identifier, role}
    value: Value | None = None         # type steps
    combo: str | None = None           # key steps
    path: str | None = None            # menu steps: "Format › Font › Bold"

    def target(self) -> Element:
        e = self.element
        return Element(id="", kind=e.get("kind", "button"), label=e.get("label") or "", context=e.get("context") or "",
                       role=e.get("role", ""), identifier=e.get("identifier"))


@dataclass
class Workflow:
    name: str
    description: str
    triggers: list[str]
    steps: list[WStep]
    params: dict[str, str] = field(default_factory=dict)       # name -> what it is
    created: float = field(default_factory=time.time)
    version: int = 1
    origin: str = ""                   # "store:<id>" for one installed from the Skill Store

    @property
    def app(self) -> str | None:
        return self.steps[0].app if self.steps else None

    def to_dict(self) -> dict:
        def clean(x: Any) -> Any:
            if isinstance(x, dict):
                return {k: clean(v) for k, v in x.items() if v not in (None, "", [], {})}
            if isinstance(x, list):
                return [clean(v) for v in x]
            return x
        return clean(asdict(self))

    @classmethod
    def from_dict(cls, d: dict) -> "Workflow":
        steps = []
        for s in d.get("steps", []):
            v = s.get("value")
            steps.append(WStep(kind=s["kind"], app=s.get("app", ""), say=s.get("say", ""),
                               element=dict(s.get("element") or {}), value=Value(**v) if v else None,
                               combo=s.get("combo"), path=s.get("path")))
        return cls(name=d["name"], description=d.get("description", ""), triggers=list(d.get("triggers", [])),
                   steps=steps, params=dict(d.get("params") or {}), created=d.get("created", time.time()),
                   version=d.get("version", 1), origin=d.get("origin", ""))

    def match(self, text: str) -> dict[str, str] | None:
        """Params if `text` is one of the trigger phrases (with {param} slots), else None."""
        t = _norm(text)
        for trig in self.triggers:
            pattern = "^" + _PARAM.sub(lambda m: f"(?P<{m.group(1)}>.+?)", re.escape(_norm(trig)).replace(r"\{", "{")
                                       .replace(r"\}", "}")) + "$"
            try:
                if m := re.match(pattern, t, re.I):
                    return {k: v.strip() for k, v in m.groupdict().items()}
            except re.error:
                continue
        return None


    def guess(self, text: str) -> dict[str, str]:
        """Params from a request that only means a trigger ("find me a cab to newtown" for "get me an ola to
        {place}"): a slot that ends a trigger takes what follows the same word in the request ("to …")."""
        out: dict[str, str] = {}
        t = _norm(text)
        for trig in self.triggers:
            m = re.search(r"(\w+)\s+\{(\w+)\}\s*$", trig)
            if not m or m.group(2) in out:
                continue
            if found := re.search(rf"\b{re.escape(m.group(1))}\s+(?:the\s+)?(.{{2,60}}?)\s*$", t, re.I):
                out[m.group(2)] = found.group(1).strip()
        return out


def _norm(s: str) -> str:
    s = re.sub(r"^(?:(?:hey|ok|okay)\s+\w+[,.]?\s+)?(?:please\s+|can you\s+|could you\s+)*", "", s.strip(), flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"[.!?]+$", "", s)).strip()       # case kept: params keep theirs


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "skill"


class Library:
    """Taught workflows on disk."""

    def __init__(self, folder: Path | None = None):
        self.folder = folder or data_dir() / "skills"
        self._cache: tuple[float, list[Workflow]] | None = None

    def all(self) -> list[Workflow]:
        stamp = max((p.stat().st_mtime for p in self.folder.glob("*.yaml")), default=0.0) if self.folder.is_dir() else 0.0
        if self._cache and self._cache[0] == stamp:
            return self._cache[1]
        out = []
        for p in sorted(self.folder.glob("*.yaml")) if self.folder.is_dir() else []:
            try:
                out.append(Workflow.from_dict(yaml.safe_load(p.read_text())))
            except Exception as e:                       # one bad file shouldn't hide the others
                log.warning("skipping %s: %s", p.name, e)
        self._cache = (stamp, out)
        return out

    def invalidate(self) -> None:
        self._cache = None

    def save(self, wf: Workflow) -> Path:
        guard.private_dir(self.folder)
        path = self.folder / f"{slug(wf.name)}.yaml"
        if path.exists():
            old = Workflow.from_dict(yaml.safe_load(path.read_text()))
            wf.version = old.version + 1
        path.write_text(yaml.safe_dump(wf.to_dict(), sort_keys=False, allow_unicode=True))
        self._cache = None
        return path

    def match(self, text: str) -> tuple[Workflow, dict[str, str]] | None:
        for wf in self.all():
            if (params := wf.match(text)) is not None:
                return wf, params
        return None


async def run(wf: Workflow, params: dict[str, str], actor: Actor, task: str, *, control: Any,
              ask: Any) -> str:
    """Replay a workflow through the actor. Gemma is only asked for `write` values (via TextNeed)."""
    if not wf.steps:
        raise ActorFailure("That skill has no steps")
    tree, els = await actor.observe(wf.app or "frontmost")
    if wf.app and tree.app != wf.app:
        await control.launch(wf.app)
        tree, els = await actor.observe(wf.app)
    for i, ws in enumerate(wf.steps):
        if ws.kind == "key":
            tree, els = await actor.step(task, Step("key", "", combo=ws.combo), tree, els, index=i)
            continue
        target = ws.target()
        if ws.kind == "menu":
            step = Step("press", target.label or (ws.path or "").split("›")[-1].strip(), kind="menuitem")
            try:
                tree, els = await actor.step(task, step, tree, els, index=i, prefer=target)
            except ActorFailure:
                if not ws.path:
                    raise
                await control.menu(ws.path, bundle_id=ws.app or None)      # by path, even if not listed
                tree, els = await actor.observe(tree.app)
            continue
        if ws.kind == "type":
            text = await _value(ws.value, params, wf, actor, task, ask)
            step = Step("type", target.label, text=text, kind=target.kind if target.kind in ("field", "search") else "field")
        else:
            step = Step("press" if target.kind not in ("row", "cell") else "select", target.label, kind=target.kind)
        tree, els = await actor.step(task, step, tree, els, index=i, prefer=target)
    return f"Ran “{wf.name}”"


async def _value(v: Value | None, params: dict[str, str], wf: Workflow, actor: Actor, task: str, ask: Any) -> str:
    if v is None or v.source == "fixed":
        return (v.text if v else None) or ""
    if v.source == "param" and v.param:
        if value := params.get(v.param):
            return value
        answer = await ask(f"What should I use for {wf.params.get(v.param, v.param)}?"[:80],
                           [v.text] if v.text else None)
        if not answer:
            raise ActorFailure(f"I need {v.param} to run “{wf.name}”")
        params[v.param] = answer
        return answer
    prompt = _PARAM.sub(lambda m: params.get(m.group(1), m.group(0)), v.prompt or task)
    return await actor.text.compose(f"{prompt}\n\n(Request: {task})")
