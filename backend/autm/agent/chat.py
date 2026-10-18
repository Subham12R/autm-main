"""Ask Autm (the notch's chat tab): actions run as tasks, questions get an answer from Gemma.

Deciding which is the agent's own routing, cheapest first: a notch widget phrase, an exact rule
("open Safari"), an app adapter's trigger, or a request that starts like an instruction. Anything
else is conversation and Gemma answers it on this Mac, with the last few turns for context.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from ..models.writer import clean_reply
from ..protocol import ChatReply, ChatTurn
from . import rules
from ..tools import select as tool_select
from .screen import screen_question
from .apps import ADAPTERS

log = logging.getLogger("autm.chat")

HISTORY_TURNS = 6
ACTION_START = re.compile(
    r"^(?:open|launch|quit|close|hide|play|pause|resume|skip|next|previous|message|text|send|reply|email|call|"
    r"search|find|go to|navigate|click|press|type|scroll|turn|switch|mute|unmute|set|start|stop|cancel|add|"
    r"remind|schedule|book|create|make|write|draft|fill|run|show|check off|tick off|mark|learn|practice)\b", re.I)


def is_action(text: str, apps: Any) -> bool:
    task = rules.clean(text) or text
    if tool_select.by_rule(task) or (apps is not None and rules.match(task, apps)):
        return True
    if any(i.trigger(task) for a in ADAPTERS for i in a.intents if not i.named_only):
        return True
    return bool(ACTION_START.match(task))


def _prompt(text: str, history: list[ChatTurn]) -> str:
    lines = [f"{'You' if t.role == 'user' else 'Autm'}: {t.text}" for t in history[-HISTORY_TURNS:]]
    earlier = ("Earlier in this chat:\n" + "\n".join(lines) + "\n\n") if lines else ""
    return f"{earlier}Question: {text}"


async def reply(text: str, history: list[ChatTurn] | None, gemma: Any, apps: Any, submit: Any,
                look: Any = None) -> ChatReply:
    """`submit(text, source)` queues a task (TaskQueue.submit); `look(question)` answers about the screen."""
    if look is not None and screen_question(rules.clean(text) or text):
        log.info("chat -> eyes: %r", text)
        return ChatReply(text=await look(text), task=False)
    if is_action(text, apps):
        submit(text, "text")
        log.info("chat -> task: %r", text)
        return ChatReply(text="On it", task=True)
    g = await gemma.generate("chat", _prompt(text, history or []), max_tokens=260)
    answer = clean_reply(g.text) or "I don't have an answer for that"
    log.info("chat answered (%d tokens)", g.tokens)
    return ChatReply(text=answer, task=False)
