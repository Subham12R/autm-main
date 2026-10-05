"""Deciding notch-widget requests: rule, then Laya, then policy.

1. Rule     anchored phrases in apps/notch.py ("set a timer for 5 minutes"). Certain; ~0 ms.
2. Gate     only requests with widget words ever reach Laya (timer, weather, calendar, battery...),
            so ordinary app work never pays for this step.
3. Laya     one batched call: "is this about the notch?" plus one yes/no per intent ("This request
            asks to add an event to my calendar."); the best must clear its floor and beat the
            runner-up. One yes/no per option measured better than a single many-way choice for
            routing, and held up the same way here.
4. Policy   the pick must fit the request (POLICY.needs: the verb that makes it a change), and the
            request must not ask for something the notch never does (send, delete, buy). Account
            writes (Calendar, Reminders) then ask before acting when anything was inferred.

Every pick is written to the decision log with how it was made; its outcome (ok / denied) is
appended when the task ends. `train --from-log` turns those into Laya examples, so the classifier
learns from use, and synthetic data (learn/notch_data.py) teaches it the paraphrases up front.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from .. import prompts
from .apps import notch
from .apps.base import Intent

log = logging.getLogger("autm.notch")

GATE = re.compile(
    r"\b(?:timers?|countdown|alarm|weather|forecast|rain(?:ing|y)?|snow|umbrella|hot|cold|chilly|temperature|"
    r"calendar|schedule|agenda|meetings?|events?|appointments?|remind(?:er|ers)?|to-?dos?|todo|tasks?|"
    r"battery|charge|cpu|memory|ram|disk|storage|space|playing|song|track|music|usage|tokens?|limits?|"
    r"claude|codex|copilot|credits?|minutes?|hours?|today|tomorrow|tonight|screen ?time|apps?|spent|mac|laptop|agents?|sessions?|airpods|headphones|mouse|keyboard|trackpad|earbuds|bluetooth)\b", re.I)
# a widget never does these; a request that says them is for something else
FORBIDDEN = re.compile(r"\b(?:send|email|e-mail|message|text|whatsapp|post|tweet|buy|pay|order|delete|remove|"
                       r"erase|uninstall|open the|launch|search|google|write|draft|reply)\b", re.I)
QUESTION = re.compile(r"^(?:what|when|where|which|who|how|do|does|did|am|is|are|any|can i)\b|\?$", re.I)
SHOW_ONLY = re.compile(r"\b(?:add|put|schedule|book|create|set|start|stop|cancel|remind|delete|remove)\b", re.I)

YES_FLOOR = 0.5            # the best intent must be more likely yes than no
MARGIN = 0.15              # and clearly ahead of the runner-up
GATE_FLOOR = 0.5           # and Laya must agree the request is about the notch at all


@dataclass
class Pick:
    intent: Intent
    match: re.Match | None
    how: str                # "rule" | "laya"
    confidence: float
    options: list[str]      # what Laya chose between (for the decision log)


def options() -> tuple[list[str], dict[str, Intent]]:
    """Laya's choices: every notch intent's description (the refusal included, so asking to
    delete lands there instead of on "add"), plus "something else"."""
    by_label = {i.description: i for i in notch.NOTCH.intents}
    return list(by_label) + [prompts.NOTCH_NONE], by_label


def by_rule(task: str) -> Pick | None:
    if found := notch.match(task):
        intent, m = found
        return Pick(intent, m, "rule", 1.0, options()[0])
    return None


def allowed(intent: Intent, task: str) -> str | None:
    """Why a Laya pick can't be acted on, or None if policy allows it."""
    policy = notch.POLICY[intent.key]
    if policy.risk == "never":
        return None                                     # the refusal intent explains itself
    if FORBIDDEN.search(task):
        return "the request asks for something a widget doesn't do"
    if policy.needs and not re.search(policy.needs, task, re.I):
        return f"“{intent.description}” needs the request to say so"
    if policy.risk == "read" and SHOW_ONLY.search(task):
        return "the request asks for a change, not a look"
    if policy.risk != "read" and QUESTION.search(task):
        return "a question only ever shows a widget, it never changes one"
    return None


async def by_laya(laya: Any, task: str) -> Pick | None:
    if not GATE.search(task) or not getattr(laya, "ready", None) or not laya.ready.is_set() \
            or not hasattr(laya, "predict"):
        return None
    labels, by_label = options()
    intents = [by_label[label] for label in labels if label in by_label]
    questions = {f"i{n}": {"type": "noul", "instructions": prompts.laya_notch_does(i.description)}
                 for n, i in enumerate(intents)}
    questions["notch"] = {"type": "noul", "instructions": prompts.LAYA_IS_NOTCH}
    r = await laya.predict({"request": task}, questions)
    gate = r["answers"]["notch"]["noul"]
    probs = [r["answers"][f"i{n}"]["noul"] for n in range(len(intents))]
    ranked = sorted(range(len(intents)), key=lambda n: probs[n], reverse=True)
    best, second = probs[ranked[0]], probs[ranked[1]] if len(ranked) > 1 else 0.0
    intent, conf = intents[ranked[0]], best
    log.info("notch laya: %s (%.2f, next %.2f), about the notch %.2f", intent.key, best, second, gate)
    if gate < GATE_FLOOR or best < YES_FLOOR or best - second < MARGIN:
        return None
    if why := allowed(intent, task):
        log.info("notch pick %s refused by policy: %s", intent.key, why)
        return None
    return Pick(intent, None, "laya", conf, labels)
