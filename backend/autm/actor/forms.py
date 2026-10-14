"""Fill forms from the request itself: field type from its label and kind, typed values from the words.

No generation: if a value isn't in the request, it stays empty (the caller can ask the user,
or use text_need for genuinely new text such as a message box). Clef only double-checks
field/value pairings that are ambiguous (two fields of the same type, or a vague label).
"""

from __future__ import annotations

import re

from .. import prompts
from typing import Awaitable, Callable

# order matters: first match wins ("Last name" must not hit "name")
FIELD_TYPES = [
    ("password", r"pass(word|code)|\bpin\b"),
    ("email", r"e-?mail"), ("phone", r"phone|mobile|\btel\b|cell"),
    ("first", r"first|given|forename"), ("last", r"last|surname|family"),
    ("company", r"company|organi[sz]ation|employer|business"),
    ("address2", r"address\s*(line)?\s*2|apt|apartment|suite|unit"),
    ("street", r"street|address(\s*line)?\s*1?\b|\baddress\b"),
    ("city", r"\bcity\b|\btown\b|locality"), ("state", r"\bstate\b|province|region|county"),
    ("zip", r"\bzip\b|postal|post ?code"), ("country", r"country|nation"),
    ("url", r"website|\burl\b|homepage|link"), ("date", r"date|\bdob\b|birthday|born|\bwhen\b"),
    ("age", r"\bage\b"), ("number", r"number|quantity|qty|amount|how many|count"),
    ("name", r"\bname\b|full name|your name"),
    ("message", r"message|comment|note|description|bio|about|feedback|details|question"),
]
# field types whose content is writing, not a value: these go to text_need
WRITING = {"message"}
NEVER = {"password"}

COUNTRIES = ("United States", "United Kingdom", "USA", "UK", "Canada", "India", "Germany", "France", "Spain",
             "Italy", "Australia", "Japan", "China", "Brazil", "Mexico", "Netherlands", "Ireland", "Sweden",
             "Norway", "Denmark", "Switzerland", "Singapore", "New Zealand", "Portugal", "Poland")
US_STATES = ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|"
             "Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|"
             "Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|"
             "North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|"
             "South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming")
NOT_NAMES = " ".join(COUNTRIES) + " " + US_STATES.replace("|", " ") + " New York San Francisco Los Angeles Hong Kong"
STREET = re.compile(r"\b\d{1,6}\s+(?:[A-Z][\w.]*\s+){1,4}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|"
                    r"Drive|Dr|Way|Court|Ct|Place|Pl|Terrace|Close|Square|Sq)\b\.?")
DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|"
                  r"Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+"
                  r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4})\b")


def field_type(label: str, kind: str | None = None) -> str | None:
    if kind == "search":
        return None
    return next((t for t, p in FIELD_TYPES if re.search(p, label, re.I)), None)


def extract(request: str) -> dict[str, str]:
    v: dict[str, str] = {}
    if m := re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", request):
        v["email"] = m.group(0).rstrip(".,")
    if m := re.search(r"https?://\S+|\bwww\.\S+", request):
        v["url"] = m.group(0).rstrip(".,")
    if m := DATE.search(request):
        v["date"] = m.group(0)
    if m := STREET.search(request):
        v["street"] = m.group(0).rstrip(".")
    scrub = request
    for k in ("date", "street", "email", "url"):
        if k in v:
            scrub = scrub.replace(v[k], " ")
    if m := re.search(r"(?<![\w@])\+?\d[\d\s().-]{5,}\d", scrub):
        if not re.fullmatch(r"\d{5}(-\d{4})?", m.group(0).strip()):          # a bare zip isn't a phone
            v["phone"] = m.group(0).strip()
    if m := re.search(r"(?i:\bname(?: is)?|\bas|\bi'?m|\bcall me|\bthis is)\s+([A-Z][a-z]+)\s+([A-Z][a-z'-]+)",
                      request):
        v["first"], v["last"] = m.group(1), m.group(2)
        v["name"] = f"{m.group(1)} {m.group(2)}"
    if m := re.search(r"\b(?:works? (?:at|for)|employer is|company is)\s+(?:the\s+)?"
                      r"([A-Z][\w&.]*(?:\s+[A-Z][\w&.]*)*)", request):
        v["company"] = re.sub(r"\s+in$", "", m.group(1))
    if m := re.search(r"\b(?:from|live in|living in|based in|in)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s*[.,]?\s*$", request):
        v["city"] = m.group(1)
    if m := re.search(rf"\b({US_STATES})\b", request):
        v["state"] = m.group(1)
    if m := re.search(r"\b(" + "|".join(re.escape(c) for c in COUNTRIES) + r")\b", request):
        v["country"] = m.group(1)
    if m := re.search(r"\b(?:zip|postcode|postal code)(?: is)?\s+([A-Z0-9 -]{3,10})\b", request, re.I):
        v["zip"] = m.group(1).strip()
    elif m := re.search(r"\b\d{5}(?:-\d{4})?\b", scrub.replace(v.get("phone", "\0"), " ")):
        v["zip"] = m.group(0)
    if m := re.search(r"\b(?:i'?m|age(?: is)?|aged)\s+(\d{1,3})\b(?:\s+years)?", request, re.I):
        v["age"] = m.group(1)
    if m := re.search(r"\b(?:quantity|qty|amount|number)(?: is| of)?\s+(\d+(?:\.\d+)?)\b", request, re.I):
        v["number"] = m.group(1)
    if m := re.search(r"[\"“](.+?)[\"”]", request):
        v["message"] = m.group(1)
    if "first" not in v:
        # a bare "Ada Lovelace" that isn't part of anything already found (a street, a company, a place)
        rest = request
        for value in v.values():
            rest = rest.replace(value, " ")
        for x in re.finditer(r"(?<![\w.])([A-Z][a-z]+)\s+([A-Z][a-z'-]+)\b", rest):
            if not re.search(rf"\b{re.escape(x.group(0))}\b", NOT_NAMES):
                v["first"], v["last"], v["name"] = x.group(1), x.group(2), x.group(0)
                break
    return v


def plan(request: str, fields: dict[str, str], kinds: dict[str, str] | None = None) -> dict[str, str]:
    """{field_id: label} -> {field_id: value} for the fields the request gives a value for."""
    values = extract(request)
    out: dict[str, str] = {}
    used: set[str] = set()
    for fid, label in fields.items():
        t = field_type(label, (kinds or {}).get(fid))
        if t in NEVER or t is None:
            continue
        if t == "name" and "name" not in values and "first" in values:
            t = "first"
        if t in values and t not in used:
            out[fid] = values[t]
            used.add(t)                   # one value per type; a second "Name" field is ambiguous
    return out


def ambiguous(request: str, fields: dict[str, str], filled: dict[str, str],
              kinds: dict[str, str] | None = None) -> list[tuple[str, str, str]]:
    """(field_id, value_type, value) pairs worth a Clef yes/no: unfilled, non-secret, non-writing
    fields against values nothing has used yet."""
    values = extract(request)
    used = {v for v in filled.values()}
    spare = {t: v for t, v in values.items() if v not in used and t not in WRITING}
    pairs = []
    for fid, label in fields.items():
        if fid in filled:
            continue
        t = field_type(label, (kinds or {}).get(fid))
        if t in NEVER or t in WRITING:
            continue
        for vt, v in spare.items():
            pairs.append((fid, vt, v))
    return pairs[:12]


async def fill(request: str, fields: dict[str, str], kinds: dict[str, str] | None = None,
               yes_no: Callable[[dict, list[str]], Awaitable[list[float]]] | None = None,
               threshold: float = 0.6) -> dict[str, str]:
    """`plan`, then let Clef settle the ambiguous pairings (one batched call)."""
    out = plan(request, fields, kinds)
    if yes_no is None:
        return out
    pairs = ambiguous(request, fields, out, kinds)
    if not pairs:
        return out
    probs = await yes_no({"request": request},
                         [prompts.decider_form_pair(fields[fid], v) for fid, _, v in pairs])
    taken: set[str] = set(out.values())
    for (fid, _, v), p in sorted(zip(pairs, probs), key=lambda x: -x[1]):
        if p >= threshold and fid not in out and v not in taken:
            out[fid] = v
            taken.add(v)
    return out


def writing_fields(fields: dict[str, str], kinds: dict[str, str] | None = None) -> list[str]:
    """Fields whose content is prose (message, comments, bio): text_need writes them if asked."""
    return [fid for fid, label in fields.items() if field_type(label, (kinds or {}).get(fid)) in WRITING]
