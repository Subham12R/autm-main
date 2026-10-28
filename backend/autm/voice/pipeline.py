"""Dictation, layer by layer: what you said becomes what you meant to write.

  1 prompt      what Whisper is told before it listens: the style you speak (sets spelling and script),
                your Dictionary terms, names on screen
  2 transcribe  Whisper small on this Mac (stt.py), after the audio check (analysis.py)
  3 clean       fillers and stutters out; your own corrections applied ("at 5, actually 6" -> "at 6",
                "scratch that" drops what came before it); spoken punctuation ("comma", "new line");
                spoken addresses ("dev at the rate subham dot me" -> dev@subham.me, "google dot com")
  4 format      "first ... second ..." as a numbered list, capitals, the end mark the app wants:
                formal (Mail), casual (chats: no full stop at the end), code (terminals and editors: as
                said, nothing added) or plain
  5 dictionary  your corrections, in the app (DictionaryStore), before this runs; the app also learns a
                word you fix right after it was typed
  6 polish      Qwen rewrites for flow (Settings › Dictation › Clean up with Mind), thrown away unless
                it kept your words (`keeps_words`)
  7 snippets    "insert my address", in the app, then typed
  8 command     text selected + "make this more formal": Qwen rewrites the selection instead

Every layer here is a plain function on text, so each one is tested on its own.
"""

from __future__ import annotations

import re

# MARK: 1 prompt

# Whisper's prompt sets the spelling and the script it writes in: a sentence in the style you speak
STYLE = {
    "en-IN": "Okay, so I'll send the report to Priya by Friday, and then we'll book the cab to Bengaluru. "
             "Can you check Swiggy, Zomato and my UPI payments?",
    "hinglish": "Haan, main kal office aa raha hoon. Meeting ke baad call kar dena, theek hai? "
                "Mujhe report bhejni hai, so please check kar lo.",
    "hi": "हाँ, मैं कल ऑफिस आ रहा हूँ। मीटिंग के बाद कॉल कर देना, ठीक है?",
}
PROMPT_TERMS = 40


def prompt(language: str | None, terms: list[str], context: str | None = None) -> str | None:
    """Style sentence, then the words to spell as written (yours first, then names on screen)."""
    lang = (language or "").lower()
    style = STYLE.get("en-IN" if lang == "en-in" else lang if lang == "hinglish" else lang.split("-")[0], "")
    seen: set[str] = set()
    words = []
    for t in [*terms, *(context or "").split("\n")]:
        t = t.strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            words.append(t)
    return " ".join(x for x in (style, ", ".join(words[:PROMPT_TERMS])) if x) or None


# MARK: 3 clean

FILLERS = r"(?:um+|uh+|uhm+|erm*|ah+|hmm+|mhm)"
NUMBER_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
                "hundred thousand half noon midnight").split()
UNITS = {"am", "pm", "a.m.", "p.m.", "o'clock", "minutes", "minute", "mins", "hours", "hour", "hrs", "seconds",
         "percent", "%", "days", "weeks", "rupees", "dollars", "bucks", "k", "lakh", "crore"}
DAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "today", "tomorrow",
        "tonight", "yesterday"}
SCRATCH = re.compile(r"(?i)[,;]?\s*\b(?:scratch that|delete that|strike that|forget that|never ?mind that)\b[.,!]?")
# a self-correction cue after a comma or a dash. "fix" cues always replace what came before them; "soft" ones
# ("actually", "I mean", "sorry") only when what follows clearly takes the place of something just said
_CUE = re.compile(r"(?i)(?:,|\s[—–-])\s*(?:(?P<fix>(?:no,?\s+)?wait,?\s+(?:no,?\s+)?|no,\s+|make (?:that|it)\s+|"
                  r"or rather,?\s+|correction,?\s+)|(?P<soft>(?:oh,?\s+)?(?:actually|i mean|sorry),?\s+))")
SENTENCE_END = re.compile(r"[.!?\n]")
SPOKEN = [
    (r"new paragraph", "\n\n"), (r"new line|next line", "\n"),
    (r"question mark", "?"), (r"exclamation (?:mark|point)", "!"), (r"full stop", "."),
    (r"semicolon", ";"), (r"colon", ":"), (r"comma", ","),
    (r"open (?:bracket|paren(?:thesis)?)", "("), (r"close (?:bracket|paren(?:thesis)?)", ")"),
    (r"open quote", "“"), (r"close quote|end quote|unquote", "”"),
]
TLDS = "com|org|net|io|in|co|me|dev|ai|app|edu|gov|uk|us|so|xyz|tech|info|biz|ly|gg|tv"
MAIL_HOSTS = "gmail|googlemail|yahoo|outlook|hotmail|icloud|me|live|proton|protonmail|rediffmail|zoho|aol"


def _strip_fillers(t: str) -> str:
    t = re.sub(rf"(?i)(?:^|(?<=[\s,.;!?]))(?:{FILLERS})[,.]?(?=\s|$)", "", t)
    t = re.sub(r"(?i)\b(\w+)-\1\b", r"\1", t)                        # "I-I think" -> "I think"
    return re.sub(r"(?i)\b(\w+)(?:\s+\1\b)+", r"\1", t)             # "the the" -> "the"


def _scratch(t: str) -> str:
    """"…, scratch that" removes the sentence it ends (or everything, if there's no earlier sentence)."""
    while m := SCRATCH.search(t):
        before = t[:m.start()]
        ends = list(SENTENCE_END.finditer(before.rstrip(" .!?")))
        keep = before[: ends[-1].end()] if ends else ""
        t = keep.rstrip() + (" " if keep.strip() else "") + t[m.end():].lstrip(" ,.")
    return t.strip()


def _is_number(w: str) -> bool:
    w = w.lower().strip(",.")
    return bool(re.fullmatch(r"\d+(?:[:.]\d+)?(?:am|pm|k|%)?", w)) or w in NUMBER_WORDS


def _correct_once(t: str) -> str | None:
    """Apply the first self-correction in `t`, or None when there isn't one to apply."""
    for m in _CUE.finditer(t):
        before, after = t[:m.start()], t[m.end():]
        cut = SENTENCE_END.search(after)
        fix, rest = (after[:cut.start()], after[cut.start():]) if cut else (after, "")
        fix_words = fix.split()
        head_end = max((e.end() for e in SENTENCE_END.finditer(before)), default=0)
        head, tail = before[:head_end], before[head_end:]
        words = tail.split()
        if not fix_words or not words or len(fix_words) > 8:
            continue
        first = fix_words[0].lower().strip(",.")
        lower = [w.lower().strip(",.") for w in words]
        if _is_number(first) and any(_is_number(w) for w in lower):
            i = max(k for k, w in enumerate(lower) if _is_number(w))
            j = i + 1
            unit = []
            while j < len(words) and lower[j] in UNITS:
                unit.append(words[j])
                j += 1
            said_unit = any(w.lower().strip(",.") in UNITS for w in fix_words)
            new = words[:i] + fix_words + ([] if said_unit else unit) + words[j:]
        elif first in DAYS and any(w in DAYS for w in lower):
            i = max(k for k, w in enumerate(lower) if w in DAYS)
            new = words[:i] + fix_words + words[i + 1:]
        elif first in lower and len(fix_words) >= 2:                # "to Rahul, I mean to Priya"
            i = len(lower) - 1 - lower[::-1].index(first)
            new = words[:i] + fix_words
        elif m.group("fix") and len(fix_words) <= 3:                # "lunch on Tuesday, no wait, Wednesday"
            new = words[:max(0, len(words) - len(fix_words))] + fix_words
        else:
            continue
        return (head + (" " if head and not head.endswith((" ", "\n")) else "") + " ".join(new) + rest).strip()
    return None


def _corrections(t: str) -> str:
    for _ in range(8):
        nxt = _correct_once(t)
        if nxt is None:
            break
        t = nxt
    return t


def _spoken_punctuation(t: str) -> str:
    for said, mark in SPOKEN:
        if mark in "\n\n":
            t = re.sub(rf"(?i)[,.]?\s*\b(?:{said})\b[,.]?\s*", mark, t)
        elif mark in "(“":
            t = re.sub(rf"(?i)\b(?:{said})\b\s*", mark, t)
        else:
            t = re.sub(rf"(?i)[,]?\s*\b(?:{said})\b(?=\s|$|[.,!?])", mark, t)
    t = re.sub(r"(?i)\s*\bperiod\s*$", ".", t)                     # "period" only at the very end
    t = re.sub(r"([,;!?])(?=[^\W\d_])", r"\1 ", t)                 # a space after a mark ("google.com" stays)
    t = re.sub(r"([,;:])\1+", r"\1", t)
    return t


def _addresses(t: str) -> str:
    """Spoken emails and web addresses written out."""
    t = re.sub(r"(?i)\s+at\s+the\s+rate\s+(?:of\s+)?", "@", t)
    t = re.sub(r"(?i)\b(\w[\w.+-]*)\s+at\s+(" + MAIL_HOSTS + r")\s+dot\s+", r"\1@\2 dot ", t)
    t = re.sub(r"(?i)\bw\s?w\s?w\s+dot\s+", "www.", t)
    for _ in range(4):
        t = re.sub(r"(?i)([\w@-]+)\s+dot\s+(" + TLDS + r")\b", r"\1.\2", t)
    t = re.sub(r"(?i)([\w-]+@[\w-]+)\s+dot\s+([\w-]+)", r"\1.\2", t)
    t = re.sub(r"(?i)\b([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", lambda m: m.group(1).lower(), t)
    return t


def clean(text: str) -> str:
    """Layer 3: what was said, minus the noise of saying it."""
    t = _addresses(text)                                            # before stutters: "w w w dot"
    t = _strip_fillers(t)
    t = _scratch(t)
    t = _corrections(t)
    t = _spoken_punctuation(t)
    t = re.sub(r"[ \t]+([,.;:!?])", r"\1", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r" *\n *", "\n", t)
    return t.strip(" ,")


# MARK: 4 format

STYLES = ("formal", "casual", "code", "plain")
APP_STYLE = {
    "formal": ("mail", "outlook", "spark", "airmail", "superhuman", "pages", "word", "docs", "notion", "linkedin"),
    "casual": ("slack", "whatsapp", "messages", "telegram", "discord", "signal", "messenger", "teams", "instagram",
               "twitter", "threads"),
    "code": ("terminal", "iterm", "iterm2", "warp", "ghostty", "kitty", "alacritty", "xcode", "code", "visual studio code",
             "cursor", "zed", "sublime text", "nova", "intellij idea", "pycharm", "webstorm", "android studio", "vim",
             "neovim", "emacs", "windsurf"),
}
QUESTION = {"what", "why", "how", "when", "where", "who", "which", "whose", "is", "are", "am", "can", "could",
            "do", "does", "did", "will", "would", "should", "shall", "may", "have", "has", "kya", "kab", "kahan",
            "kaise", "kyun", "kaun"}
_ORDINALS = r"(?:first(?:ly)?|second(?:ly)?|third(?:ly)?|fourth(?:ly)?|fifth(?:ly)?|sixth|seventh|next|then|" \
            r"and then|after that|finally|lastly|and finally|number (?:one|two|three|four|five|six))"
_ITEM = re.compile(rf"(?i)(?:^|(?<=[\s,.;:]))(?:{_ORDINALS})\b[,:]?\s+")


def style_for(app: str | None) -> str:
    a = (app or "").lower().strip()
    for style, names in APP_STYLE.items():
        if a in names:
            return style
    for style, names in APP_STYLE.items():                  # "Microsoft Outlook", "Slack (Beta)"
        if any(len(n) > 3 and re.search(rf"\b{re.escape(n)}\b", a) for n in names):
            return style
    return "plain"


def _list(t: str) -> str:
    """"Buy first milk, second eggs and third bread" -> a numbered list (needs "first" and "second")."""
    low = t.lower()
    if not (re.search(r"\b(?:first(?:ly)?|number one)\b", low) and re.search(r"\b(?:second(?:ly)?|number two)\b", low)):
        return t
    parts = _ITEM.split(t)
    head, items = parts[0], [p for p in parts[1:] if p.strip()]
    items = [re.sub(r"(?i)[\s,;.]*(?:\band\s*)?$", "", i.strip()).strip() for i in items]
    items = [i for i in items if i]
    if len(items) < 2:
        return t
    head = head.strip().rstrip(",;")
    if head and not head.endswith(":"):
        head = head.rstrip(".") + ":"
    lines = [f"{n}. {i[0].upper() + i[1:]}" for n, i in enumerate(items, 1)]
    return "\n".join(([head] if head else []) + lines)


def _capitals(t: str) -> str:
    t = re.sub(r"(?<![\w'])i(?=(?:'(?:m|d|ll|ve))?\b)(?![\w-])", "I", t)
    t = re.sub(r"(^|[.!?]\s+|\n\s*)([a-z])", lambda m: m.group(1) + m.group(2).upper(), t)
    return t


def _end_mark(t: str) -> str:
    if not t or not t[-1].isalnum():
        return t
    last = re.split(r"[.!?\n]\s*", t.strip())[-1]
    first = (last.split() or [""])[0].lower().strip(",")
    return t + ("?" if first in QUESTION else ".")


def format(text: str, style: str = "plain") -> str:      # noqa: A001 (the layer's name)
    """Layer 4: lists, capitals and the end mark the app wants."""
    t = text.strip()
    if not t:
        return ""
    if style == "code":
        return t                                              # as said: no capitals or full stops added
    t = _capitals(_list(t))
    if "\n" in t and re.search(r"^\d+\. ", t, re.M):
        return t                                              # a list ends with its last item
    t = _end_mark(t)
    if style == "casual" and t.endswith(".") and not t.endswith(".."):
        return t[:-1]                                         # a chat message has no full stop; a question keeps its mark
    return t


def tidy(text: str, style: str = "plain") -> str:
    """The plain pass, no model: layers 3 and 4."""
    return format(clean(text), style)


# MARK: 6 polish

MIN_WORDS = 4                 # shorter dictations get the plain pass only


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
    """Layer 6: Qwen's cleanup when it kept your words; the plain pass otherwise."""
    style = style_for(app)
    plain = tidy(text, style)
    if len(_words(text)) < MIN_WORDS or writer is None or style == "code":
        return plain
    user = f"<text>{clean(text)}</text>"
    if terms:
        user += "\nSpell these as written: " + ", ".join(terms[:40])
    if app:
        user += f"\nIt goes into {app}" + (f" ({style} style)." if style != "plain" else ".")
    g = await writer.generate("dictation", user, max_tokens=min(1200, len(_words(text)) * 2 + 60))
    cleaned = g.text.strip().strip('"').strip()
    return format(cleaned, style) if keeps_words(text, cleaned) else plain


async def run(text: str, app: str | None = None, terms: list[str] | None = None, writer=None,
              cleanup: str = "plain") -> str:
    """Layers 3, 4 and 6 for one dictation. cleanup: off (as heard), plain (no model), smart (with Qwen)."""
    if cleanup == "off":
        return text.strip()
    if cleanup == "smart":
        return await polish(writer, text, terms, app)
    return tidy(text, style_for(app))


# MARK: 8 command

COMMAND = re.compile(
    r"(?i)^\s*(?:(?:please|can you|could you|now)\s+)*(?:make (?:this|it|that)\b|rewrite\b|rephrase\b|reword\b|"
    r"shorten\b|summari[sz]e\b|translate\b|fix (?:the |my )?(?:grammar|spelling|typos|this|it)\b|"
    r"turn (?:this|it|that) into\b|change (?:this|it|that|the tone)\b|format (?:this|it) as\b|expand (?:on )?(?:this|it)\b|"
    r"simplify\b|proofread\b|clean (?:this|it) up\b|put (?:this|it) in(?:to)?\b|convert (?:this|it)\b)")
MAX_COMMAND_WORDS = 20


def is_command(text: str, selection: str | None) -> bool:
    """Text is selected and what you said is an instruction about it ("make this more formal")."""
    return bool((selection or "").strip()) and len(_words(text)) <= MAX_COMMAND_WORDS and bool(COMMAND.match(text))


async def command(writer, instruction: str, selection: str) -> str:
    """Layer 8: the selection rewritten the way you asked. Empty when there is no writer or it came back empty."""
    if writer is None:
        return ""
    user = f"<text>{selection}</text>\n{instruction.strip()}"
    g = await writer.generate("transform", user, max_tokens=min(1600, len(_words(selection)) * 3 + 80))
    return g.text.strip().strip('"').strip()
