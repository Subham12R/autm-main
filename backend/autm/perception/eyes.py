"""What Autm sees: on-device OCR of the front window (Swift's `screen_text`) as elements.

When an app's accessibility tree doesn't expose something (web content, Electron apps, canvases,
images of text), the text that's visibly on screen still is. Each recognised line becomes an
Element the matcher and Laya can choose like any other; its id carries the screen point to click.
Choices among them go to the decision log like any other, so Laya learns from them too.
"""

from __future__ import annotations

import re

from ..actor.matcher import Element
from ..protocol import ScreenText

MIN_CONFIDENCE = 0.3
SEEN = "seen on screen"


def elements(st: ScreenText, limit: int = 120) -> list[Element]:
    """Readable lines as `text` elements, top to bottom; id = "ocr:<x>,<y>" (the line's center)."""
    out: list[Element] = []
    seen: set[str] = set()
    for it in sorted(st.items, key=lambda i: (round(i.y / 8), i.x)):
        label = re.sub(r"\s+", " ", it.text).strip()
        if len(label) < 2 or (it.confidence or 1) < MIN_CONFIDENCE:
            continue
        key = f"{label.lower()}@{round(it.y / 20)}"
        if key in seen:
            continue
        seen.add(key)
        cx, cy = it.x + it.w / 2, it.y + it.h / 2
        out.append(Element(id=f"ocr:{cx:.0f},{cy:.0f}", kind="text", label=label[:80], context=SEEN, role="OCR"))
        if len(out) >= limit:
            break
    return out


def point(e: Element) -> tuple[float, float] | None:
    """Screen point to click for a seen element, else None (it's an accessibility element)."""
    if not e.id.startswith("ocr:"):
        return None
    x, y = e.id[4:].split(",")
    return float(x), float(y)


def as_text(st: ScreenText, limit: int = 2500) -> str:
    """The screen's text in reading order, for Gemma (wrapped as untrusted data by the caller)."""
    lines = [re.sub(r"\s+", " ", it.text).strip() for it in sorted(st.items, key=lambda i: (round(i.y / 8), i.x))]
    return "\n".join(ln for ln in lines if ln)[:limit]


def thin(els: list[Element]) -> bool:
    """The accessibility tree shows too little to work with (web views, Electron, canvases)."""
    labeled = [e for e in els if e.label and e.kind != "menuitem"]
    return len(labeled) < 8
