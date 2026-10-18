"""The "may-ish" bugs from real use: closing apps paused them, songs were searched but never played,
"bit more" clicked a random song, "open X and do Y" did only half, fuzzy app names failed."""

import pytest

from autm.agent import osa
from autm.agent.apps.base import Intent
from autm.agent.conversation import Conversation
from autm.agent.loop import AgentLoop, _verb_conflict
from autm.agent.rules import AppIndex, clean, match
from autm.actor.log import NullLog
from autm.perception.snapshot import elements
from autm.protocol import AXNode, Tree
from tests.test_loop import FakeControl, FakeGemma, FakeDecider, FakeSession, el

APPS = AppIndex({"spotify": "com.spotify.client", "whatsapp": "net.whatsapp.WhatsApp", "ghostty": "com.mitchellh.ghostty",
                 "music": "com.apple.Music", "safari": "com.apple.Safari", "google chrome": "com.google.Chrome",
                 "chrome": "com.google.Chrome", "finder": "com.apple.finder", "notes": "com.apple.Notes",
                 "textedit": "com.apple.TextEdit"})


def run_loop(session, control, decider=None, conversation=None):
    return AgentLoop(session, decider or FakeDecider(route="ui_action"), FakeGemma(), APPS, control=control,
                     decisions=NullLog(), conversation=conversation)


class Scripts(list):
    state: dict


@pytest.fixture
def scripts(monkeypatch):
    """Fake osascript: records every script; answers 'is running' and volume reads."""
    sent = Scripts()
    state = {"volume": 50, "running": "true", "now_playing": ""}

    async def fake_run(script, language="AppleScript", timeout=10):
        sent.append(script)
        if "is running" in script:
            return state["running"]
        if script.startswith("output volume"):
            return str(state["volume"])
        if script.startswith("set volume output volume"):
            state["volume"] = int(script.split()[4])
        if "name of current track" in script:
            return state["now_playing"]
        return ""

    async def fake_open(url):
        sent.append(f"open {url}")

    monkeypatch.setattr(osa, "run", fake_run)
    monkeypatch.setattr(osa, "open_url", fake_open)
    sent.state = state
    return sent


# MARK: rules: app control, fuzzy names, fillers, compound

@pytest.mark.parametrize("said, skill, args", [
    ("close Spotify", "quit_app", {"bundle_id": "com.spotify.client"}),            # used to pause the music
    ("can you close the app, Spotify", "quit_app", {"bundle_id": "com.spotify.client"}),
    ("close the app", "quit_app", {}),                                              # the one in front
    ("quit whats app", "quit_app", {"bundle_id": "net.whatsapp.WhatsApp"}),
    ("hide spotify", "hide_app", {"bundle_id": "com.spotify.client"}),
    ("close this tab", "key", {"combo": "cmd+w"}),
    ("minimize the window", "key", {"combo": "cmd+m"}),
    ("Okay, so can you open a ghostie terminal for me", "open_app", {"bundle_id": "com.mitchellh.ghostty"}),
    ("open the calculater", None, None),                                            # not installed here
    ("open finder", "open_app", {"bundle_id": "com.apple.finder"}),
    ("open WhatsApp and message Archie that I will be a bit late", "compound",
     {"bundle_id": "net.whatsapp.WhatsApp", "rest": "message Archie that I will be a bit late"}),
    ("launch spotify then play kill chori", "compound", {"bundle_id": "com.spotify.client", "rest": "play kill chori"}),
])
def test_rules(said, skill, args):
    m = match(said, APPS)
    if skill is None:
        assert m is None
        return
    assert m and m.skill == skill
    for k, v in args.items():
        assert m.args.get(k) == v
    if not args:
        assert "bundle_id" not in m.args


@pytest.mark.parametrize("said", ["stop the music", "stop", "pause spotify", "close enough", "play the song"])
def test_never_quits_on_these(said):
    m = match(said, APPS)
    assert m is None or m.skill != "quit_app"


def test_fillers_are_dropped():
    assert clean("Okay, so can you open a ghostie terminal for me") == "open a ghostie terminal"
    assert clean("Hey Autm, could you please close Spotify.") == "close Spotify"
    assert clean("um, so, just open safari please") == "open safari"


def test_a_pick_that_ignores_the_verb_is_rejected():
    pause = Intent("pause", "pause the music", None)
    assert _verb_conflict("close spotify", pause) == "close"
    assert _verb_conflict("pause it", pause) is None
    assert _verb_conflict("open the chat with archie", Intent("open_chat", "open the chat with someone", None)) is None


def test_invisible_characters_never_reach_labels():
    t = Tree(app="x", nodes=[el("c", "AXTextArea", "‎Compose message", "‎WhatsApp")])
    (e,) = elements(t)
    assert e.label == "Compose message" and e.context == "WhatsApp"


# MARK: follow-ups

def test_follow_ups_resolve_against_the_last_request():
    now = [0.0]
    c = Conversation(clock=lambda: now[0])
    assert c.follow_up("bit more") is None                       # nothing to follow
    c.record("increase the volume", "adapter", "Mac", "volume", True)
    assert c.follow_up("bit more") == "turn volume up a bit"
    assert c.follow_up("No, a little louder please") == "turn volume up a bit"
    assert c.follow_up("less") == "turn volume down"
    assert c.follow_up("full") == "volume to max"
    assert c.follow_up("do that again") == "increase the volume"
    assert c.follow_up("open safari") is None
    now[0] = 400                                                  # minutes later it's not a follow-up
    assert c.follow_up("bit more") is None


async def test_bit_more_turns_the_volume_up_again(scripts):
    conv = Conversation()
    await run_loop(FakeSession(), FakeControl([Tree(app="com.spotify.client", nodes=[])]), conversation=conv).run(
        "increase the volume")
    s = FakeSession()
    await run_loop(s, FakeControl([Tree(app="com.spotify.client", nodes=[])]), conversation=conv).run("bit more.")
    assert scripts.state["volume"] == 68 and s.finished().summary == "Volume 68%"


async def test_a_verbless_request_never_clicks_a_loose_match(scripts):
    """'bit more' with nothing to follow once clicked 'Play Rehbara' because its row says 'More options'."""
    row = el("r1", "AXRow", "Play Rehbara by Abhijeet More options for Rehbara", "Search results")
    c = FakeControl([Tree(app="com.spotify.client", nodes=[row])])
    s = FakeSession()
    await run_loop(s, c).run("bit more.")
    assert not any(k == "click" for k, _ in c.calls) and not s.finished().ok


# MARK: closing apps

async def test_close_spotify_quits_it_instead_of_pausing(scripts):
    s = FakeSession()
    await run_loop(s, FakeControl([Tree(app="com.apple.Safari", nodes=[])])).run("close Spotify")
    assert 'tell application id "com.spotify.client" to quit' in scripts
    assert not any("pause" in x for x in scripts) and s.finished().summary == "Closed Spotify"


async def test_close_the_app_closes_the_one_in_front(scripts):
    s = FakeSession()
    await run_loop(s, FakeControl([Tree(app="com.apple.TextEdit", nodes=[])])).run("close the app")
    assert 'tell application id "com.apple.TextEdit" to quit' in scripts


async def test_closing_an_app_that_isnt_open(scripts):
    scripts.state["running"] = "false"
    s = FakeSession()
    await run_loop(s, FakeControl([Tree(app="com.apple.Safari", nodes=[])])).run("quit spotify")
    assert s.finished().summary == "Spotify isn't open" and not any(x.endswith("to quit") for x in scripts)


# MARK: WhatsApp

WA = "net.whatsapp.WhatsApp"


class FakeWhatsApp(FakeControl):
    """Chat list -> (click Archie) chat open with header + composer -> typed -> (return) sent."""

    def __init__(self, chats=("Sampad Ghosh AU", "Archie 🦋", "Arijit Da AU")):
        super().__init__([])
        self.chats, self.open, self.draft, self.sent_text = chats, None, "", None

    async def get_tree(self, app="frontmost", **_):
        self.calls.append(("get_tree", app))
        kids = [el(f"chat{i}", "AXButton", f"‎{c}", "‎WhatsApp › ‎List of chats") for i, c in enumerate(self.chats)]
        if self.open:
            kids += [el("hdr", "AXButton", self.open, "WhatsApp", identifier="NavigationBar_HeaderViewButton"),
                     el("compose", "AXTextArea", "‎Compose message", "WhatsApp", value=self.draft,
                        identifier="ChatBar_ComposerTextView")]
        return Tree(app=WA, nodes=[AXNode(id="w", role="AXWindow", title="WhatsApp", frame=[0, 0, 900, 700],
                                          enabled=True, focused=True, children=kids)])

    async def click(self, node_id=None, confirm=False, **kw):
        await super().click(node_id, confirm, **kw)
        if node_id and node_id.startswith("chat"):
            self.open = self.chats[int(node_id[4:])]

    async def type_text(self, text, app=None, confirm=False):
        await super().type_text(text, app, confirm)
        self.draft += text

    async def key(self, combo, app=None, confirm=False):
        await super().key(combo, app, confirm)
        if combo == "return":
            self.sent_text, self.draft = self.draft, ""


async def test_open_whatsapp_and_message_archie(scripts):
    c, s = FakeWhatsApp(), FakeSession(approve=True)
    await run_loop(s, c).run("Hey Autm, can you open WhatsApp and message Archi that I will be a bit late")
    assert c.open == "Archie 🦋"                                   # "Archi" found the right chat
    assert c.sent_text == "I will be a bit late"
    confirms = [p.prompt for t, p in s.sent if t == "confirm"]
    assert confirms == ["Did you mean Archie 🦋?", "Send to Archie 🦋?"]   # not an exact name: checked first
    assert c.calls.index(("type", "I will be a bit late")) < c.calls.index(("key", "return"))
    assert s.finished().ok and s.finished().summary == "Sent to Archie 🦋"


async def test_a_refused_message_is_cleared_not_left_as_a_draft(scripts):
    c, s = FakeWhatsApp(), FakeSession(approve=False)
    await run_loop(s, c).run("message archie that I'm on my way")      # exact name: only the send is confirmed
    assert c.sent_text is None and ("key", "return") not in c.calls
    assert c.calls[-2:] == [("key", "cmd+a"), ("key", "delete")]       # what we typed is removed
    assert s.finished().summary == "Okay, I didn't send it to Archie 🦋"


async def test_a_near_name_is_confirmed_before_its_chat_is_opened(scripts):
    """'Ari' once opened Arya's chat and typed into it. Now: no match at all for 'Ari'..."""
    c, s = FakeWhatsApp(chats=("Arya AU CSE", "Sampad Ghosh AU")), FakeSession()
    await run_loop(s, c).run("message Ari that it will be late")
    assert c.open is None and not any(k == "type" for k, *_ in c.calls)
    # ...and a sound-alike that does match asks first; "no" opens nothing
    c, s = FakeWhatsApp(), FakeSession(approve=False)
    await run_loop(s, c).run("message archi that hi")
    assert c.open is None and [p.prompt for t, p in s.sent if t == "confirm"] == ["Did you mean Archie 🦋?"]


async def test_spoken_punctuation_between_name_and_message(scripts):
    c, s = FakeWhatsApp(), FakeSession()
    await run_loop(s, c).run("can you message Archie? It will be a bit late")
    assert c.sent_text == "It will be a bit late" and c.open == "Archie 🦋"


async def test_never_types_a_name_unless_the_search_bar_has_focus(scripts):
    """WhatsApp has no ⌘F field; typing blind would go into whatever chat is open."""
    class NoFocus(FakeWhatsApp):
        async def get_tree(self, app="frontmost", **kw):
            t = await super().get_tree(app, **kw)
            t.nodes[0].children.append(el("sb", "AXStaticText", "Search", "WhatsApp", identifier="TokenizedSearchBar_TextView"))
            return t
    c, s = NoFocus(chats=("Sampad Ghosh AU",)), FakeSession()
    await run_loop(s, c).run("message Zoya that hi")
    assert not any(k == "type" for k, *_ in c.calls) and "couldn't find Zoya" in s.finished().summary


async def test_unknown_contact_is_never_guessed(scripts):
    c, s = FakeWhatsApp(chats=("Sampad Ghosh AU",)), FakeSession()
    await run_loop(s, c).run("message Zoya that hi")
    assert c.open is None and not any(k == "type" and v == "Hi" for k, v in c.calls)
    assert "couldn't find Zoya" in s.finished().summary


# MARK: Spotify: search, then actually play

SP = "com.spotify.client"


class FakeSpotify(FakeControl):
    def __init__(self, scripts):
        super().__init__([])
        self.scripts = scripts

    async def get_tree(self, app="frontmost", **_):
        rows = [
            el("r0", "AXRow", "1 Play Rehbara by Abhijeet Srivastava Rehbara Abhijeet Srivastava Add to playlist 2:53",
               "Spotify – Search › Search results"),
            el("r1", "AXRow", "2 Play Rakhlo Tum Chupaake by Arpit Bala Rakhlo Tum Chupaake Arpit Bala Add to playlist 3:10",
               "Spotify – Search › Search results"),
        ]
        return Tree(app=SP, nodes=[AXNode(id="w", role="AXWindow", title="Spotify", frame=[0, 0, 900, 700],
                                          enabled=True, focused=True, children=rows)])

    async def click(self, node_id=None, confirm=False, count=1, anchor=None, **_):
        self.calls.append(("click", node_id, count, anchor))
        if count == 2:
            self.scripts.state["now_playing"] = {"r0": "Rehbara", "r1": "Rakhlo Tum Chupaake"}[node_id]


@pytest.fixture(autouse=True)
def fresh_spotify_search():
    from autm.agent.apps import spotify
    spotify._last_query, spotify._last_at = "", 0.0
    yield


async def test_play_song_by_artist_finds_and_plays_it(scripts):
    c, s = FakeSpotify(scripts), FakeSession()
    await run_loop(s, c).run("can you play Rak Lo Tum Chupake by Arpreet Bala in full sound in Spotify")
    # searched without the "by" (Spotify matches words), then picked by title and artist
    assert "open spotify:search:rak%20lo%20tum%20chupake%20arpreet%20bala" in [x.lower() for x in scripts]
    assert ("click", "r1", 2, "leading") in c.calls                 # the matching row, not the first one
    assert 'tell application "Spotify" to set sound volume to 100' in scripts   # "in full sound"
    assert s.finished().summary.startswith("Playing Rakhlo Tum Chupaake by Arpit Bala")


async def test_play_the_song_after_a_search_plays_the_top_result(scripts):
    conv = Conversation()
    conv.record("play kill chori on spotify", "adapter", "Spotify", "search", True)
    c, s = FakeSpotify(scripts), FakeSession()
    await run_loop(s, c, conversation=conv).run("Play the song.")
    assert ("click", "r0", 2, "leading") in c.calls and s.finished().summary.startswith("Playing Rehbara")
    assert not any(x.startswith("open spotify:search:the") for x in scripts)   # no search for "the song"


def test_spotify_rows_by_title_prefer_the_song_over_versions_and_episodes():
    """The real search page: rows labelled with the title; episodes and instrumentals listed too."""
    from autm.actor.matcher import Element
    from autm.agent.apps.spotify import _score, read_results
    ctx = "Spotify – Search › Search results"
    # the order Spotify really showed for "rakh lo tum chupake by arpit bala"
    els = [Element("r0", "row", "Rakhlo Tum Chupaake", ctx),
           Element("r1", "row", "Rakhlo Tum Chupaake - Instrumental Version", ctx),
           Element("r2", "row", "Rakh Lo Tum Chupake", ctx),
           Element("b2", "button", "Add to Your Episodes", "Search results › Rakh Lo Tum Chupake"),
           Element("r3", "row", "rakhlo tum chupake", ctx)]
    rows = read_results(els)
    assert [r.title for r in rows] == ["Rakhlo Tum Chupaake", "Rakhlo Tum Chupaake - Instrumental Version",
                                       "Rakh Lo Tum Chupake", "rakhlo tum chupake"]
    assert rows[2].episode and not rows[0].episode
    score = lambda r: _score("rak lo tum chupake by arpit bala", r) - 0.03 * rows.index(r)
    assert max(rows, key=score).row_id == "r0"
    assert score(rows[2]) < score(rows[0]) and score(rows[1]) < score(rows[0])   # episode, instrumental lose


async def test_search_for_a_contact_opens_their_chat_then_message_them(scripts):
    """'search for RG' used to search and stop. Now it opens the chat; 'message him …' goes there."""
    c = FakeWhatsApp(chats=("Sampad Ghosh AU", "RG Bhaiya"))
    front = Tree(app=WA, nodes=[])
    s = FakeSession()
    await run_loop(s, c, decider=FakeDecider(route="ui_action")).run("open whatsapp and search for RG")
    assert c.open == "RG Bhaiya" and s.finished().summary == "Opened your chat with RG Bhaiya"
    s2 = FakeSession()
    loop2 = run_loop(s2, c)
    loop2.control = c
    c.trees = [front]
    await loop2.run("message him that I'm outside")
    assert c.sent_text == "I'm outside" and s2.finished().summary == "Sent to RG Bhaiya"


async def test_message_open_chat_needs_an_open_chat(scripts):
    c, s = FakeWhatsApp(), FakeSession()
    await run_loop(s, c).run("open whatsapp and send see you at 6")
    assert c.sent_text is None and "Open a chat first" in s.finished().summary


async def test_play_a_song_means_spotify_when_nothing_else_is_named(scripts):
    c, s = FakeSpotify(scripts), FakeSession()
    c.trees = [Tree(app="com.apple.Safari", nodes=[])]
    await run_loop(s, c).run("play rehbara")
    assert any(x.lower().startswith("open spotify:search:rehbara") for x in scripts)
    assert s.finished().summary.startswith("Playing Rehbara")


async def test_after_open_discord_the_message_is_not_sent_on_whatsapp(scripts):
    """'open Discord and message K, what's the update' once ran WhatsApp's message tool (rule, 1.0)."""
    apps = AppIndex(dict(APPS.apps) | {"discord": "com.hnc.Discord"})
    c, s = FakeControl([Tree(app="com.hnc.Discord", nodes=[])]), FakeSession(approve=True)
    loop = AgentLoop(s, FakeDecider(route="ui_action"), FakeGemma(), apps, control=c, decisions=NullLog())
    await loop.run("open Discord and message Kustav, or K, just K, what's the update")
    assert loop.context_app == "com.hnc.Discord"
    assert not loop.routed or loop.routed[1] != "WhatsApp"
    assert not any("WhatsApp" in str(x) for x in scripts)


@pytest.mark.parametrize("said, skill, runs", [
    ("K and Smiley is the dude. Check what's the message", "Order food on Swiggy", False),
    ("What's the dollar price today?", "Read my unread email", False),
    ("it is open, you can see it on the screen", "Read my unread email", False),
    ("check my mail", "Read my unread email", True),
    ("get me some biryani from swiggy", "Order food on Swiggy", True),
])
def test_taught_skills_need_a_word_from_the_skill(said, skill, runs):
    from autm.agent.loop import _shares_a_word
    from autm.learn.workflow import Workflow
    wf = Workflow(name=skill, description="", triggers=[skill.lower()], steps=[])
    assert _shares_a_word(said, wf) == runs


@pytest.mark.parametrize("answer, cancelled", [("No cancel", True), ("no, stop", True), ("never mind", True),
                                               ("cancel it", True), ("Paneer biryani", False), ("no onions", False)])
def test_no_or_cancel_answers_cancel(answer, cancelled):
    from autm.agent.loop import _CANCEL_ANSWER
    assert bool(_CANCEL_ANSWER.match(answer)) == cancelled


@pytest.mark.parametrize("summary, failed", [("I couldn't find “Kustav, or K, just K” in WhatsApp", True),
                                             ("No  tab is open", True), ("Sent to Archie 🦋", False),
                                             ("Closed the YouTube tab", False), ("Can't reach Spotify", True)])
def test_summaries_that_admit_failure_are_not_success(summary, failed):
    from autm.agent.loop import _SAYS_FAILED
    assert bool(_SAYS_FAILED.match(summary)) == failed
