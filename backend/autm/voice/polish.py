"""Dictation cleanup ("Clean up with Mind" in Settings › Dictation).

`tidy` is the plain pass (no model): fillers and stutters out, a capital and a full stop. `polish`
asks the writer you chose (Gemma on this Mac, or your own model) for a proper cleanup, then checks
the result is still your words: a model that answered the question, summarized, or added its own
text is thrown away and the plain pass is used instead.
"""

from __future__ import annotations

import re

FILLERS = r"(?:um+|uh+|uhm+|erm*|ah+|hmm+|mhm)"
MIN_WORDS = 4                 # shorter dictations get the plain pass only
QUESTION = {"what", "why", "how", "when", "where", "who", "which", "whose", "is", "are", "am", "can", "could",
            "do", "does", "did", "will", "would", "should", "shall", "may", "have", "has"}


def tidy(text: str) -> str:
    t = re.sub(rf"(?i)(?:^|(?<=[\s,.;!?]))(?:{FILLERS})[,.]?(?=\s|$)", "", text)
    t = re.sub(r"(?i)\b(\w+)(?:\s+\1\b)+", r"\1", t)                # "I I think" -> "I think"
    t = re.sub(r"\s+([,.;!?])", r"\1", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" ,")
    if not t:
        return ""
    t = t[0].upper() + t[1:]
    if t[-1].isalnum():
        t += "?" if t.split()[0].lower().strip(",") in QUESTION else "."
    return t


def _words(s: str) -> list[str]:
    return re.findall(r"[\w']+", s.lower())


def keeps_words(raw: str, cleaned: str) -> bool:
    """The cleanup may drop and reorder a little, but almost every word must be one that was said."""
    said, out = set(_words(raw)), _words(cleaned)
    if not out:
        return False
    foreign = sum(1 for w in out if w not in said)
    return foreign / len(out) <= 0.15 and len(cleaned) <= len(raw) * 1.2 + 20


async def polish(writer, text: str, terms: list[str] | None = None, app: str | None = None) -> str:
    plain = tidy(text)
    if len(_words(text)) < MIN_WORDS or writer is None:
        return plain
    user = f"<text>{text}</text>"
    if terms:
        user += "\nSpell these as written: " + ", ".join(terms[:40])
    if app:
        user += f"\nIt goes into {app}."
    g = await writer.generate("dictation", user, max_tokens=min(1200, len(_words(text)) * 2 + 60))
    cleaned = g.text.strip().strip('"').strip()
    return cleaned if keeps_words(text, cleaned) else plain
