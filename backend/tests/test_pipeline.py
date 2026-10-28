"""voice/pipeline.py: each dictation layer on its own, then the chain."""

import pytest

from autm.models.writer import Generation
from autm.voice import pipeline as p


@pytest.mark.parametrize("said, written", [
    ("um so I I think we should uh ship it", "So I think we should ship it."),
    ("I-I mean it's fine", "I mean it's fine."),
    ("hmm", ""),
    ("what time is it?", "What time is it?"),
    ("i think i'm late", "I think I'm late."),
])
def test_fillers_stutters_capitals(said, written):
    assert p.tidy(said) == written


@pytest.mark.parametrize("said, written", [
    ("let's meet at 5 pm tomorrow, actually 6", "Let's meet at 6 pm tomorrow."),
    ("the price is 500 rupees, no, 600", "The price is 600 rupees."),
    ("lunch on Tuesday, no wait, Wednesday", "Lunch on Wednesday."),
    ("send it to Rahul, I mean to Priya", "Send it to Priya."),
    ("call mom - make that dad", "Call dad."),
    ("Book the flight. Scratch that. Book the train instead", "Book the train instead."),
    ("Delete everything, scratch that", ""),
    # an "actually" or "sorry" that isn't a correction stays
    ("I like it, actually it's great", "I like it, actually it's great."),
    ("Hey, sorry, I missed your call", "Hey, sorry, I missed your call."),
])
def test_your_own_corrections(said, written):
    assert p.tidy(said) == written


@pytest.mark.parametrize("said, written", [
    ("hi comma how are you question mark new line thanks", "Hi, how are you?\nThanks."),
    ("it works full stop ship it", "It works. Ship it."),
    ("dear team colon new paragraph we shipped", "Dear team:\n\nWe shipped."),
    ("the trial period ends friday", "The trial period ends friday."),       # "period" mid-sentence is a word
])
def test_spoken_punctuation(said, written):
    assert p.tidy(said) == written


@pytest.mark.parametrize("said, written", [
    ("my email is dev at the rate subham dot me", "My email is dev@subham.me."),
    ("write to John at gmail dot com", "Write to john@gmail.com."),
    ("open google dot com", "Open google.com."),
    ("go to w w w dot autm dot co dot in", "Go to www.autm.co.in."),
    ("meet me at google.com", "Meet me at google.com."),
    ("meet me at the office", "Meet me at the office."),                     # not an address
])
def test_spoken_addresses(said, written):
    assert p.tidy(said) == written


def test_lists():
    assert p.tidy("things to buy first milk second eggs and third bread") == "Things to buy:\n1. Milk\n2. Eggs\n3. Bread"
    assert p.tidy("first of all thanks") == "First of all thanks."           # one "first" is not a list


@pytest.mark.parametrize("app, style", [("Mail", "formal"), ("Microsoft Outlook", "formal"), ("Slack", "casual"),
                                        ("WhatsApp", "casual"), ("Terminal", "code"), ("Visual Studio Code", "code"),
                                        ("Cursor", "code"), ("Safari", "plain"), (None, "plain")])
def test_style_per_app(app, style):
    assert p.style_for(app) == style


def test_each_style_ends_its_own_way():
    said = "sounds good see you there"
    assert p.tidy(said, "formal") == "Sounds good see you there."
    assert p.tidy(said, "casual") == "Sounds good see you there"
    assert p.tidy("git status", "code") == "git status"
    assert p.tidy("are you coming", "casual") == "Are you coming?"


def test_the_prompt_is_your_style_then_your_words():
    assert p.prompt(None, []) is None
    s = p.prompt("en-IN", ["Kustav", "Autm"], "GDG Kolkata\nautm")
    assert s.startswith("Okay, so") and s.endswith("Kustav, Autm, GDG Kolkata")
    assert p.prompt("hinglish", []).startswith("Haan")


class Writes:
    def __init__(self, text):
        self.text, self.asked = text, []

    async def generate(self, skill, user, max_tokens=160):
        self.asked.append((skill, user))
        return Generation(self.text, 0, 0, 0)


async def test_polish_uses_the_writer_and_keeps_your_words():
    w = Writes("Let's meet at six tomorrow, and bring the slides.")
    out = await p.polish(w, "um let's meet at five no six tomorrow and uh bring the slides", ["Autm"], "Slack")
    assert out == "Let's meet at six tomorrow, and bring the slides"          # casual: no full stop
    skill, user = w.asked[0]
    assert skill == "dictation" and "<text>" in user and "Autm" in user and "Slack" in user


async def test_polish_rejects_an_answer_instead_of_a_cleanup():
    w = Writes("The capital of France is Paris, a city known for the Eiffel Tower.")
    assert await p.polish(w, "uh what is the capital of france", [], None) == "What is the capital of france?"


async def test_short_dictation_and_code_skip_the_model():
    w = Writes("anything")
    assert await p.polish(w, "uh yes", [], None) == "Yes." and w.asked == []
    assert await p.polish(w, "git commit dash m fix the build", [], "Terminal") == "git commit dash m fix the build"
    assert w.asked == []


async def test_cleanup_levels():
    said = "um send it to Rahul, I mean to Priya"
    assert await p.run(said, cleanup="off") == said
    assert await p.run(said, "Mail", cleanup="plain") == "Send it to Priya."
    w = Writes("Send it to Priya.")
    assert await p.run(said, "Mail", writer=w, cleanup="smart") == "Send it to Priya." and w.asked


@pytest.mark.parametrize("said, selected, command", [
    ("make this more formal", "hey can u send it", True),
    ("translate it to Hindi", "See you tomorrow", True),
    ("can you shorten this", "A long paragraph", True),
    ("fix the grammar", "me and him goes", True),
    ("make this more formal", "", False),                                     # nothing selected: dictation
    ("I want to make it work", "x", False),
    ("make sure the oven is off and the windows are shut and the dog is fed and the lights are off before you go", "x", False),
])
def test_command_mode(said, selected, command):
    assert p.is_command(said, selected) is command


async def test_a_command_rewrites_the_selection():
    w = Writes("Could you please send it?")
    assert await p.command(w, "make this more formal", "can u send it") == "Could you please send it?"
    skill, user = w.asked[0]
    assert skill == "transform" and "<text>can u send it</text>" in user and "more formal" in user
    assert await p.command(None, "make this more formal", "x") == ""
