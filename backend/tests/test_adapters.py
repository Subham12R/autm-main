"""Adapters: which intent a request lands on, and that scripts only ever get quoted text."""

import pytest

from autm.agent import osa
from autm.agent.apps import ADAPTERS
from tests.test_loop import APPS, FakeControl, FakeGemma, FakeLaya, FakeSession, tree
from autm.agent.loop import AgentLoop


def intent_for(text: str, app: str | None = None):
    for a in ADAPTERS:
        if a.always or (app and app in a.bundle_ids) or a.mentioned(text):
            for i in a.intents:
                if m := i.trigger(a.strip_mention(text.lower())):
                    return a.name, i.key, m
    return None


@pytest.mark.parametrize("text, app, intent, param", [
    ("play my liked songs from Spotify", None, ("Spotify", "liked"), None),
    ("pause spotify", None, ("Spotify", "pause"), None),
    ("next song", "com.spotify.client", ("Spotify", "next"), None),
    ("play blinding lights on spotify", None, ("Spotify", "search"), ("query", "blinding lights")),
    ("spotify volume to 30", None, ("Spotify", "volume"), ("level", "30")),
    ("play my favourite songs in apple music", None, ("Music", "favourites"), None),
    ("open github.com in safari", None, ("Safari", "open"), ("url", "github.com")),
    ("search for flights to tokyo in chrome", None, ("Google Chrome", "search"), ("query", "flights to tokyo")),
    ("new note saying buy milk", None, ("Notes", "new"), ("text", "buy milk")),
    ("set volume to 40", None, ("Mac", "volume"), ("level", "40")),
    ("turn on dark mode", None, ("Mac", "dark_mode"), None),
])
def test_triggers(text, app, intent, param):
    found = intent_for(text, app)
    assert found and found[:2] == intent
    if param:
        assert found[2].group(param[0]).strip() == param[1]


def test_generic_play_is_not_a_search():
    found = intent_for("play a song on spotify")
    assert found is None or found[1] != "search"


def test_applescript_quoting_cannot_break_out():
    q = osa.quote('x" & do shell script "rm -rf ~" & "')
    assert q.startswith('"') and q.endswith('"')
    assert q.count('"') - q.count('\\"') == 2          # only the outer quotes are live


async def test_loop_runs_spotify_adapter_without_clicking(monkeypatch):
    scripts = []

    async def fake_run(script, language="AppleScript", timeout=10):
        scripts.append(script)
        return ""

    monkeypatch.setattr(osa, "run", fake_run)
    s, c = FakeSession(), FakeControl([tree()])
    laya = FakeLaya()
    laya.route = None                                  # adapters come before Laya routing
    await AgentLoop(s, laya, FakeGemma(), APPS, control=c).run("play my liked songs from Spotify")
    assert scripts == ['tell application "Spotify" to play track "spotify:collection:tracks"']
    assert c.calls == [] and s.finished().ok and s.finished().summary == "Playing your Liked Songs"


async def test_automation_not_allowed_explains_what_to_do(monkeypatch):
    async def denied(script, language="AppleScript", timeout=10):
        raise osa.OsaError("Not authorized to send Apple events to Spotify. (-1743)", not_allowed=True)

    monkeypatch.setattr(osa, "run", denied)
    s = FakeSession()
    await AgentLoop(s, FakeLaya(), FakeGemma(), APPS, control=FakeControl([tree()])).run("pause spotify")
    assert "Automation" in s.finished().summary and not s.finished().ok


async def test_dictation_guard_ignores_long_non_instructions():
    class GuardLaya(FakeLaya):
        async def check(self, state, statement):
            return 0.2

    s, c = FakeSession(), FakeControl([tree()])
    text = "so what I was saying is that it should keep listening when it asks for approval and not make me repeat myself"
    await AgentLoop(s, GuardLaya(), FakeGemma(), APPS, control=c).run(text, source="voice")
    assert "conversation" in s.finished().summary and c.calls == []
