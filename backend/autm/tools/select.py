"""Which tool a request is for: exact phrase, else Kev over every tool, then policy.

1. Rule      anchored trigger phrases of the widget and new tools ("set a timer for 5 minutes").
             App tools (Spotify, WhatsApp...) keep the loop's app-aware matching (named app, the
             app in front, apps that claim the request) and are converted to tools there.
2. Kev       ONE choice over every tool plus "none", in one prefill (no shortlist: the hashed-word
             shortlist kept the right tool for only 45% of held-out phrasings, 69% at best widened):
             the pick must clear YES_FLOOR and lead the runner-up by MARGIN; "none" leaves it alone.
             Unsure but close: the writer chooses among Kev's top few with a checked tool call.
3. Policy    the pick has to fit the request: the verb a change needs, no change from a question,
             nothing a tool never does (send, buy, delete) for the quiet tools.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from .. import prompts
from . import registry
from .spec import Tool

log = logging.getLogger("autm.tools")

YES_FLOOR = 0.45        # Kev's calibrated softmax over every tool: the pick must hold this much of it
MARGIN = 0.15           # and lead the runner-up ("none" included) by this much
SHORTLIST = 14          # without Kev (still loading): the hashed-word shortlist the writer chooses from
NONE = "none"
ASK_GEMMA_FLOOR = 0.12  # Kev unsure but something plausible: the writer chooses among its top few
ASK_GEMMA_TOP = 5

# what a quiet tool never does, when the request leads with it ("send the notes to Priya"); the
# same words inside an item ("remind me to buy milk", "add email the landlord") are fine
FORBIDDEN = re.compile(r"^(?:(?:hey )?autm,? |please |can you |could you |and |then )*(?:send|email|e-mail|message|text|"
                       r"whatsapp|post|tweet|buy|pay|order|delete|remove|erase|uninstall|open|launch|search|google|"
                       r"write|draft|reply)\b", re.I)
QUIET_DOMAINS = {"notch", "timer", "calendar", "reminders", "todos", "mac", "prompter", "clipboard", "music"}   # web/youtube may "search" and "open"
QUESTION = re.compile(r"^(?:what|when|where|which|who|how|do|does|did|am|is|are|any|can i)\b|\?$", re.I)
SHOW_ONLY = re.compile(r"\b(?:add|put|schedule|book|create|set|start|stop|cancel|remind|delete|remove)\b", re.I)
GATE_WORDS = re.compile(
    r"\b(?:timers?|countdown|alarm|weather|forecast|rain(?:ing|y)?|snow|umbrella|hot|cold|chilly|temperature|"
    r"calendar|schedule|agenda|meetings?|events?|appointments?|remind(?:er|ers)?|to-?dos?|todo|tasks?|"
    r"battery|charge|cpu|memory|ram|disk|storage|space|playing|song|track|music|usage|tokens?|limits?|"
    r"claude|codex|copilot|credits?|minutes?|hours?|today|tomorrow|tonight|screen ?time|apps?|spent|mac|laptop|"
    r"agents?|sessions?|airpods|headphones|mouse|keyboard|trackpad|earbuds|bluetooth)\b", re.I)



@dataclass
class Pick:
    tool: Tool
    match: re.Match | None
    how: str                                  # "rule" | "decider" | "gemma" | "assistant"
    confidence: float
    options: list[str] = field(default_factory=list)   # what Kev chose between (decision log)
    args: dict[str, Any] = field(default_factory=dict)


def rule_tools() -> list[Tool]:
    """Tools whose own triggers decide before the app rules: the new domains first (their phrases are
    the more specific: "check off the reminder to …" before the to-dos' "check off …"), then the widgets."""
    return [t for t in registry.NEW if t.triggers] + [t for t in registry.WRAPPED if t.triggers and t.domain == "notch"]


def by_rule(task: str, tools: list[Tool] | None = None) -> Pick | None:
    for t in tools or rule_tools():
        if m := t.trigger(task):
            args = {k: v for k, v in m.groupdict().items() if v}
            return Pick(t, m, "rule", 1.0, args=args)
    return None


def allowed(t: Tool, task: str, context: str = "", carded: bool = False) -> str | None:
    """Why a model's pick can't be acted on, or None if policy allows it. `context` (the recent conversation)
    may supply the verb a tool needs; so may a confirm card (`carded`) that shows you exactly what will
    happen before it does ("just ask them about the MOU": the email is on the card, you say yes or no)."""
    if t.risk == "never":
        return None                                   # the refusal tool explains itself
    m = FORBIDDEN.search(task)
    if m and t.domain in QUIET_DOMAINS and not (t.needs and re.search(t.needs, m.group(0), re.I)):   # its own verb is fine
        return "the request asks for something this tool doesn't do"
    if t.needs and not carded and not re.search(t.needs, task, re.I) and not (context and re.search(t.needs, context, re.I)):
        return f"“{t.description}” needs the request to say so"
    if t.risk == "read" and t.domain in QUIET_DOMAINS and SHOW_ONLY.search(task):
        return "the request asks for a change, not a look"
    if t.risk not in ("read",) and QUESTION.search(task) and t.domain in QUIET_DOMAINS:
        return "a question only ever shows something, it never changes it"
    return None


async def shortlist(decider: Any, task: str, tools: list[Tool], k: int | None = None) -> list[Tool]:
    """The `k` tools closest to the request by hashed words: only while Kev isn't ready (`rank` is better)."""
    k = SHORTLIST if k is None else k
    if not k or len(tools) <= k or not hasattr(decider, "embed"):
        return tools
    texts = [task] + [f"{t.description}. " + "; ".join(list(t.examples[0])[:3]) for t in tools]
    try:
        vecs = await decider.embed(texts)
    except Exception:
        log.exception("shortlist embed failed; using every tool")
        return tools
    import numpy as np
    v = np.asarray(vecs, dtype=np.float32)
    v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-6)
    scores = v[1:] @ v[0]
    order = np.argsort(-scores)[:k]
    return [tools[i] for i in order]


def ready(decider: Any) -> bool:
    return bool(getattr(decider, "ready", None) and decider.ready.is_set() and hasattr(decider, "predict"))


async def rank(decider: Any, task: str, tools: list[Tool]) -> dict[str, float]:
    """Kev's probability for every tool (and "none"), one call."""
    criteria = {t.name: t.description for t in tools} | {NONE: prompts.DECIDER_NO_TOOL}
    r = await decider.predict({"request": task},
                              {"tool": {"type": "choice", "instructions": prompts.DECIDER_WHICH_TOOL, "criteria": criteria}})
    return {k: float(p) for k, p in r["answers"]["tool"]["probabilities"].items() if k in criteria}


async def by_decider(decider: Any, task: str, tools: list[Tool] | None = None, need_gate_words: bool = False,
                     gemma: Any = None, ranked: dict[str, float] | None = None) -> Pick | None:
    """Kev over every tool. `ranked` gets Kev's probabilities, for the assistant to start from."""
    if not ready(decider):
        return None
    if need_gate_words and not GATE_WORDS.search(task):
        return None
    pool = list(tools or registry.TOOLS)
    by_name = {t.name: t for t in pool}
    probs = await rank(decider, task, pool)
    if ranked is not None:
        ranked.clear()
        ranked.update(probs)
    order = sorted(probs, key=probs.get, reverse=True)
    top = order[0]
    best = probs[top]
    second = probs[order[1]] if len(order) > 1 else 0.0
    log.info("tool decider: %s (%.2f, next %s %.2f)", top, best, order[1] if len(order) > 1 else "-", second)
    options = [by_name[n].description for n in order[:12] if n in by_name]
    if top == NONE or best < YES_FLOOR or best - second < MARGIN:
        if top == NONE and best >= YES_FLOOR:                 # sure it's none of them: leave it alone
            return None
        cands = [n for n in order if n != NONE]
        if gemma is None or not cands or probs[cands[0]] < ASK_GEMMA_FLOOR:
            return None
        return await by_gemma(gemma, task, [by_name[n] for n in cands[:ASK_GEMMA_TOP] if probs[n] >= ASK_GEMMA_FLOOR / 2],
                              options, {n: probs[n] for n in cands[:ASK_GEMMA_TOP]})
    t = by_name[top]
    if why := allowed(t, task):
        log.info("tool pick %s refused by policy: %s", t.name, why)
        return None
    return Pick(t, None, "decider", best, options=options)


async def by_gemma(gemma: Any, task: str, candidates: list[Tool], options: list[str],
                   decider_probs: dict[str, float]) -> Pick | None:
    """Kev narrowed it down but wasn't sure: the writer chooses with a checked tool call over those
    candidates (or none), and fills the arguments in the same call. Only grounded arguments are kept
    (a call still invalid after its retry keeps its valid part, never runs on nothing); policy has
    the last word."""
    if not candidates or not hasattr(gemma, "tool_calls"):
        return None
    from .calls import checked_call

    got = await checked_call(gemma, task, candidates)
    log.info("tool gemma over %s: %s %s%s", [t.name for t in candidates], got.tool.name if got.tool else None,
             got.args, f" (invalid: {got.error})" if got.error else "")
    if got.tool is None:
        return None
    t = got.tool
    if why := allowed(t, task):
        log.info("gemma pick %s refused by policy: %s", t.name, why)
        return None
    from .grounding import settle
    args, _missing, dropped = settle(t, got.raw or got.args, task)
    if dropped:
        log.info("gemma args dropped for %s: %s", t.name, dropped)
    return Pick(t, None, "gemma", decider_probs.get(t.name, 0.0), options=options, args=args)


# MARK: compound requests ("play lo-fi and start a 25 minute timer")

CONJ = re.compile(r"\s*(?:,\s*)?\b(?:and then|and also|then|and|after that|also)\b\s*", re.I)


# where a message or text starts, nothing after it is split ("message mom that I'm late and tired")
_PAYLOAD = re.compile(r"\b(?:that|saying|to say|which says|says)\b|[:“\"]", re.I)
VERBS = re.compile(
    r"^(?:please |can you |could you |also |then |and |now |just )*(?:open|play|search|find|look|go|click|tap|press|"
    r"type|write|send|message|text|email|set|start|stop|turn|make|create|add|remove|delete|show|close|quit|hide|"
    r"move|take|copy|paste|fill|scroll|select|pause|resume|skip|call|tell|remind|put|read|summari[sz]e|translate|"
    r"save|download|launch|switch|check|google|navigate|get|book|order|draft|reply|mute|unmute|lock|dim|"
    r"increase|decrease|raise|lower|like|share|pin|star)\b", re.I)


def clauses(task: str) -> list[str]:
    """The parts of a compound request: split on and / then, but never inside a message's text."""
    cut = _PAYLOAD.search(task)
    head, tail = (task[:cut.start()], task[cut.start():]) if cut else (task, "")
    parts = [p.strip(" ,.") for p in CONJ.split(head) if p and p.strip(" ,.")]
    if tail and parts:
        parts[-1] = (parts[-1] + " " + tail).strip()
    return parts if len(parts) >= 2 else []


def instruction(part: str) -> bool:
    """Starts like its own command ("play the first song"), not a fragment ("tired")."""
    return bool(VERBS.match(part.strip()))
