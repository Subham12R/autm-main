"""Which tool a request is for: exact phrase, else Laya over a shortlist, then policy.

1. Rule      anchored trigger phrases of the widget and new tools ("set a timer for 5 minutes").
             App tools (Spotify, WhatsApp...) keep the loop's app-aware matching (named app, the
             app in front, apps that claim the request) and are converted to tools there.
2. Shortlist Laya's encoder ranks every tool's description and examples against the request and
             keeps the closest few, so one Laya call stays small as the catalog grows.
3. Laya      one batched call: a yes/no per shortlisted tool ("This request asks to <tool>."), plus
             the notch gate when a widget tool is in play; the best must clear 0.5 and lead by 0.15.
4. Policy    the pick has to fit the request: the verb a change needs, no change from a question,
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

YES_FLOOR = 0.5
MARGIN = 0.15
GATE_FLOOR = 0.5
SHORTLIST = 0           # 0: Laya scores every tool (the encoder shortlist dropped the right tool too often)
ASK_GEMMA_FLOOR = 0.12  # Laya unsure but something plausible: let Gemma choose among its top few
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


_NUMBERISH = re.compile(r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|"
                        r"fifty|sixty|hundred|half|quarter|an? (?:hour|minute|second))\b", re.I)


@dataclass
class Pick:
    tool: Tool
    match: re.Match | None
    how: str                                  # "rule" | "laya" | "gemma"
    confidence: float
    options: list[str] = field(default_factory=list)   # what Laya chose between (decision log)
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


def allowed(t: Tool, task: str) -> str | None:
    """Why a Laya pick can't be acted on, or None if policy allows it."""
    if t.risk == "never":
        return None                                   # the refusal tool explains itself
    m = FORBIDDEN.search(task)
    if m and t.domain in QUIET_DOMAINS and not (t.needs and re.search(t.needs, m.group(0), re.I)):   # its own verb is fine
        return "the request asks for something this tool doesn't do"
    if t.needs and not re.search(t.needs, task, re.I):
        return f"“{t.description}” needs the request to say so"
    if t.risk == "read" and t.domain in QUIET_DOMAINS and SHOW_ONLY.search(task):
        return "the request asks for a change, not a look"
    if t.risk not in ("read",) and QUESTION.search(task) and t.domain in QUIET_DOMAINS:
        return "a question only ever shows something, it never changes it"
    return None


async def shortlist(laya: Any, task: str, tools: list[Tool], k: int | None = None) -> list[Tool]:
    """The `k` tools closest to the request by Laya's encoder (all of them without one)."""
    k = SHORTLIST if k is None else k
    if not k or len(tools) <= k or not hasattr(laya, "embed"):
        return tools
    texts = [task] + [f"{t.description}. " + "; ".join(list(t.examples[0])[:3]) for t in tools]
    try:
        vecs = await laya.embed(texts)
    except Exception:
        log.exception("shortlist embed failed; using every tool")
        return tools
    import numpy as np
    v = np.asarray(vecs, dtype=np.float32)
    v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-6)
    scores = v[1:] @ v[0]
    order = np.argsort(-scores)[:k]
    return [tools[i] for i in order]


def statement(t: Tool) -> str:
    return prompts.laya_notch_does(t.description)


async def by_laya(laya: Any, task: str, tools: list[Tool] | None = None, need_gate_words: bool = False,
                  gemma: Any = None) -> Pick | None:
    if not getattr(laya, "ready", None) or not laya.ready.is_set() or not hasattr(laya, "predict"):
        return None
    if need_gate_words and not GATE_WORDS.search(task):
        return None
    pool = await shortlist(laya, task, tools or registry.TOOLS)
    questions = {f"i{n}": {"type": "noul", "instructions": statement(t)} for n, t in enumerate(pool)}
    gated = any(t.domain == "notch" for t in pool)
    if gated:
        questions["notch"] = {"type": "noul", "instructions": prompts.LAYA_IS_NOTCH}
    r = await laya.predict({"request": task}, questions)
    probs = [r["answers"][f"i{n}"]["noul"] for n in range(len(pool))]
    ranked = sorted(range(len(pool)), key=lambda n: probs[n], reverse=True)
    best = probs[ranked[0]]
    second = probs[ranked[1]] if len(ranked) > 1 else 0.0
    t = pool[ranked[0]]
    gate = r["answers"]["notch"]["noul"] if gated else 1.0
    log.info("tool laya: %s (%.2f, next %.2f%s)", t.name, best, second, f", notch gate {gate:.2f}" if gated else "")
    options = [x.description for x in pool]
    if best < YES_FLOOR or best - second < MARGIN or (t.domain == "notch" and gate < GATE_FLOOR):
        if gemma is None or best < ASK_GEMMA_FLOOR:
            return None
        return await by_gemma(gemma, task, [pool[n] for n in ranked[:ASK_GEMMA_TOP] if probs[n] >= ASK_GEMMA_FLOOR / 2],
                              options, {pool[n].name: probs[n] for n in ranked[:ASK_GEMMA_TOP]})
    if why := allowed(t, task):
        log.info("tool pick %s refused by policy: %s", t.name, why)
        return None
    return Pick(t, None, "laya", best, options=options)


async def by_gemma(gemma: Any, task: str, candidates: list[Tool], options: list[str],
                   laya_probs: dict[str, float]) -> Pick | None:
    """Laya narrowed it down but wasn't sure: Gemma 4 chooses with a native tool call over those
    candidates (or none), and fills the arguments in the same call. Policy still has the last word."""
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
    args = got.args if not got.error else {}           # still invalid after the retry: the tool asks for what it needs
    if not _NUMBERISH.search(task):                    # "decrease the brightness" has no level in it
        args = {k: v for k, v in args.items() if not isinstance(v, (int, float)) or isinstance(v, bool)}
    return Pick(t, None, "gemma", laya_probs.get(t.name, 0.0), options=options, args=args)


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
