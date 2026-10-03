"""Shrink an Accessibility tree to what a model needs: things you can act on, plus labels.

`prune` flattens layout-only containers, drops invisible nodes, ranks what's left
(focused first, then interactive, then labelled) and caps the count. `render` turns the
result into one compact line per node for a prompt.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..protocol import AXNode

INTERACTIVE = frozenset({
    "AXButton", "AXTextField", "AXTextArea", "AXSearchField", "AXCheckBox", "AXRadioButton",
    "AXPopUpButton", "AXComboBox", "AXMenuButton", "AXMenuItem", "AXMenuBarItem", "AXLink",
    "AXTab", "AXTabGroup", "AXSlider", "AXIncrementor", "AXDisclosureTriangle", "AXCell",
    "AXRow", "AXOutline", "AXTable", "AXList", "AXSegmentedControl", "AXColorWell", "AXDateField",
})
TEXT = frozenset({"AXStaticText", "AXHeading", "AXImage"})
CONTAINERS = frozenset({
    "AXGroup", "AXScrollArea", "AXSplitGroup", "AXLayoutArea", "AXLayoutItem", "AXUnknown",
    "AXSplitter", "AXToolbar", "AXBrowser", "AXWebArea",
})


@dataclass(frozen=True)
class Item:
    """A kept node with its ancestry as context."""
    node: AXNode
    depth: int
    path: str  # e.g. "Untitled > Toolbar"

    @property
    def interactive(self) -> bool:
        return self.node.role in INTERACTIVE


def _visible(n: AXNode) -> bool:
    return len(n.frame) == 4 and n.frame[2] > 0 and n.frame[3] > 0


def _keep(n: AXNode) -> bool:
    if not _visible(n) and n.role != "AXWindow":
        return False
    if n.role in INTERACTIVE or n.role == "AXWindow":
        return True
    if n.role in TEXT:
        return bool(n.title or n.value)
    return bool(n.title) and n.role not in CONTAINERS


def flatten(nodes: list[AXNode], depth: int = 0, path: str = "") -> list[Item]:
    """Depth-first walk keeping meaningful nodes; untitled containers just pass their children up."""
    out: list[Item] = []
    for n in nodes:
        if _keep(n):
            out.append(Item(n, depth, path))
        label = n.title or (n.role.removeprefix("AX") if n.role not in CONTAINERS else "")
        child_path = f"{path} > {label}" if path and label else (label or path)
        out.extend(flatten(n.children, depth + 1, child_path))
    return out


def _score(item: Item) -> tuple:
    n = item.node
    return (
        not n.focused,              # focused element first
        not item.interactive,       # then things you can act on
        not (n.title or n.value),   # labelled before unlabelled
        not n.enabled,              # enabled before disabled
        item.depth,                 # shallower first (windows, toolbars)
    )


def prune(nodes: list[AXNode], max_nodes: int = 150) -> list[Item]:
    """Keep the most useful `max_nodes`, returned in original (reading) order."""
    items = flatten(nodes)
    if len(items) <= max_nodes:
        return items
    order = {id(it): i for i, it in enumerate(items)}
    best = sorted(items, key=_score)[:max_nodes]
    return sorted(best, key=lambda it: order[id(it)])


def render(items: list[Item]) -> str:
    """One line per node: [id] Role "label" = value @(x,y wxh) flags."""
    lines = []
    for it in items:
        n = it.node
        x, y, w, h = (round(v) for v in n.frame) if len(n.frame) == 4 else (0, 0, 0, 0)
        parts = [f"[{n.id}]", n.role.removeprefix("AX")]
        if n.title:
            parts.append(f'"{n.title}"')
        if n.value:
            parts.append(f"= {n.value[:80]!r}")
        parts.append(f"@({x},{y} {w}x{h})")
        if n.focused:
            parts.append("*focused*")
        if not n.enabled:
            parts.append("(disabled)")
        lines.append("  " * min(it.depth, 6) + " ".join(parts))
    return "\n".join(lines)


def find(items: list[Item], role: str | None = None, title: str | None = None) -> Item | None:
    """First kept node matching role and/or (case-insensitive) title."""
    for it in items:
        if role and it.node.role != role:
            continue
        if title and (it.node.title or "").lower() != title.lower():
            continue
        return it
    return None
