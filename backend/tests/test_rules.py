import pytest

from autm.agent.rules import AppIndex, clean, hint, is_risky_label, match, parse_combo

APPS = AppIndex({"safari": "com.apple.Safari", "textedit": "com.apple.TextEdit", "notes": "com.apple.Notes",
                 "visual studio code": "com.microsoft.VSCode"})


@pytest.mark.parametrize("text, bundle", [
    ("open Safari", "com.apple.Safari"),
    ("Hey Autm, please launch the notes app", "com.apple.Notes"),
    ("switch to TextEdit.", "com.apple.TextEdit"),
    ("open visual", "com.microsoft.VSCode"),          # unambiguous prefix
])
def test_open_app(text, bundle):
    m = match(text, APPS)
    assert m and m.skill == "open_app" and m.args["bundle_id"] == bundle


def test_open_unknown_app_falls_through():
    assert match("open the pod bay doors", APPS) is None


@pytest.mark.parametrize("text, combo", [
    ("press command t", "cmd+t"),
    ("hit cmd+shift+N", "cmd+shift+n"),
    ("press ⌘⇧T", "cmd+shift+t"),
    ("press return", "return"),
    ("press page down", "pagedown"),
])
def test_key_combos(text, combo):
    m = match(text, APPS)
    assert m and m.skill == "key" and m.args["combo"] == combo


def test_bad_combo_is_not_a_rule():
    assert parse_combo("command banana") is None


def test_type_literal_vs_compose():
    assert match('type "Hello, world"', APPS).args["text"] == "Hello, world"
    assert match("type hello world", APPS).args["text"] == "hello world"
    assert match("type a reply saying I'm late", APPS) is None      # composing, not literal


def test_clean_strips_wake_word_and_politeness():
    assert clean("Hey Autm, could you please open Safari") == "open Safari"


def test_hints_and_risk_words():
    assert hint("how big is my downloads folder") == "terminal"
    assert hint("write a thank you note to Sam") == "compose_text"
    assert is_risky_label('button "Send"') and is_risky_label('button "Move to Trash and Delete"')
    assert not is_risky_label('button "Sender details"')


@pytest.mark.parametrize("text, app", [
    ("close my browser", "dia"), ("quit the browser", "dia"), ("close Safari and all its tabs", "safari"),
    ("close safari", "safari"), ("Close this tab", None), ("close notes", None), ("close the youtube tab", None),
])
def test_closing_a_browser_quits_it(text, app, monkeypatch):
    from autm.agent import rules as r
    monkeypatch.setattr(r, "default_browser", lambda: "company.thebrowser.dia")
    apps = AppIndex({"safari": "com.apple.Safari", "dia": "company.thebrowser.dia", "notes": "com.apple.Notes"})
    m = r.quit_browser(text, apps)
    assert (m.args["name"] if m else None) == app and (m is None or m.skill == "quit_app")
