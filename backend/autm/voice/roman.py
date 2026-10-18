"""Devanagari in Roman letters, the way people type Hinglish ("मैं कल आऊँगा" -> "main kal aaunga").

For Hinglish dictation: Whisper usually follows its Roman-script prompt, but a pass sometimes comes
back in Devanagari. This is a plain, readable romanization (no diacritics), with the final schwa
dropped as speech does ("कल" is "kal", not "kala"). English words written in Devanagari come out
sounding right ("मीटिंग" -> "meeting", "कॉल" -> "kol") but not always spelled right; Dictionary
corrections run after.
"""

from __future__ import annotations

import re

_VOWELS = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai",
           "ओ": "o", "औ": "au", "ऑ": "o", "ॲ": "e"}
_SIGNS = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o",
          "ौ": "au", "ॉ": "o", "ॅ": "e"}
_CONSONANTS = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh",
               "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d",
               "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r",
               "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ळ": "l",
               "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "ड़": "d", "ढ़": "rh", "फ़": "f", "य़": "y"}
_NUKTA, _VIRAMA = "़", "्"
_NASAL = {"ं": "n", "ँ": "n", "ः": "h"}
_DIGITS = {chr(0x0966 + i): str(i) for i in range(10)}
_PUNCT = {"।": ".", "॥": "."}
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def _word(w: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(w):
        ch = w[i]
        if i + 1 < len(w) and w[i + 1] == _NUKTA and ch + _NUKTA in _CONSONANTS:
            ch, i = ch + _NUKTA, i + 1
        if ch in _CONSONANTS:
            out.append(_CONSONANTS[ch])
            nxt = w[i + 1] if i + 1 < len(w) else ""
            if nxt in _SIGNS:
                out.append(_SIGNS[nxt])
                i += 1
            elif nxt == _VIRAMA:
                i += 1
            elif nxt and (nxt in _CONSONANTS or nxt in _NASAL or (i + 2 < len(w) and w[i + 2] == _NUKTA)):
                out.append("a")                       # inherent vowel between consonants ("kal" + "am")
            # the last consonant keeps no vowel: "कल" -> "kal"
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
        elif ch in _NASAL:
            out.append(_NASAL[ch])
        elif ch in _DIGITS:
            out.append(_DIGITS[ch])
        elif ch in _PUNCT:
            out.append(_PUNCT[ch])
        elif ch != _NUKTA:
            out.append(ch)
        i += 1
    s = "".join(out)
    return re.sub(r"(?<=\w)aa$", "a", s) if len(s) > 3 else s     # "denaa" is typed "dena", "kyaa" "kya"


def romanize(text: str) -> str:
    """Only words with Devanagari change; English words, numbers and punctuation stay as they are."""
    if not _DEVANAGARI.search(text):
        return text
    out = re.sub(r"[ऀ-ॿ]+", lambda m: _word(m.group(0)), text)
    out = re.sub(r"\s+([.,!?])", r"\1", out)
    if _DEVANAGARI.match(text.lstrip()):                  # a sentence that started in Hindi starts with a capital
        out = out[:1].upper() + out[1:]
    return out
