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

_LEAD = re.compile(
    r"^(?:hey|hi|hello|ok|okay|so|um+|uh+|autm|autumn|please|can you|could you|would you|will you|just|now|"
    r"quickly|go ahead and|i want you to|i need you to|help me|and|then)\b[\s,.!]*", re.I)
_ASK = re.compile(
    r"^(?:(?P<bare>reply|respond|answer)|(?:write|text|email|message)\s+back|"
    r"(?:write|draft|compose|type|send|give me|prepare|make)\s+(?:me\s+)?(?:a|an|the|my)?\s*"
    r"(?:quick|short|polite|brief|nice|proper|good)?\s*(?:reply|response|answer|message|email|mail|text))\b(?P<rest>.*)$",
    re.I | re.S)
# "he replied to this": speech-to-text's take on "hey, reply to this"
_MISHEARD = re.compile(r"^(?:he|hey)\s+replied\s+to\s+(?:this|that|him|her|them)$", re.I)
_TARGET = re.compile(
    r"^\s*(?:to|for)\s+(?:this|that|him|her|them|it|(?:the|his|her|their|my)\s+\w+)"
    r"(?:\s+(?:email|mail|message|text|chat|thread|conversation|person|one|guy))?\b", re.I)
_TAIL = re.compile(r"^\s*(?:and\s+)?(?:draft|write|compose|type)\s+(?:a|an|the)?\s*(?:message|reply|response|email)\b", re.I)
_GIST = re.compile(
    r"^[\s,:.?!-]*(?:(?:and\s+)?(?:say|tell (?:him|her|them))(?: that)?\b|saying|that says|which says|telling (?:him|her|them)(?: that)?|and say(?: that)?|and tell (?:him|her|them)(?: that)?|"
    r"to say(?: that)?|that|with|about|:|-)?\s*(?P<gist>.*)$", re.I | re.S)
_FILLER_GIST = re.compile(r"^(?:here|now|please|back|for me|in here|over here|in this)?$", re.I)


def reply_request(text: str) -> str | None:
    """What the user wants the reply to say ("" for "just write a good reply"), or None if this is just
    dictation. Loose on purpose: people say "can you just reply that…", "Hey, reply to this", "draft a
    message here"; speech-to-text adds commas and turns "hey reply" into "he replied"."""
    t = " ".join(text.split()).strip(" .!?")
    if not t:
        return None
    if _MISHEARD.match(t):
        return ""
    led = False
    while (m := _LEAD.match(t)) and m.end() > 0:
        t, led = t[m.end():].strip(), True
    m = _ASK.match(t)
    if not m:
        return None
    rest = m.group("rest")
    if m.group("bare"):
        # a bare "reply" has to be a request: followed by to/that/saying..., or said on its own after "hey"
        if not re.match(r"^\s*(?:$|to\b|for\b|that\b|saying\b|and\b|with\b|back\b|:|-|telling\b)", rest, re.I):
            return None
        if not rest.strip() and not led:
            return None                                   # a lone "reply" is a word to type
    rest = re.sub(r"^\s*back\b", "", rest, count=1, flags=re.I)
    rest = _TARGET.sub("", rest, count=1)
    rest = _TAIL.sub("", rest, count=1)
    gist = (_GIST.match(rest).group("gist") if _GIST.match(rest) else rest).strip(" ,.-")
    return "" if _FILLER_GIST.match(gist) else gist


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
            if w.lower() in _STOP:
                continue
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
        if w.lower() in _COMMON or w.lower() in _STOP:
            return w                                            # "you" stays "you" even if "You" is on screen
        if _key(w) in by_key:
            return by_key[_key(w)]
        if len(w) < 4:
            return w
        for t in terms:
            if " " not in t and len(t) >= 4 and _sounds_like(w, t):
                return t
        return w

    return re.sub(r"[A-Za-z][A-Za-z'’-]*", swap, out)


_STOP = set("""a an the i you he she it we they me him her us them my your his its our their this that these those is are
was were be been being am do does did done have has had will would can could should shall may might must not no yes
and or but if so then than as at by for from in into of on onto out over to up with about after again all also any
because before below between both down during each few how just more most much now off once only other own same some
such too very what when where which while who whom why here there just get got go going want need like know think say
said see look let make made take come came thanks thank please hey hi hello ok okay sure done good great fine sorry
today tomorrow tonight morning evening week month year time day night""".split())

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
