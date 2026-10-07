"""Turn a semantic AX snapshot into the flat list of `Element`s the actor ranks.

Swift fills `label`, `context`, `kind`, state, `actions` and `identifier` on each node
(AXTree.swift). Older trees, or nodes where the app gave nothing, fall back to what we can
derive here: kind from the role, context from the ancestor path, a row's label from the text
inside it.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from ..actor.matcher import Element
from ..protocol import AXNode, Tree

ROLE_KIND = {
    "AXButton": "button", "AXMenuButton": "button", "AXDisclosureTriangle": "button", "AXIncrementor": "button",
    "AXTextField": "field", "AXTextArea": "field", "AXComboBox": "field", "AXDateField": "field",
    "AXSearchField": "search", "AXRow": "row", "AXOutlineRow": "row", "AXCell": "cell", "AXTab": "tab",
    "AXRadioButton": "radio", "AXMenuItem": "menuitem", "AXMenuBarItem": "menuitem", "AXCheckBox": "checkbox",
    "AXPopUpButton": "popup", "AXLink": "link", "AXSlider": "slider", "AXStaticText": "text", "AXHeading": "text",
    "AXDockItem": "button",
}
ACTIONABLE = frozenset({"button", "field", "search", "row", "cell", "tab", "radio", "menuitem", "checkbox",
                        "popup", "link", "slider"})
CRUMB_ROLES = {"AXToolbar": "Toolbar", "AXSheet": "Sheet", "AXPopover": "Popover", "AXWebArea": "Page"}
TEXTY = frozenset({"AXStaticText", "AXHeading", "AXTextField", "AXTextArea"})


def kind_of(node: AXNode) -> str:
    return node.kind or ROLE_KIND.get(node.role, "group")


def _crumb(node: AXNode) -> str | None:
    if node.role == "AXWindow":
        return node.title
    if node.role in CRUMB_ROLES:
        base = CRUMB_ROLES[node.role]
        return f"{base}: {node.title}" if node.title and base in ("Sheet", "Popover") else base
    if node.role in ("AXGroup", "AXScrollArea", "AXTable", "AXOutline", "AXList", "AXTabGroup") and node.title:
        return node.title[:40]
    return None


def _inner_text(node: AXNode, limit: int = 3) -> str:
    """A row's or cell's label from the text inside it: 'Sam Lee — Re: slides'."""
    parts: list[str] = []

    def walk(n: AXNode) -> None:
        for c in n.children:
            if len(parts) >= limit:
                return
            text = (c.value or c.title or "").strip() if c.role in TEXTY else ""
            if text and text not in parts:
                parts.append(text[:60])
            walk(c)

    walk(node)
    return " — ".join(parts)


# Bidi marks and zero-width characters some apps put in labels (WhatsApp: "\u200eCompose message").
# Invisible, but they break exact label matching, so they never leave the snapshot.
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")


def clean_label(s: str | None) -> str:
    return _INVISIBLE.sub("", s).strip() if s else ""


def _visible(node: AXNode, kind: str) -> bool:
    if kind == "menuitem":
        return True                      # menu items are listed while the menu is closed (zero frame)
    return len(node.frame) == 4 and node.frame[2] > 0 and node.frame[3] > 0


def elements(tree: Tree | list[AXNode], include_text: bool = False, include_disabled: bool = False) -> list[Element]:
    """Every actionable (and optionally text) node, in reading order, with label and context."""
    nodes = tree.nodes if isinstance(tree, Tree) else tree
    out: list[Element] = []

    def walk(ns: list[AXNode], path: tuple[str, ...]) -> None:
        for n in ns:
            kind = kind_of(n)
            wanted = kind in ACTIONABLE or (include_text and kind == "text")
            if wanted and _visible(n, kind) and (n.enabled or include_disabled):
                label = n.label or n.title or ""
                if kind in ("row", "cell") and not label:
                    label = _inner_text(n)
                if kind in ("field", "search") and not label:
                    label = n.value[:40] if n.value else ""
                context = n.context if n.context is not None else " › ".join(path[-3:])
                out.append(Element(
                    id=n.id, kind=kind, label=clean_label(label), context=clean_label(context), role=n.role, value=n.value,
                    identifier=n.identifier, actions=tuple(n.actions or ()), enabled=n.enabled, focused=n.focused,
                    checked=n.checked, selected=n.selected, shortcut=n.shortcut,
                ))
            crumb = _crumb(n)
            walk(n.children, path + (crumb,) if crumb else path)

    walk(nodes, ())
    return out


def signature(els: list[Element]) -> tuple:
    """What changed between two snapshots (ids differ every response, so compare content)."""
    return tuple((e.kind, e.label, e.context, e.value, e.checked, e.selected, e.focused) for e in els)


def diff(before: list[Element], after: list[Element]) -> dict[str, list[Element]]:
    """Added / removed elements by content; enough to tell whether a step did something."""
    key = lambda e: (e.kind, e.label, e.context)          # noqa: E731
    b, a = {key(e): e for e in before}, {key(e): e for e in after}
    changed = [e for k, e in a.items() if k in b and (b[k].value, b[k].checked, b[k].selected, b[k].focused)
               != (e.value, e.checked, e.selected, e.focused)]
    return {"added": [e for k, e in a.items() if k not in b], "removed": [e for k, e in b.items() if k not in a],
            "changed": changed}


def capture(tree: Tree, folder: Path) -> Path | None:
    """Save a tree as a fixture skeleton (add `cases` by hand). Never fails the task."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{tree.app}-{time.strftime('%Y%m%d-%H%M%S')}-{int(time.time() * 1000) % 1000:03d}.json"
        path.write_text('{"name": "%s", "cases": [], "tree": %s}\n' % (tree.app, tree.model_dump_json(exclude_none=True)))
        return path
    except OSError:
        return None
