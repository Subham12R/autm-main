"""Training and eval data for Needle, made from the Laya recipe's own sources.

Needle answers "which tool, with which arguments" for a text prompt and a list of JSON-schema tools, so
each Laya question becomes a tool call (see docs/NEEDLE.md for the mapping and what had to change):

  element choice   synth element questions (synth.py)      -> click / toggle / type_into over an enum of
                                                               the same candidate labels, in the same order;
                                                               the target removed -> [] (the stall signal)
  routing          route:* yes/no groups (synth.py)         -> one no-argument tool per skill
  tool pick        tool phrasings (tool_data.phrasings)     -> the tool's real declaration; only tools with
                                                               no arguments (the phrasings carry none)
  tool + args      flows (flows.FLOWS)                      -> every step, in order, with its arguments
  negatives        tool_data.AUTOPILOT_GOALS                 -> [] against a few tools

Splits are the Laya ones: synth-heldout apps stay held out, and inside synth-train the trainer's
`split()` (by group, so paraphrases never straddle) picks the held-out groups. Flows use their own
train / held-out phrasings, tools their (train, held-out) examples.

`python -m autm.learn.needle_data [--out DIR]` writes needle-train.jsonl and needle-heldout.jsonl, one
`{"query", "tools", "answers", "kind", "app", "group"}` per line (`needle finetune` reads the first three).
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Any, Iterable

from .. import prompts
from .data import Example, load, split

UI_TOOLS = ("click", "toggle", "type_into")
TOGGLE_KINDS = ("checkbox", "radio", "switch")
FIELD_KINDS = ("field", "search")
MAX_SCREEN = 12                       # Laya's MAX_OPTIONS: the matcher's shortlist, best first
STALL_SHARE = 0.15                    # element examples asked again without the right element -> []


# MARK: element steps (the actor's per-step decision)

def ascii_label(label: str) -> str:
    """Laya's “curly” quotes as plain ones: fewer bytes per label, and the engine's output buffer
    can't end inside a multi-byte character."""
    return label.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'").replace("›", ">")


def kind_of_label(label: str) -> str:
    return label.split(" ", 1)[0]


def ui_tools(labels: list[str]) -> list[dict]:
    """The per-step toolset: the on-screen candidates as enums, so every call names a real element."""
    toggles = [s for s in labels if kind_of_label(s) in TOGGLE_KINDS] or labels
    fields = [s for s in labels if kind_of_label(s) in FIELD_KINDS] or labels
    return [
        {"name": "click", "description": "Click, press, open or select an element on screen.",
         "parameters": {"type": "object", "properties": {
             "element": {"type": "string", "enum": labels, "description": "the element, as listed on screen"}},
             "required": ["element"]}},
        {"name": "toggle", "description": "Turn a checkbox, switch or radio option on or off.",
         "parameters": {"type": "object", "properties": {
             "element": {"type": "string", "enum": toggles},
             "on": {"type": "boolean", "description": "true to turn it on"}},
             "required": ["element", "on"]}},
        {"name": "type_into", "description": "Type text into a text field or search box on screen.",
         "parameters": {"type": "object", "properties": {
             "element": {"type": "string", "enum": fields},
             "text": {"type": "string", "description": "the words to type, verbatim"}},
             "required": ["element", "text"]}},
    ]


def observation(app: str, task: str, step: str, labels: list[str], done: str = "nothing yet") -> str:
    """The accessibility tree as text: what Needle reads. Same keys, same order as Laya's state."""
    screen = "\n".join(f"- {s}" for s in labels)
    return f"App: {app}\nTask: {task}\nStep: {step}\nDone so far: {done}\nScreen:\n{screen}"


def ui_call(step: str, label: str) -> dict:
    verb = step.split(" ", 1)[0]
    if verb in ("check", "uncheck") or (verb == "toggle" and kind_of_label(label) in TOGGLE_KINDS):
        return {"name": "toggle", "arguments": {"element": label, "on": verb != "uncheck"}}
    return {"name": "click", "arguments": {"element": label}}


def element_rows(examples: Iterable[Example], rng: random.Random) -> list[dict]:
    out = []
    for e in examples:
        if e.question.get("type") != "choice" or not e.group.startswith("synth:") or e.target < 0:
            continue
        labels = [ascii_label(x) for x in e.question["criteria"][:MAX_SCREEN]]
        if e.target >= len(labels):
            continue
        s = e.state
        app = s.get("app", "unknown")
        row = {"query": observation(app, s.get("task", ""), s.get("step", ""), labels),
               "tools": ui_tools(labels), "answers": [ui_call(s.get("step", ""), labels[e.target])],
               "kind": "element", "app": app, "group": e.group}
        out.append(row)
        if len(labels) > 2 and rng.random() < STALL_SHARE:
            rest = [x for i, x in enumerate(labels) if i != e.target]
            out.append({"query": observation(app, s.get("task", ""), s.get("step", ""), rest),
                        "tools": ui_tools(rest), "answers": [], "kind": "element stall", "app": app,
                        "group": e.group})
    return out


# MARK: routing

ROUTE_TOOLS = [{"name": k, "description": q.removeprefix("This request ").rstrip(".").replace("is to", "to", 1)
                .replace("is a question", "answer a question", 1).capitalize(),
                "parameters": {"type": "object", "properties": {}, "required": []}}
               for k, q in prompts.LAYA_ROUTE.items()]


def route_rows(examples: Iterable[Example]) -> list[dict]:
    """route:<skill>:n groups: one yes per request (the skill), the rest no. -> one call."""
    by_req: dict[str, dict] = {}
    inv = {q: k for k, q in prompts.LAYA_ROUTE.items()}
    for e in examples:
        if not e.group.startswith("route:") or e.question.get("type") != "noul":
            continue
        req = e.state.get("request", "") if isinstance(e.state, dict) else str(e.state)
        r = by_req.setdefault(req, {"group": e.group, "yes": None})
        if e.target == 1 and e.question["instructions"] in inv:
            r["yes"] = inv[e.question["instructions"]]
    return [{"query": req, "tools": ROUTE_TOOLS,
             "answers": [{"name": r["yes"], "arguments": {}}] if r["yes"] else [],
             "kind": "routing", "app": "", "group": r["group"]} for req, r in by_req.items()]


# MARK: tools (the registry's declarations)

def declaration(t) -> dict:
    d = t.declaration()["function"]
    return {"name": d["name"], "description": d["description"], "parameters": d["parameters"]}


def tool_rows(rng: random.Random) -> tuple[list[dict], list[dict]]:
    """Tool picks from each tool's own phrasings: the tool against the ones it's confused with."""
    from .tool_data import AUTOPILOT_GOALS, confusable, laya_tools, phrasings

    tools = laya_tools()
    by_name = {t.name: t for t in tools}
    train, held = [], []

    def offered(t) -> list[dict]:
        near = [by_name[n] for n in sorted(confusable(t, tools)) if n in by_name]
        rng.shuffle(near)
        pick = [t] + near[:3]
        rng.shuffle(pick)
        return [declaration(x) for x in pick]

    for t in tools:
        if t.params:
            continue                      # the phrasings carry no arguments (training {} would teach
                                          # Needle to drop "off" or "focus"); flows and ARGS cover these
        tr, ho = phrasings(t)
        for text, out in [(x, train) for x in tr] + [(x, held) for x in ho]:
            out.append({"query": text, "tools": offered(t), "answers": [{"name": t.fn, "arguments": {}}],
                        "kind": "tool pick", "app": "", "group": f"tool:{t.name}"})
    # long goals on a site or in an app are Autopilot's, never a tool's (notch_data.NEGATIVES aren't
    # usable here: "turn the volume up" is a no for the widgets but a yes for mac.volume)
    goals_tr, goals_ho = AUTOPILOT_GOALS
    for texts, out in ((goals_tr, train), (goals_ho, held)):
        for text in texts:
            pool = rng.sample(tools, 4)
            out.append({"query": text, "tools": [declaration(x) for x in pool], "answers": [],
                        "kind": "tool refusal", "app": "", "group": f"neg:{text}"})
    return train, held


def _args(want: dict) -> dict:
    return {k: v for k, v in want.items() if v not in (None, "")}


def flow_rows(rng: random.Random) -> tuple[list[dict], list[dict]]:
    """Whole requests -> every tool call in order, with the arguments that must come through."""
    from ..tools.registry import find
    from .flows import FLOWS

    from .tool_data import laya_tools
    others = laya_tools()
    train, held = [], []
    for f in FLOWS:
        tools = [find(n) for n, _ in f.steps]
        if any(t is None for t in tools):
            continue
        answers = [{"name": t.fn, "arguments": _args(a)} for t, (_, a) in zip(tools, f.steps)]
        decl = {t.name: declaration(t) for t in tools}
        for text, out in [(x, train) for x in f.train] + [(x, held) for x in f.heldout]:
            extra = [declaration(x) for x in rng.sample(others, 2) if x.name not in decl]
            ts = list(decl.values()) + extra
            rng.shuffle(ts)
            out.append({"query": text, "tools": ts, "answers": answers, "kind": "flow", "app": "",
                        "group": f"flow:{f.id}"})
    return train, held


def args_rows() -> list[dict]:
    """benchmark.ARGS as a held-out set (expected values are 'must contain', scored that way)."""
    from ..tools.registry import find
    from .benchmark import ARGS

    rows = []
    for req, name, want in ARGS:
        t = find(name)
        if t is None:
            continue
        rows.append({"query": req, "tools": [declaration(t)], "answers": [{"name": t.fn, "arguments": want}],
                     "kind": "tool args", "app": "", "group": f"args:{name}", "contains": True})
    return rows


# MARK: build

def build(train_file: Path, heldout_file: Path, seed: int = 0) -> tuple[list[dict], list[dict]]:
    rng = random.Random(seed)
    tr_ex, te_ex = split(load(train_file))
    held_apps = load(heldout_file)
    train = element_rows(tr_ex, rng) + route_rows(tr_ex)
    held = element_rows(te_ex, rng) + element_rows(held_apps, rng) + route_rows(te_ex) + route_rows(held_apps)
    for t, h in (tool_rows(rng), flow_rows(rng)):
        train += t
        held += h
    held += args_rows()
    rng.shuffle(train)
    return train, held


def write(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    from ..actor.log import data_dir

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    synth = data_dir() / "synth"
    ap.add_argument("--train", type=Path, default=synth / "synth-train.jsonl")
    ap.add_argument("--heldout", type=Path, default=synth / "synth-heldout.jsonl")
    ap.add_argument("--out", type=Path, default=data_dir() / "needle")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    train, held = build(a.train, a.heldout, a.seed)
    write(train, a.out / "needle-train.jsonl")
    write(held, a.out / "needle-heldout.jsonl")
    from collections import Counter
    print(json.dumps({"train": dict(Counter(r["kind"] for r in train)),
                      "heldout": dict(Counter(r["kind"] for r in held)), "out": str(a.out)}))


if __name__ == "__main__":
    main()


__all__: list[Any] = ["ui_tools", "observation", "ui_call", "ROUTE_TOOLS", "build", "declaration"]
