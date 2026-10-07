"""Multi-step requests inside an app: Needle 3 plans the steps (Gemma when Needle can't run), Laya does them.

"search for RG, open the chat and say hi" is more than the rule parser can split. Gemma gets the
request and a compact list of what's on screen (as untrusted data) and writes short step phrases
("click “New Chat”", "type “hi” into “Message”", "press return"). Each phrase goes through the
same parser and the same Laya actor as a spoken step, so every element is still matched against
the live screen, risky steps still need your OK, and each step is verified before the next.
"""

from __future__ import annotations

import logging
import re

from .. import guard, prompts
from ..actor.intent import Step, plan_clause
from ..actor.matcher import Element
from .rules import RISK_WORDS

log = logging.getLogger("autm.planner")

MAX_STEPS = 8
LISTED = 70
_ORDER = {"field": 0, "search": 0, "button": 1, "tab": 1, "menuitem": 3, "row": 2, "cell": 2, "link": 2,
          "checkbox": 1, "radio": 1, "popup": 1, "slider": 2, "text": 4}


def screen_listing(els: list[Element], limit: int = LISTED) -> str:
    """What Gemma sees: the most useful elements first, labels redacted, one line each."""
    seen, lines = set(), []
    for e in sorted((e for e in els if e.label), key=lambda e: _ORDER.get(e.kind, 3)):
        key = (e.kind, e.label)
        if key in seen:
            continue
        seen.add(key)
        where = e.context.split(" › ")[-1] if e.context else ""
        lines.append(f"{e.kind} “{guard.redact(e.label)[:60]}”" + (f" ({where[:30]})" if where else ""))
        if len(lines) >= limit:
            break
    return "\n".join(lines)


def _risky_beyond_request(step_text: str, request: str) -> bool:
    low, req = step_text.lower(), request.lower()
    return any(re.search(rf"\b{re.escape(w)}\b", low) and not re.search(rf"\b{re.escape(w)}\b", req)
               for w in RISK_WORDS)


def to_steps(phrases: list[str], request: str) -> list[Step]:
    steps: list[Step] = []
    for raw in phrases[:MAX_STEPS]:
        phrase = re.sub(r"\s*\([^)]{1,40}\)\s*$", "", str(raw).strip())     # Gemma copies the (where) part
        phrase = re.sub(r"[”\"]\s*\([^)]{1,40}\)", "”", phrase)
        if not phrase:
            continue
        if _risky_beyond_request(phrase, request):
            log.info("plan stops before %r: the request didn't ask for that", phrase)
            break
        steps.extend(s for s in plan_clause(phrase) if s.target or s.text or s.combo)
    return steps[:MAX_STEPS]


NEEDLE_LISTED = 30          # enum entries per tool: keeps the schema inside Needle's context
KEYS = ["return", "escape", "tab", "space", "down", "up", "cmd+f", "cmd+n", "cmd+l"]


def needle_tools(labels: list[str]) -> list[dict]:
    from ..learn.needle_data import ui_tools
    tools = [t for t in ui_tools(labels) if t["name"] in ("click", "type_into")]
    tools.append({"name": "press_key", "description": "Press a key on the keyboard.",
                  "parameters": {"type": "object", "properties": {"key": {"type": "string", "enum": KEYS}},
                                 "required": ["key"]}})
    return tools


def phrases_from_calls(calls: list[tuple[str, dict]]) -> list[str]:
    """Needle's calls as the planner's step phrases ("click “New Chat”", "type “hi” into “Message”")."""
    out = []
    for name, a in calls:
        m = re.match(r'^[^"]*"(.*?)"', str(a.get("element", "")))
        label = m.group(1) if m else ""
        if name == "click" and label:
            out.append(f"click “{label}”")
        elif name == "type_into" and label and a.get("text"):
            out.append(f"type “{a['text']}” into “{label}”")
        elif name == "press_key" and a.get("key"):
            out.append(f"press {a['key']}")
    return out


async def plan_with_needle(writer, request: str, els: list[Element], app_name: str,
                           done: list[str] | None = None) -> list[Step] | None:
    """Needle's ordered calls over what's on screen. [] = nothing fits (a stall: replan, don't guess);
    None = Needle isn't available, ask Gemma."""
    from ..learn.needle_data import ascii_label, observation

    if not getattr(writer, "needle_ready", False):
        return None
    seen, labels = set(), []
    for e in sorted((e for e in els if e.label), key=lambda e: _ORDER.get(e.kind, 3)):
        lab = ascii_label(e.describe())
        if lab not in seen:
            seen.add(lab)
            labels.append(guard.redact(lab)[:90])
        if len(labels) >= NEEDLE_LISTED:
            break
    if not labels:
        return []
    query = observation(app_name, request, "the steps still left", labels, "; ".join(done) if done else "nothing yet")
    try:
        r = await writer.needle.calls(query, needle_tools(labels))
    except Exception as err:
        log.warning("needle plan failed (%s); asking Gemma", err)
        return None
    calls = [(c["name"], dict(c.get("arguments") or {})) for c in r.get("function_calls") or []]
    steps = to_steps(phrases_from_calls(calls), request)
    log.info("needle plan for %r (conf %.2f): %s", request, r.get("confidence") or 0, [s.describe() for s in steps])
    return steps


async def plan(gemma, request: str, els: list[Element], app_name: str, done: list[str] | None = None) -> list[Step]:
    """The steps still left (empty when it's done or can't be done here)."""
    if (steps := await plan_with_needle(gemma, request, els, app_name, done)) is not None:
        return steps
    listing = screen_listing(els)
    so_far = "; ".join(done) if done else "nothing yet"
    user = f"App: {app_name}\nRequest: {request}\nDone so far: {so_far}\n\nOn screen:\n{prompts.screen(listing)}"
    d = await gemma.generate_json("plan", user, max_tokens=220)
    phrases = d.get("steps") if isinstance(d, dict) else None
    if not isinstance(phrases, list):
        return []
    steps = to_steps(phrases, request)
    log.info("plan for %r: %s", request, [s.describe() for s in steps])
    return steps
