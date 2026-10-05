"""Training examples for Laya's decision head, in Laya's own question format.

Sources:
- the decision log: what the actor chose and how it turned out. "Which one?" answers and
  corrections are the strongest labels; denied or failed steps are negatives.
- taught workflows (author.py): paraphrased instructions paired with the real element, hard
  negatives from the same snapshot, yes/no pairs, trigger-phrase paraphrases.
- replay: general questions (routing, element choice on the built-in fixtures) whose targets
  are the *current* model's own answers, so learning a new skill doesn't erase old ones.

Questions use exactly the wording the actor asks at run time (decide.statement, the choice
instruction below), so training moves the answers the actor actually uses.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from .. import guard, prompts

CHOOSE = prompts.LAYA_CHOOSE_ELEMENT
MAX_OPTIONS = 12


@dataclass
class Example:
    state: dict | str
    question: dict                     # {"type": "choice"|"noul", "instructions": ..., "criteria": [...]}
    target: int                        # option index (noul: 1 = true, 0 = false); -1 for replay (soft target)
    weight: float = 1.0
    source: str = ""                   # log | workflow | replay
    group: str = ""                    # held-out split key: examples sharing it stay on one side
    act: int | None = None             # act head label: 1 = acting was right, 0 = it wasn't
    soft: list[float] | None = None    # replay: the base model's probabilities

    def to_json(self) -> str:
        return json.dumps({k: v for k, v in asdict(self).items() if v is not None}, ensure_ascii=False)

    @classmethod
    def from_json(cls, line: str) -> "Example":
        return cls(**json.loads(line))


def describe(opt: dict) -> str:
    """The same text as matcher.Element.describe(), from a logged option dict."""
    kind = {"menuitem": "menu item"}.get(opt.get("kind", ""), opt.get("kind", "element"))
    label = f"“{opt['label']}”" if opt.get("label") else "(no label)"
    ctx = opt.get("context")
    return f"{kind} {label}" + (f" in {ctx}" if ctx else "")


def statement(step: str, opt: dict) -> str:
    """Same wording as actor.decide.statement (both come from prompts.py)."""
    return prompts.laya_element_does(step, describe(opt))


def choice_question(options: list[str]) -> dict:
    return {"type": "choice", "instructions": CHOOSE, "criteria": options}


def noul(text: str) -> dict:
    return {"type": "noul", "instructions": text}


def _unique(labels: list[str]) -> list[str]:
    """Laya needs unique option labels; number repeats like the old loop did."""
    seen: dict[str, int] = {}
    out = []
    for s in labels:
        seen[s] = seen.get(s, 0) + 1
        out.append(s if seen[s] == 1 else f"{s} ({seen[s]})")
    return out


def from_notch_decision(d: dict) -> list[Example]:
    """A logged notch pick -> Laya examples. Done = the pick was right (a rule's pick is certain);
    you saying no to it means it was wrong. Failures (no such to-do, no access) say nothing about
    the classification, so they're skipped."""
    outcome, options, choice = d.get("outcome"), list(d.get("options") or []), d.get("choice")
    if outcome not in ("ok", "denied") or not isinstance(choice, int) or not 0 <= choice < len(options):
        return []
    state, group = {"request": d.get("task", "")}, f"notch-log:{d.get('task', '')}"
    w = 1.0 if d.get("how") == "rule" else 1.5
    does = lambda i: noul(prompts.laya_notch_does(options[i]))
    if outcome == "ok":
        out = [Example(state, does(choice), 1, weight=w, source="log", group=group)]
        if d.get("kind") == "notch" or d.get("domain") == "notch":       # the widget gate only for widget tools
            out.insert(0, Example(state, noul(prompts.LAYA_IS_NOTCH), 1, weight=w, source="log", group=group))
        # it was this one, so it wasn't the others (lighter: one right answer, many wrong ones)
        out += [Example(state, does(i), 0, weight=0.3, source="log", group=group)
                for i, label in enumerate(options) if i != choice and label != prompts.NOTCH_NONE]
        return out
    # denied: whatever it was, it wasn't this
    return [Example(state, does(choice), 0, weight=w, source="log", group=group)]


def from_decision(d: dict) -> list[Example]:
    """One logged decision -> choice + yes/no examples, if its outcome tells us the answer."""
    if d.get("kind") in ("notch", "tool"):
        return from_notch_decision(d)
    outcome = d.get("outcome")
    options: list[dict] = list(d.get("options") or [])
    if not options or outcome not in ("ok", "corrected", "denied", "failed"):
        return []
    step, task = d.get("step", ""), d.get("task", "")
    state = {"task": task, "step": step, "app": d.get("app") or "unknown"}
    group = f"log:{task}"
    how = d.get("how")
    choice = d.get("choice")
    picked = d.get("picked")

    right: int | None = None
    if outcome == "corrected" and picked:
        right = next((i for i, o in enumerate(options) if describe(o) == describe(picked)), None)
        if right is None:
            options = options + [picked]
            right = len(options) - 1
    elif outcome == "ok" and isinstance(choice, int):
        right = choice
    wrong: set[int] = set()
    if outcome in ("denied", "failed") and isinstance(choice, int):
        wrong.add(choice)
    if outcome == "corrected" and isinstance(choice, int) and choice != right:
        wrong.add(choice)

    out: list[Example] = []
    options = options[:MAX_OPTIONS]
    labels = _unique([describe(o) for o in options])
    # user answers and corrections are certain; an "ok" on a direct pick is a weaker label
    w = 2.0 if how == "user" or outcome == "corrected" else 1.0
    if right is not None and right < len(options) and len(options) > 1:
        out.append(Example(state, choice_question(labels), right, weight=w, source="log", group=group, act=1))
    for i, o in enumerate(options):
        if i == right:
            out.append(Example(state, noul(statement(step, o)), 1, weight=w, source="log", group=group))
        elif i in wrong or (right is not None and how in ("user", "laya")):
            # the alternatives a person or Laya ruled out are real negatives; a direct pick's
            # runners-up only count once something else was confirmed right
            out.append(Example(state, noul(statement(step, o)), 0, weight=w if i in wrong else 0.5,
                               source="log", group=group, act=0 if i in wrong else None))
    return out


def from_log(decisions: Iterable[dict]) -> list[Example]:
    return [e for d in decisions for e in from_decision(d)]


# MARK: replay

ROUTING = [
    ("open Safari", "open_app"), ("launch Spotify", "open_app"), ("bring up Notes", "open_app"),
    ("archive this email", "ui_action"), ("click the blue button", "ui_action"), ("go back", "ui_action"),
    ("write a thank you note to Sam", "compose_text"), ("draft a reply saying I agree", "compose_text"),
    ("how big is my downloads folder", "terminal"), ("which process is using the most memory", "terminal"),
    ("fill in this form with my details", "form_fill"), ("sign me up with ada@example.com", "form_fill"),
]


def replay_questions() -> list[tuple[dict | str, dict, str]]:
    """(state, question, group) for general skills; targets come from the base model at train time."""
    from ..actor.actor import candidates_for, rank_step
    from ..actor.fixtures import builtin
    from ..actor.intent import parse
    from ..models.laya import SKILL_QUESTIONS
    from ..perception import snapshot

    out: list[tuple[dict | str, dict, str]] = []
    for text, _ in ROUTING:
        for key, q in SKILL_QUESTIONS.items():
            out.append(({"request": text}, noul(q), f"replay:route:{key}"))
    for fx in builtin():
        els = snapshot.elements(fx.tree)
        for case in fx.cases:
            for step in parse(case.request).steps[:1]:
                cands = candidates_for(step, els)
                r = rank_step(step, cands)
                opts = [cands[i] for i in r.top(6)]
                if len(opts) < 2:
                    continue
                state = {"task": case.request, "step": step.describe(), "app": fx.name}
                out.append((state, choice_question(_unique([o.describe() for o in opts])), f"replay:{fx.name}"))
                out.append((state, noul(f"Using the {opts[0].describe()} does: {step.describe()}"), f"replay:{fx.name}"))
    return out


# MARK: split / io

def split(examples: list[Example], heldout: float = 0.2, seed: str = "autm") -> tuple[list[Example], list[Example]]:
    """Deterministic split by group, so paraphrases of one task never straddle train and test.
    Replay examples are kept on both sides (they measure forgetting, not learning)."""
    train, test = [], []
    for e in examples:
        if e.source == "replay":
            train.append(e)
            test.append(e)
            continue
        h = int(hashlib.sha1(f"{seed}:{e.group}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        (test if h < heldout else train).append(e)
    if not any(e.source != "replay" for e in test) and train:
        # tiny data: hold out at least one group
        groups = sorted({e.group for e in train if e.source != "replay"})
        if len(groups) > 1:
            g = groups[-1]
            test += [e for e in train if e.group == g]
            train = [e for e in train if e.group != g]
    return train, test


def save(examples: list[Example], path: Path) -> None:
    guard.private_dir(path.parent)
    path.write_text("".join(e.to_json() + "\n" for e in examples), encoding="utf-8")


def load(path: Path) -> list[Example]:
    return [Example.from_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def shuffle(examples: list[Example], seed: int = 0) -> list[Example]:
    out = list(examples)
    random.Random(seed).shuffle(out)
    return out


__all__ = ["Example", "from_log", "from_decision", "replay_questions", "split", "save", "load", "statement",
           "describe", "choice_question", "noul"]
