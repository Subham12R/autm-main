from autm.actor import forms
from autm.actor.matcher import Element, rank

MAIL = [Element("b1", "button", "Reply", "message toolbar"), Element("b2", "button", "Archive", "message toolbar"),
        Element("b3", "button", "Forward", "message toolbar"), Element("b4", "button", "New Message", "window toolbar"),
        Element("s1", "search", "Search", "window toolbar"),
        Element("r1", "row", "Priya — Q3 report draft", "message list"),
        Element("r2", "row", "Sam Lee — Re: slides", "message list"),
        Element("r3", "row", "Drafts", "sidebar"), Element("r4", "row", "Trash", "sidebar"),
        Element("f1", "field", "Subject", "compose window")]


def top(request):
    r = rank(request, MAIL)            # lexical + kind only (no encoder) in unit tests
    return MAIL[r.order[0]].id, r.gap


def test_matcher_picks_by_words_kind_and_context():
    assert top("archive this email")[0] == "b2"
    assert top("open the email from Priya")[0] == "r1"
    assert top("open Sam's email about slides")[0] == "r2"
    assert top("forward it")[0] == "b3"
    assert top("put the cursor in the subject")[0] == "f1"
    assert top("search my mail")[0] == "s1"
    assert top("show me the trash")[0] == "r4"


def test_clear_winner_has_a_big_gap():
    assert top("forward it")[1] > 0.5


def test_forms_fill_from_the_request():
    fields = {"a": "First name", "b": "Last name", "c": "Email address", "d": "Phone number", "e": "City", "f": "Company"}
    got = forms.plan("fill in my name Ada Lovelace, email ada@example.com and phone 555 0101, I'm from London", fields)
    assert got == {"a": "Ada", "b": "Lovelace", "c": "ada@example.com", "d": "555 0101", "e": "London"}
    got = forms.plan("sign me up as Grace Hopper, grace@navy.mil, I work at the US Navy in Arlington", fields)
    assert got == {"a": "Grace", "b": "Hopper", "c": "grace@navy.mil", "e": "Arlington", "f": "US Navy"}
