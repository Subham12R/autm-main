"""Snapshot fixtures for the matcher tests and the actor benchmark (`python -m autm.actor.bench`).

Built-in fixtures model Mail, Finder, System Settings and a web sign-up form the way the
semantic snapshot (AXTree.swift) reports them: label, context, kind, state. Real snapshots
captured on your Mac (AUTM_CAPTURE=1 saves every observed tree) can be added as JSON:

    {"name": "...", "tree": <Tree json>, "cases": [{"request": "...", "expect": ["Label", ...]}]}

in `<AUTM_DATA_DIR>/fixtures/*.json`. `expect` lists the label used at each planned step;
"Label @ Context" pins the context too.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..protocol import AXNode, Tree

ROLE = {"button": "AXButton", "row": "AXRow", "field": "AXTextField", "area": "AXTextArea", "search": "AXSearchField",
        "checkbox": "AXCheckBox", "tab": "AXRadioButton", "popup": "AXPopUpButton", "menuitem": "AXMenuItem",
        "link": "AXLink", "text": "AXStaticText", "radio": "AXRadioButton", "cell": "AXCell", "slider": "AXSlider"}


@dataclass
class Case:
    request: str
    expect: list[str]                  # one per planned step: "Label" or "Label @ Context"


@dataclass
class Fixture:
    name: str
    tree: Tree
    cases: list[Case] = field(default_factory=list)


def _tree(app: str, title: str, spec: list[tuple]) -> Tree:
    kids = []
    for i, item in enumerate(spec):
        kind, label, context, *rest = item
        extra = rest[0] if rest else {}
        role = extra.pop("role", None) or ROLE[kind]
        k = "tab" if kind == "tab" else ("field" if kind == "area" else kind)
        frame = [0, 0, 0, 0] if kind == "menuitem" else [10, 10 + 22 * i, 120, 20]
        kids.append(AXNode(id=f"n{i + 1}", role=role, title=label, label=label, context=context, kind=k,
                           frame=frame, enabled=extra.pop("enabled", True), focused=extra.pop("focused", False),
                           children=[], **extra))
    return Tree(app=app, nodes=[AXNode(id="n0", role="AXWindow", title=title, frame=[0, 0, 1200, 800],
                                       enabled=True, focused=True, children=kids)])


def mail() -> Fixture:
    tb, side, lst, menu = "Toolbar", "Sidebar", "Message list", "Message"
    spec = [
        ("button", "Get Mail", tb), ("button", "New Message", tb), ("button", "Archive", tb), ("button", "Delete", tb),
        ("button", "Junk", tb), ("button", "Reply", tb), ("button", "Reply All", tb), ("button", "Forward", tb),
        ("button", "Flag", tb), ("button", "Mute", tb), ("search", "Search", tb),
        ("row", "Inbox", side), ("row", "Drafts", side), ("row", "Sent", side), ("row", "Junk", side),
        ("row", "Trash", side), ("row", "Archive", side),
        ("row", "Priya Shah — Q3 report draft", lst), ("row", "Sam Lee — Re: slides for Friday", lst),
        ("row", "GitHub — [autm] PR #12 merged", lst), ("row", "Mom — Sunday lunch?", lst),
        ("menuitem", "Mark as Unread", menu), ("menuitem", "Move to Junk", menu), ("menuitem", "Flag", menu),
        ("menuitem", "Print…", "File"),
    ]
    return Fixture("mail", _tree("com.apple.mail", "Inbox", spec), [
        Case("archive this email", ["Archive @ Toolbar"]),
        Case("archive the email from Sam", ["Sam Lee — Re: slides for Friday", "Archive @ Toolbar"]),
        Case("open the email from Priya", ["Priya Shah — Q3 report draft"]),
        Case("reply all", ["Reply All"]),
        Case("forward it", ["Forward"]),
        Case("show me the trash", ["Trash"]),
        Case("go to my drafts", ["Drafts"]),
        Case("check for new mail", ["Get Mail"]),
        Case("write a new email", ["New Message"]),
        Case("mark it as unread", ["Mark as Unread"]),
        Case("delete the email from GitHub", ["GitHub — [autm] PR #12 merged", "Delete"]),
        Case("print this email", ["Print…"]),
    ])


def finder() -> Fixture:
    tb, side = "Toolbar", "Sidebar"
    spec = [
        ("button", "Back", tb), ("button", "Forward", tb), ("radio", "as Icons", tb), ("radio", "as List", tb),
        ("radio", "as Columns", tb), ("radio", "as Gallery", tb), ("popup", "Group", tb), ("button", "Share", tb),
        ("button", "Edit Tags", tb), ("popup", "Action", tb), ("search", "Search", tb),
        ("row", "Recents", side), ("row", "Applications", side), ("row", "Desktop", side),
        ("row", "Documents", side), ("row", "Downloads", side), ("row", "iCloud Drive", side),
        ("row", "invoice-march.pdf", "Downloads"), ("row", "notes.txt", "Downloads"),
        ("row", "Screenshot 2026-09-30.png", "Downloads"),
        ("menuitem", "New Folder", "File"), ("menuitem", "Move to Trash", "File"),
        ("menuitem", "Show Hidden Files", "View"), ("menuitem", "Get Info", "File"),
    ]
    return Fixture("finder", _tree("com.apple.finder", "Downloads", spec), [
        Case("go to documents", ["Documents"]),
        Case("open my downloads", ["Downloads"]),
        Case("go back", ["Back"]),
        Case("show as list", ["as List"]),
        Case("switch to column view", ["as Columns"]),
        Case("make a new folder", ["New Folder"]),
        Case("open the file called notes", ["notes.txt"]),
        Case("share the file called invoice", ["invoice-march.pdf", "Share"]),
        Case("get info", ["Get Info"]),
    ])


def settings() -> Fixture:
    side, pane = "Sidebar", "Appearance"
    spec = [
        ("search", "Search", side),
        ("row", "Wi‑Fi", side), ("row", "Bluetooth", side), ("row", "Network", side),
        ("row", "Notifications", side), ("row", "Sound", side), ("row", "Focus", side),
        ("row", "General", side), ("row", "Appearance", side), ("row", "Accessibility", side),
        ("row", "Displays", side), ("row", "Wallpaper", side), ("row", "Battery", side),
        ("radio", "Light", pane), ("radio", "Dark", pane), ("radio", "Auto", pane),
        ("popup", "Accent colour", pane), ("popup", "Highlight colour", pane),
        ("popup", "Sidebar icon size", pane),
        ("checkbox", "Allow wallpaper tinting in windows", pane, {"checked": True}),
        ("popup", "Show scroll bars", pane),
        ("radio", "Jump to the next page", pane), ("radio", "Jump to the spot that's clicked", pane),
    ]
    return Fixture("settings", _tree("com.apple.systempreferences", "Appearance", spec), [
        Case("open bluetooth settings", ["Bluetooth"]),
        Case("go to displays", ["Displays"]),
        Case("switch to dark mode", ["Dark"]),
        Case("use the light appearance", ["Light"]),
        Case("change the accent colour", ["Accent colour"]),
        Case("turn off wallpaper tinting", ["Allow wallpaper tinting in windows"]),
        Case("open notification settings", ["Notifications"]),
        Case("show battery", ["Battery"]),
    ])


def webform() -> Fixture:
    page = "Page: Create your account"
    spec = [
        ("link", "Sign in", page), ("text", "Create your account", page),
        ("field", "First name", page), ("field", "Last name", page), ("field", "Email address", page),
        ("field", "Phone number", page), ("field", "Company", page), ("field", "City", page),
        ("field", "Password", page, {"role": "AXTextField"}), ("field", "Confirm password", page),
        ("checkbox", "I agree to the Terms of Service", page, {"checked": False}),
        ("checkbox", "Send me product updates", page, {"checked": False}),
        ("button", "Create account", page), ("button", "Cancel", page), ("link", "Privacy policy", page),
    ]
    return Fixture("webform", _tree("com.google.Chrome", "Create your account", spec), [
        Case("put the cursor in the email field", ["Email address"]),
        Case("agree to the terms", ["I agree to the Terms of Service"]),
        Case("tick the box for product updates", ["Send me product updates"]),
        Case("click create account", ["Create account"]),
        Case("open the privacy policy", ["Privacy policy"]),
        Case("type 'Acme' in the company field", ["Company"]),
        Case("go to sign in", ["Sign in"]),
    ])


def builtin() -> list[Fixture]:
    return [mail(), finder(), settings(), webform()]


def load_dir(folder: Path) -> list[Fixture]:
    out = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        d = json.loads(path.read_text())
        out.append(Fixture(d.get("name", path.stem), Tree.model_validate(d["tree"]),
                           [Case(c["request"], list(c["expect"])) for c in d.get("cases", [])]))
    return out
