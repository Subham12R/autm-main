"""Gemma, the author: a recording becomes a workflow.

`workflow()`: Gemma names the skill and writes trigger phrases, a one-line description, the step
wording, and where each typed value comes from (fixed / param / write). Everything structural
(apps, elements, order) comes from the recording, not from Gemma, and if its JSON is unusable a
deterministic draft is used instead.

Gemma reads the recording as text (element, context, before/after changes). Screenshots are
captured by the recorder when Screen Recording is allowed but the text-only Gemma doesn't read
them yet; they're deleted when learning finishes.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from .. import guard, prompts
from ..perception import snapshot
from ..protocol import AXNode, RecordedStep, Recording
from .workflow import Value, Workflow, WStep

log = logging.getLogger("autm.author")

PARAM_LIKE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|^\+?\d[\d\s().-]{5,}$|^[A-Z][a-z]+(?: [A-Z][a-z]+)?$")


# MARK: recording -> draft steps

def _element(node: AXNode | None) -> dict:
    if node is None:
        return {}
    kind = snapshot.kind_of(node)
    return {k: v for k, v in {"kind": kind, "label": node.label or node.title or "", "context": node.context,
                              "identifier": node.identifier, "role": node.role}.items() if v}


def draft_steps(rec: Recording) -> list[tuple[WStep, RecordedStep]]:
    """Recorded events -> workflow steps (clicks into a field that's then typed into are folded in)."""
    out: list[tuple[WStep, RecordedStep]] = []
    for r in rec.steps:
        el = _element(r.element)
        if r.kind == "click":
            out.append((WStep("click", r.app, element=el), r))
        elif r.kind == "type":
            if out and out[-1][0].kind == "click" and out[-1][0].element.get("label") == el.get("label") \
                    and out[-1][0].element.get("kind") in ("field", "search"):
                out.pop()                       # the type step focuses the field itself
            if r.value is None or guard.looks_secret(r.value):
                value = Value("param", param="secret")        # passwords, tokens, codes: asked for at run time
            else:
                value = Value("fixed", text=r.value)
            out.append((WStep("type", r.app, element=el, value=value), r))
        elif r.kind == "key":
            out.append((WStep("key", r.app, combo=r.value), r))
        elif r.kind == "menu":
            out.append((WStep("menu", r.app, element=el, path=r.value), r))
        # focus / window events are observations, not steps
    for ws, _ in out:
        ws.say = default_say(ws)
    return out


def default_say(ws: WStep) -> str:
    e = ws.element
    label = e.get("label") or e.get("kind", "it")
    where = f" in {e['context']}" if e.get("context") else ""
    if ws.kind == "key":
        return f"press {ws.combo}"
    if ws.kind == "menu":
        return f"choose {ws.path or label}"
    if ws.kind == "type":
        what = f"“{ws.value.text}”" if ws.value and ws.value.text else "the text"
        return f"type {what} into {label}"
    return f"click {label}{where}"


def describe_recording(steps: list[tuple[WStep, RecordedStep]]) -> str:
    lines = []
    for i, (ws, r) in enumerate(steps, 1):
        change = ""
        if r.before is not None and r.after is not None:
            d = snapshot.diff(snapshot.elements(r.before), snapshot.elements(r.after))
            added = [e.label for e in d["added"] if e.label][:4]
            if added:
                change = f" (then appeared: {', '.join(added)})"
        lines.append(f"{i}. [{r.app}] {ws.say}{change}")
    return "\n".join(lines)


# MARK: Gemma: name, triggers, values

def author_budget(n_steps: int) -> int:
    """Tokens for the author's reply: one entry per step. A flat 500 cut a 37-step reply off mid-JSON
    (log 2026-10-07 05:38:48), the skill fell back to a draft named after its first click, and nobody
    could guess how to run it."""
    return min(3000, 260 + 60 * n_steps)


def _fallback(steps: list[tuple[WStep, RecordedStep]], hint: str | None) -> dict:
    labels = [ws.element.get("label") for ws, _ in steps if ws.element.get("label")]
    apps = [ws.app.rsplit(".", 1)[-1] for ws, _ in steps if ws.app and ws.app != "unknown"]
    app = max(set(apps), key=apps.count).capitalize() if apps else ""
    name = hint or (f"{app} skill" if app else "my skill")
    draft = " then ".join(labels[:2]) if labels else name
    return {"name": name, "description": f"{draft} ({len(steps)} steps)", "triggers": [name], "params": {},
            "steps": [], "fallback": True}


async def workflow(rec: Recording, gemma: Any, hint: str | None = None) -> Workflow:
    steps = draft_steps(rec)
    if not steps:
        raise ValueError("nothing to learn: no clicks, typing, keys or menu picks were recorded")
    listing = describe_recording(steps)
    typed = [(i, ws.value.text) for i, (ws, _) in enumerate(steps) if ws.kind == "type" and ws.value and ws.value.text]
    try:
        typed_lines = "\n".join(f"{i + 1}: {t}" for i, t in typed) or "none"
        d = await gemma.generate_json("author", (f"The user called it: {hint}\n\n" if hint else "") +
                                      prompts.recording(f"Recorded steps:\n{listing}\n\n"
                                                        f"Typed values (step: text):\n{typed_lines}"),
                                      max_tokens=author_budget(len(steps)))
    except Exception as e:                               # bad JSON twice, or Gemma unavailable
        log.warning("author fell back to a draft: %s", e)
        d = _fallback(steps, hint)

    # the name you gave wins over Gemma's ("learn how to email the weekly report")
    name = str(hint or d.get("name") or "my skill").strip()[:60]
    params = {str(k): str(v) for k, v in (d.get("params") or {}).items() if re.fullmatch(r"\w+", str(k))}
    triggers = [str(t).strip() for t in d.get("triggers") or [] if str(t).strip()][:8] or [name]
    triggers = [t for t in triggers if set(re.findall(r"\{(\w+)\}", t)) <= set(params)] or [name]
    if hint and hint.lower() not in (t.lower() for t in triggers):
        triggers = [hint] + triggers[:7]                    # saying its name runs it
    gsteps = d.get("steps") if isinstance(d.get("steps"), list) else []
    for i, (ws, _) in enumerate(steps):
        g = gsteps[i] if i < len(gsteps) and isinstance(gsteps[i], dict) else {}
        if g.get("say"):
            ws.say = str(g["say"])[:120]
        if ws.kind == "type" and ws.value is not None:
            src = g.get("value_from")
            if src == "param" and g.get("param") in params:
                ws.value = Value("param", text=ws.value.text, param=g["param"])
            elif src == "write":
                ws.value = Value("write", text=ws.value.text, prompt=str(g.get("prompt") or ws.say))
            elif ws.value.source == "fixed" and ws.value.text and PARAM_LIKE.search(ws.value.text) and not gsteps:
                # no guidance from Gemma: names, emails and phones are probably meant to vary
                p = f"value{i + 1}"
                params[p] = f"what to type into {ws.element.get('label', 'the field')}"
                ws.value = Value("param", text=ws.value.text, param=p)
    wf = Workflow(name=name, description=str(d.get("description") or name)[:200], triggers=triggers,
                  steps=[ws for ws, _ in steps], params=params)
    wf.unnamed = bool(d.get("fallback")) and not hint          # the teacher asks you what to call it
    return wf
