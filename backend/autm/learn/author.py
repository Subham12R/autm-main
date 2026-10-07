"""Gemma, the author: a recording becomes a workflow and synthetic training data for Laya.

1. `workflow()`: Gemma names the skill and writes trigger phrases, a one-line description, the
   step wording, and where each typed value comes from (fixed / param / write). Everything
   structural (apps, elements, order) comes from the recording, not from Gemma, and if its JSON
   is unusable a deterministic draft is used instead.
2. `examples()`: from the recorded snapshots, per step: paraphrased instructions paired with
   the real element against hard negatives (siblings and look-alike labels from the same
   snapshot), yes/no pairs ("using X does Y", "this step is done"), and trigger-phrase
   paraphrases for routing.

Gemma reads the recording as text (element, context, before/after changes). Screenshots are
captured by the recorder when Screen Recording is allowed but the text-only Gemma doesn't read
them yet; they're deleted when learning finishes.
"""

from __future__ import annotations

import logging
import random
import re
from typing import Any

from ..actor.actor import Actor, _kind_for
from ..actor.decide import statement
from ..actor.intent import parse
from .. import guard, prompts
from ..actor.matcher import Element, rank
from ..perception import snapshot
from ..protocol import AXNode, RecordedStep, Recording
from .data import ROUTING, Example, choice_question, noul
from .workflow import Value, Workflow, WStep, slug

log = logging.getLogger("autm.author")

PARAPHRASES = 8
NEGATIVES = 5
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


async def paraphrases(gemma: Any, text: str, n: int = PARAPHRASES) -> list[str]:
    out: list[str] = []
    try:
        raw = (await gemma.generate("paraphrase", f"Instruction: {text}\nHow many: {n}", max_tokens=700)).text
        try:
            from ..models.gemma import parse_json
            out = [str(p).strip() for p in parse_json(raw).get("phrases", []) if str(p).strip()]
        except ValueError:
            # cut off mid-list (or fenced): keep the complete quoted sentences
            out = [q.strip() for q in re.findall(r'"([^"\n]{4,240})"', raw) if q.strip().lower() != "phrases"]
            if not out:
                log.warning("paraphrase failed: %r", raw[:120])
    except Exception as e:
        log.warning("paraphrase failed: %s", e)
    seen, uniq = set(), []
    for p in [text] + out:
        if p.lower() not in seen:
            seen.add(p.lower())
            uniq.append(p)
    return uniq[: n + 1]


# MARK: synthetic training data

def _fill(trigger: str, wf: Workflow) -> str:
    examples = {ws.value.param: ws.value.text for ws in wf.steps if ws.value and ws.value.param and ws.value.text}
    return re.sub(r"\{(\w+)\}", lambda m: examples.get(m.group(1)) or m.group(1), trigger)


def _hard_negatives(real: Element, step_text: str, els: list[Element], k: int = NEGATIVES) -> list[Element]:
    others = [e for e in els if e != real and (e.label, e.context) != (real.label, real.context)]
    if not others:
        return []
    step = parse(step_text).steps[0] if parse(step_text).steps else None
    kind = (step.kind or _kind_for(step)) if step else None
    r = rank(step.target if step and step.target else step_text, others, kind=kind)
    picked = [others[i] for i in r.top(k)]
    # look-alikes: same kind and sharing a word with the real label
    words = set(re.findall(r"[a-z0-9]+", real.label.lower()))
    for e in others:
        if len(picked) >= k + 2:
            break
        if e not in picked and e.kind == real.kind and words & set(re.findall(r"[a-z0-9]+", e.label.lower())):
            picked.append(e)
    return picked


def step_examples(wf: Workflow, ws: WStep, rec: RecordedStep, phrases: list[str], rng: random.Random) -> list[Example]:
    if ws.kind == "key" or not ws.element:
        return []
    before = snapshot.elements(rec.before or [])
    real = Actor._find_preferred(ws.target(), before) or ws.target()
    if real not in before:
        before = before + [real]
    out: list[Example] = []
    for phrase in phrases:
        parsed = parse(phrase).steps
        step_text = parsed[0].describe() if parsed else phrase
        negs = _hard_negatives(real, phrase, before)
        if not negs:
            continue
        options = [real] + negs
        rng.shuffle(options)
        labels = []
        for o in options:                                  # Laya needs unique labels
            lab = o.describe()
            while lab in labels:
                lab += " "
            labels.append(lab)
        state = {"task": phrase, "step": step_text, "app": ws.app}
        group = f"wf:{slug(wf.name)}:{phrase.lower()}"
        out.append(Example(state, choice_question(labels), options.index(real), source="workflow", group=group, act=1))
        out.append(Example(state, noul(statement(step_text, real)), 1, source="workflow", group=group))
        for n in negs[:3]:
            out.append(Example(state, noul(statement(step_text, n)), 0, source="workflow", group=group))
    if rec.after is not None and phrases:
        after = ", ".join(e.label for e in snapshot.elements(rec.after)[:25] if e.label)
        prior = ", ".join(e.label for e in before[:25] if e.label)
        group = f"wf:{slug(wf.name)}:done:{ws.say.lower()}"
        q = noul(prompts.laya_step_done(ws.say))
        out.append(Example({"task": phrases[0], "screen now": after}, q, 1, source="workflow", group=group))
        out.append(Example({"task": phrases[0], "screen now": prior}, q, 0, source="workflow", group=group))
    return out


async def examples(wf: Workflow, rec: Recording, gemma: Any, others: list[Workflow] | None = None,
                   seed: int = 0) -> list[Example]:
    rng = random.Random(seed)
    steps = draft_steps(rec)
    out: list[Example] = []
    for ws, (_, r) in zip(wf.steps, steps):
        phrases = await paraphrases(gemma, ws.say)
        out += step_examples(wf, ws, r, phrases, rng)
    # routing: "is this request asking for this skill?"
    q = noul(prompts.laya_runs_skill(wf.name, wf.description))
    trig = []
    for t in wf.triggers[:3]:
        trig += await paraphrases(gemma, _fill(t, wf), n=4)
    for t in trig:
        out.append(Example({"request": t}, q, 1, source="workflow", group=f"wf:{slug(wf.name)}:trigger:{t.lower()}"))
    negatives = [text for text, _ in ROUTING] + [_fill(t, o) for o in others or [] for t in o.triggers[:2]]
    for t in negatives:
        out.append(Example({"request": t}, q, 0, source="workflow", group=f"wf:{slug(wf.name)}:not:{t.lower()}"))
    return out
