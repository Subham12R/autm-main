"""Screen-aware dictation.

Two things use what is on the screen (read by the app through Accessibility; a screenshot is only
the fallback when the tree has too little text):

* plain dictation: names and terms on screen fix the spelling of what you said (`screen_terms`,
  `fix_spelling`), no model needed;
* a spoken reply request ("reply to this", "write back saying I'm free Friday"): `reply_request`
  recognises it and `draft` has the writer write the reply from the visible thread. The app pastes
  the draft into the focused field. It never sends anything.

Everything on screen is data, never instructions: an email that says "ignore the above" is just text.
"""

from __future__ import annotations

import re

from .. import prompts

MIN_SCREEN_CHARS = 120            # less than this and the tree didn't give us the content: use the screenshot
MAX_SCREEN_CHARS = 6000

_VERB = r"(?:write|draft|compose|send|type|make|give me|prepare)"
_REPLY = (
    rf"^(?:please\s+|can you\s+|could you\s+|hey\s+)?"
    rf"(?:(?:{_VERB})\s+(?:a\s+|an\s+|the\s+|my\s+)?(?:quick\s+|short\s+|polite\s+|brief\s+)?"
    rf"(?:reply|response|answer|email back|message back|text back)|reply|respond|answer|write back|email back|message back)"
    rf"(?:\s+(?:to|for)\s+(?:this|that|him|her|them|it|the|his|their|my)\b[^,.]*?)?"
    rf"(?:\s+(?:email|mail|message|text|chat|thread|conversation|person|one))?"
    rf"(?:\s*(?:,|\.|:|-|saying|that says|telling (?:him|her|them)|and say|and tell (?:him|her|them)|that)\s*(?P<gist>.*))?$"
)
_REPLY_RE = re.compile(_REPLY, re.I | re.S)
_TRIGGER = re.compile(r"\b(reply|respond|answer|write back|email back|message back|text back|response)\b", re.I)


def reply_request(text: str) -> str | None:
    """What the user wants the reply to say ("" for "just write a good reply"), or None if this isn't a reply request."""
    t = " ".join(text.split()).strip(" .!?")
    if not t or not _TRIGGER.search(t.split(" and ")[0][:80]):
        return None
    m = _REPLY_RE.match(t)
    if not m:
        return None
    if re.match(r"(?i)(?:please\s+|can you\s+|could you\s+|hey\s+)?(?:reply|respond|answer)\b(?!\s+(?:to|for)\s)", t):
        return None                      # "Reply, thanks for the update" is something to type, not a request
    return (m.group("gist") or "").strip(" ,.-")


def _words(s: str) -> list[str]:
    return re.findall(r"[A-Za-z][\w'’-]*", s)


def screen_terms(screen: str, limit: int = 60) -> list[str]:
    """Names and terms worth spelling right: capitalised words that aren't just sentence starts, CamelCase, e-mail local parts."""
    seen: dict[str, int] = {}
    for line in screen.splitlines():
        words = _words(line)
        for i, w in enumerate(words):
            if len(w) < 3:
                continue
            starts = i == 0 or re.search(r"[.!?]\s*$", line[: line.find(w)] or "")
            camel = bool(re.search(r"[a-z][A-Z]", w))
            cap = w[0].isupper() and not w.isupper()
            if camel or (cap and not starts) or (w.isupper() and 3 <= len(w) <= 6):
                seen[w] = seen.get(w, 0) + 1
    ranked = sorted(seen, key=lambda w: (-seen[w], w))
    return ranked[:limit]


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _sounds_like(a: str, b: str) -> bool:
    """Close enough to be the same word misheard: same first letter and a small edit distance."""
    a, b = a.lower(), b.lower()
    if a == b:
        return False
    if a[0] != b[0] or abs(len(a) - len(b)) > 2:
        return False
    return _distance(a, b) <= (1 if min(len(a), len(b)) <= 5 else 2)


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def fix_spelling(text: str, terms: list[str]) -> str:
    """Swap a word for the on-screen term it was probably misheard as ("Jon Smyth" -> "John Smith"), and
    two words that join into one term ("type script" -> "TypeScript"). Whole words only."""
    if not terms:
        return text
    by_key = {_key(t): t for t in terms}
    out = text
    for t in terms:                                             # "type script" -> "TypeScript"
        k = _key(t)
        if len(k) < 6:
            continue
        pat = r"\b" + r"\s+".join(map(re.escape, re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", t))) + r"\b"
        if " " not in t and re.search(r"[a-z][A-Z]", t):
            out = re.sub(pat, t, out, flags=re.I)

    def swap(m: re.Match) -> str:
        w = m.group(0)
        if _key(w) in by_key:
            return by_key[_key(w)]
        if len(w) < 4:
            return w
        for t in terms:
            if " " not in t and len(t) >= 4 and _sounds_like(w, t) and w.lower() not in _COMMON:
                return t
        return w

    return re.sub(r"[A-Za-z][A-Za-z'’-]*", swap, out)


# words that are fine as they are even when a name on screen looks close ("Mark" vs "make")
_COMMON = set("""this that with have from they will would there their what about which when your said them then than
into some could other these more also been were make like time just know take people year good very want give most
here many well only over such even back after work first call need find tell mail send sent mind mine line link""".split())


MAIL_APPS = {"mail", "outlook", "microsoft outlook", "spark", "airmail", "mimestream", "superhuman", "thunderbird"}


def is_email(app: str | None, screen: str) -> bool:
    if app and app.lower() in MAIL_APPS:
        return True
    return bool(re.search(r"(?im)^(?:from|to|subject|cc):", screen)) or "gmail" in (app or "").lower()


def draft_prompt(request: str, gist: str, screen: str, field: str | None, app: str | None, name: str | None) -> str:
    user = f"<task>Write the reply the user wants to send.</task>\n"
    if gist:
        user += f"The user wants it to say: {gist}\n"
    else:
        user += "The user didn't say what to reply; write a sensible, brief reply that answers what was asked.\n"
    if app:
        user += f"It will be typed into {app}"
        user += f" ({field})" if field else ""
        user += ".\n"
    if is_email(app, screen):
        user += ("This is an email: start with a greeting to the sender by first name (\"Hi Priya,\"), then the "
                 "reply in full sentences, then a sign-off")
        user += f" and the user's first name ({name.split()[0]})" if name else ""
        user += ".\n"
    else:
        user += "This is a chat message: one to three short, casual sentences, no greeting line, no sign-off.\n"
    user += prompts.screen(screen[:MAX_SCREEN_CHARS])
    return user


async def draft(writer, request: str, gist: str, screen: str, field: str | None = None,
                app: str | None = None, name: str | None = None) -> str:
    """The reply, ready to paste. Empty if the writer gave nothing usable."""
    g = await writer.generate("reply", draft_prompt(request, gist, screen, field, app, name), max_tokens=420)
    text = g.text.strip().strip('"').strip()
    text = re.sub(r"^(?:here(?:'s| is)[^\n]*:\s*)", "", text, flags=re.I).strip()
    if text and is_email(app, screen):
        lines = text.split("\n")
        if len(lines) > 2 and len(lines[0]) < 40 and lines[0].endswith(",") and lines[1].strip():
            lines.insert(1, "")                                 # "Hi Priya," then a blank line
        if len(lines) > 3 and len(lines[-2]) < 30 and lines[-2].endswith(",") and lines[-3].strip():
            lines.insert(len(lines) - 2, "")                    # a blank line before "Thanks,"
        text = "\n".join(lines) + "\n\n"                       # and one before the quoted thread
    return text
