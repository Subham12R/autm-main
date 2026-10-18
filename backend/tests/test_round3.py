"""Round 3 (v5 test session, 2026-10-06): browser tabs by site, video in a tab that isn't in front,
YouTube requests kept away from Spotify, clock, trash, tiling, routines, quitting Dia."""

import pytest

from autm.agent import osa, rules
from autm.agent.apps.notes import NOTES
from autm.agent.apps.spotify import SPOTIFY
from autm.agent.apps.system import SYSTEM
from autm.agent.loop import _ADDRESSED
from autm.learn import teach
from autm.tools import select
from autm.tools.domains import browser
from tests.test_app_control import FakeControl, FakeSession, Tree, run_loop, scripts  # noqa: F401


@pytest.mark.parametrize("said, tool", [
    ("close youtube", "browser.close_site_tab"),
    ("Can you quit the YouTube tab in the active browser", "browser.close_site_tab"),
    ("can you close the current tab that I have", "browser.close_current_tab"),
    ("open a private window in my browser", "browser.private_window"),
    ("Uh, open uh, incognito mode, my browser", "browser.private_window"),
    ("Can you scroll down in YouTube?", "browser.scroll"),
    ("Mute the browser.", "media.video_mute"),
    ("Uh, the YouTube is muted", "media.video_mute"),
    ("Can you stop the YouTube music now?", "media.pause"),
    ("what's the time", "mac.clock"),
    ("what's today's date", "mac.clock"),
    ("clear my trash can", "finder.empty_trash"),
    ("empty my recycle bin", "finder.empty_trash"),
    ("Can you, uh, make my terminal session to be half my screen", "window.tile"),
    ("Uh, can you make my split layout in the screen", "window.tile"),
    ("Can you tell me my last notification", "notch.show_notices"),
    ("Uh, can you check my repose", "web.github"),
    ("Can you open my get up and check the PRs", "web.github"),
    ("play a fitness video of Shivam", "youtube.search"),
    ("Uh, in the YouTube, play a YouTube video for C Bum", "youtube.search"),
])
def test_round3_phrases(said, tool):
    said = rules.clean(said)
    pick = select.by_rule(said) or select.by_rule(browser.scoped(said)[0])
    assert pick and pick.tool.name == tool


@pytest.mark.parametrize("said", ["close calendar", "close Dia", "close my browser", "like this song"])
def test_apps_and_songs_stay_apps_and_songs(said):
    pick = select.by_rule(rules.clean(said))
    assert pick is None or not pick.tool.name.startswith("browser.")


def test_youtube_requests_never_go_to_spotify():
    for said in ["in YouTube, play the second video", "play the first YouTube shots in the YouTube that you have opened",
                 "In the browser, play the 2nd video", "play a YouTube video for C Bum"]:
        assert not SPOTIFY.claimed(said)
        assert not any(i.key == "search" and i.trigger(said) for i in SPOTIFY.intents), said
    assert SPOTIFY.claimed("play arijit singh")


def test_where_it_happens_is_scoped_out():
    assert browser.scoped("in YouTube, play the second video") == ("play the second video", True)
    assert browser.scoped("In the YouTube tab that you have opened in Dia, play the 2nd video") == ("play the 2nd video", True)
    assert browser.scoped("play the first song") == ("play the first song", False)


def test_mute_my_sound_is_the_mac():
    assert any(i.key == "mute" and i.trigger("mute my sound") for i in SYSTEM.intents)


def test_named_note_and_the_conversation_guard():
    said = "In the notes app, create a new note and name it computer programming"
    assert _ADDRESSED.search(said)
    m = next(i.trigger(said) for i in NOTES.intents if i.trigger(said))
    assert m.group("text") == "computer programming"


def test_spoken_routine_is_parsed():
    said = rules.clean("create a workflow that when I say start dev, uh, you will open cursor, my terminal, "
                       "and Spotify, and play music on Spotify")
    assert teach.routine(said) == ("start dev", "open cursor, my terminal, and Spotify, and play music on Spotify")
    assert teach.routine("when I say \"good night\" lock the screen and pause the music") == \
        ("good night", "lock the screen and pause the music")
    assert teach.routine("open spotify") is None


async def test_routine_is_saved_and_runs_as_a_chain(scripts):
    s = FakeSession()
    loop = run_loop(s, FakeControl([Tree(app="com.apple.Safari", nodes=[])] * 8))
    await loop.run("when I say good night, open spotify and set the volume to 20")
    assert s.finished().ok and "good night" in s.finished().summary
    wf = loop.skills.match("good night")[0]
    assert [st.say for st in wf.steps] == ["open spotify", "set the volume to 20"]
    s2 = FakeSession()
    loop2 = run_loop(s2, FakeControl([Tree(app="com.apple.Safari", nodes=[])] * 8))
    await loop2.run("good night")
    assert s2.finished().ok, s2.finished().summary


async def test_quitting_a_browser_that_refuses_the_apple_event(scripts, monkeypatch):
    """Dia answers an AppleScript quit with -128 "User cancelled"; a browser keeps its tabs, so it's ended."""
    killed = []

    async def fake_run(script, language="AppleScript", timeout=10):
        scripts.append(script)
        if "is running" in script:
            return "true"
        if script.endswith("to quit"):
            raise osa.OsaError("execution error: Dia got an error: User cancelled. (-128)")
        if "System Events" in script:                        # needs a permission Autm may not have (-1743)
            raise osa.OsaError("Not authorized to send Apple events to System Events. (-1743)", not_allowed=True)
        return ""

    async def pid_of(bundle_id):
        return 4242 if bundle_id == "company.thebrowser.dia" else None
    monkeypatch.setattr(osa, "run", fake_run)
    monkeypatch.setattr("autm.agent.loop._pid_of", pid_of)
    monkeypatch.setattr("autm.agent.loop.os.kill", lambda pid, sig: killed.append(pid))
    from tests.test_app_control import APPS
    APPS.apps["dia"] = "company.thebrowser.dia"
    s = FakeSession()
    await run_loop(s, FakeControl([Tree(app="com.apple.Safari", nodes=[])])).run("close Dia")
    assert s.finished().ok and s.finished().summary == "Closed Dia" and killed == [4242]


async def test_a_mute_request_never_kills_an_app(scripts, monkeypatch):
    s = FakeSession()
    loop = run_loop(s, FakeControl([Tree(app="com.apple.Safari", nodes=[])]))

    async def command(task):
        return "killall -9 Safari", "mute"
    monkeypatch.setattr(loop.gemma, "command", command, raising=False)
    loop.task = "turn the browser sound off"
    with pytest.raises(Exception, match="isn't what you asked"):
        await loop._do_terminal({}, None)


async def test_an_automation_refusal_says_what_to_allow(scripts, monkeypatch):
    async def fake_run(script, language="AppleScript", timeout=10):
        if "is running" in script:
            return "true"
        raise osa.OsaError("Not authorized to send Apple events to Spotify. (-1743)", not_allowed=True)
    monkeypatch.setattr(osa, "run", fake_run)
    s = FakeSession()
    await run_loop(s, FakeControl([Tree(app="com.apple.Safari", nodes=[])])).run("close Spotify")
    assert not s.finished().ok and "Automation" in s.finished().summary


async def test_without_an_api_model_an_unknown_request_says_so():
    from autm.agent.loop import AgentLoop
    from autm.actor.log import NullLog
    from autm.models.cloud import CloudDecider
    from tests.test_app_control import APPS
    from tests.test_loop import FakeGemma
    s = FakeSession()
    loop = AgentLoop(s, CloudDecider(), FakeGemma(), APPS, control=FakeControl([Tree(app="com.apple.Safari", nodes=[])]),
                     decisions=NullLog())
    await loop.run("make the thing do the stuff")
    assert not s.finished().ok and "Settings › Models" in s.finished().summary
