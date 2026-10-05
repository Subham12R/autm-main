"""Adapters: which intent a request lands on, and that scripts only ever get quoted text."""

import pytest

from autm.agent import osa
from autm.agent.apps import ADAPTERS
from tests.test_loop import APPS, FakeControl, FakeGemma, FakeLaya, FakeSession, tree
from autm.agent.loop import AgentLoop


def intent_for(text: str, app: str | None = None):
    """Same order as AgentLoop._adapter_for: named or frontmost apps first, then Mac-wide ones."""
    scoped = [a for a in ADAPTERS if not a.always and (a.mentioned(text) or (app and app in a.bundle_ids))]
    for a in scoped + [a for a in ADAPTERS if a.always]:
        for i in a.intents:
            if i.named_only and not a.mentioned(text):
                continue
            if m := i.trigger(a.strip_mention(text.lower())):
                    return a.name, i.key, m
    return None


@pytest.mark.parametrize("text, app, intent, param", [
    ("play my liked songs from Spotify", None, ("Spotify", "liked"), None),
    ("pause spotify", None, ("Spotify", "pause"), None),
    ("next song", "com.spotify.client", ("Spotify", "next"), None),
    ("play blinding lights on spotify", None, ("Spotify", "search"), ("query", "blinding lights")),
    ("spotify volume to 30", None, ("Spotify", "volume"), None),
    ("play my favourite songs in apple music", None, ("Music", "favourites"), None),
    ("open github.com in safari", None, ("Safari", "open"), ("url", "github.com")),
    ("search for flights to tokyo in chrome", None, ("Google Chrome", "search"), ("query", "flights to tokyo")),
    ("new note saying buy milk", None, ("Notes", "new"), ("text", "buy milk")),
    ("set volume to 40", None, ("Mac", "volume"), None),
    ("increase volume", "com.spotify.client", ("Mac", "volume"), None),     # the Mac's, even with Spotify in front
    ("turn down the music a bit", None, ("Mac", "volume"), None),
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


# MARK: volume (the bug: "increase volume" turned it down)

@pytest.mark.parametrize("text, level, direction, step", [
    ("increase volume", None, 1, None),
    ("increase the volume", None, 1, None),
    ("raise the volume by 20", None, 1, 20),
    ("make it louder", None, 1, None),
    ("turn it up", None, 1, None),
    ("turn the volume down a bit", None, -1, 6),
    ("lower the volume, not louder", None, -1, None),
    ("turn down the music a lot", None, -1, 25),
    ("volume to 40%", 40, 0, None),
    ("set the volume to 40", 40, 0, None),
    ("volume 70", 70, 0, None),
    ("max volume", 100, 0, None),
])
def test_volume_wording(text, level, direction, step):
    from autm.agent.apps.base import parse_volume
    v = parse_volume(text)
    assert (v.level, v.direction, v.step) == (level, direction, step)


def _volume_ctx(task, answer=""):
    from autm.agent.apps.base import Ctx
    asked = []

    async def ask(q, options):
        asked.append(q)
        return answer

    async def nothing(*_):
        return True

    return Ctx(task=task, match=None, gemma=None, ask=ask, confirm=nothing, progress=nothing), asked


@pytest.mark.parametrize("task, start, expected", [
    ("increase volume", 50, 62), ("turn it down", 50, 38), ("volume up", 95, 100), ("raise it by 30", 10, 40),
])
async def test_mac_volume_moves_the_right_way(monkeypatch, task, start, expected):
    from autm.agent.apps import system
    scripts = []

    async def fake_run(script, language="AppleScript", timeout=10):
        scripts.append(script)
        return str(start) if script.startswith("output volume") else ""

    monkeypatch.setattr(osa, "run", fake_run)
    ctx, _ = _volume_ctx(task)
    assert await system.volume(ctx) == f"Volume {expected}%"
    assert scripts[-1].startswith(f"set volume output volume {expected}")


async def test_no_direction_asks_instead_of_turning_it_down(monkeypatch):
    from autm.agent.apps import system
    scripts = []

    async def fake_run(script, language="AppleScript", timeout=10):
        scripts.append(script)
        return "50" if script.startswith("output volume") else ""

    monkeypatch.setattr(osa, "run", fake_run)
    ctx, asked = _volume_ctx("change the volume", answer="louder")
    assert await system.volume(ctx) == "Volume 62%"
    assert asked == ["Louder or quieter?"]
    ctx, _ = _volume_ctx("change the volume", answer="")
    assert "left the volume" in await system.volume(ctx)
