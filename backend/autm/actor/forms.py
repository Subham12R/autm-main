"""Fill forms from the request itself: field type from its label, typed values from the words.

No generation: if a value isn't in the request, it stays empty (the caller can ask the user,
or use Gemma for genuinely new text).
"""

from __future__ import annotations

import re

FIELD_TYPES = [
    ("email", r"e-?mail"), ("phone", r"phone|mobile|tel\b"), ("first", r"first|given"),
    ("last", r"last|surname|family"), ("name", r"\bname\b"), ("company", r"company|organi[sz]ation|employer"),
    ("city", r"\bcity\b|\btown\b"), ("url", r"website|\burl\b"), ("zip", r"\bzip\b|postal|post ?code"),
]


def field_type(label: str) -> str | None:
    return next((t for t, p in FIELD_TYPES if re.search(p, label, re.I)), None)


def extract(request: str) -> dict[str, str]:
    v: dict[str, str] = {}
    if m := re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", request):
        v["email"] = m.group(0).rstrip(".,")
    if m := re.search(r"(?<![\w@])\+?\d[\d\s().-]{5,}\d", request):
        v["phone"] = m.group(0).strip()
    if m := re.search(r"https?://\S+|\bwww\.\S+", request):
        v["url"] = m.group(0).rstrip(".,")
    if m := re.search(r"(?:name(?: is)?|as|i'?m|call me)\s+([A-Z][a-z]+)\s+([A-Z][a-z]+)", request):
        v["first"], v["last"] = m.group(1), m.group(2)
        v["name"] = f"{m.group(1)} {m.group(2)}"
    if m := re.search(r"\b(?:works? (?:at|for)|employer is|company is)\s+(?:the\s+)?"
                      r"([A-Z][\w&.]*(?:\s+[A-Z][\w&.]*)*)", request):
        v["company"] = m.group(1)
    if m := re.search(r"\b(?:from|live in|based in|in)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s*[.,]?\s*$", request):
        v["city"] = m.group(1)
    if m := re.search(r"\b(?:zip|postcode|postal code)(?: is)?\s+([A-Z0-9 -]{3,10})\b", request, re.I):
        v["zip"] = m.group(1).strip()
    return v


def plan(request: str, fields: dict[str, str]) -> dict[str, str]:
    """{field_id: label} -> {field_id: value} for the fields the request gives a value for."""
    values = extract(request)
    out = {}
    for fid, label in fields.items():
        if (t := field_type(label)) and t in values:
            out[fid] = values[t]
    return out
