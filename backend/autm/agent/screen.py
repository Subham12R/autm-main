"""Requests about what's on the screen ("what's on my screen", "explain this error"): Autm's eyes."""

from __future__ import annotations

import re

SCREEN_QUESTION = re.compile(
    r"^(?:"
    r"what(?:'s| is) (?:on )?(?:my|the|this) (?:screen|window|page)"
    r"|what am i (?:looking at|seeing)"
    r"|(?:look at|check|see|read) (?:my|the|this) (?:screen|window|page)"
    r"|can you see (?:my|the|this) screen"
    r"|(?:read|explain|summari[sz]e|translate|describe|analy[sz]e) (?:this|that|it|what(?:'s| is) on (?:my|the) screen"
    r"|what i(?:'ve| have)? (?:opened|open|got open)|the (?:screen|page|window|error|email|message|article|chart|doc(?:ument)?))"
    r"|what does (?:this|it|that) (?:say|mean)"
    r"|what(?:'s| is) (?:this|that) (?:error|message|popup|dialog|warning|page|chart|graph|code)"
    r"|help me (?:with|understand) (?:this|what(?:'s| is) on (?:my|the) screen)"
    r"|i(?:'ve| have)? (?:just )?opened .+?(?:[,.]| and| so)\s*(?:what|explain|summari[sz]e|read|help|tell|can you|look).*"
    r")\b", re.I)


def screen_question(task: str) -> bool:
    return bool(SCREEN_QUESTION.search(task.strip()))
