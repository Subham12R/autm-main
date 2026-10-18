"""The cloud brain: JSON answers become Clef-style probabilities, and no model means rules only."""

import json

from autm.models.cloud import CloudDecider, answers_from, hashed_vectors, keyed, unkey
from autm.models.providers import Provider


def test_choice_answers_are_normalised_and_unkeyed():
    qs, lists = keyed({"pick": {"type": "choice", "instructions": "which", "criteria": ["Discord", "WhatsApp"]}})
    a = unkey(answers_from({"pick": {"probabilities": {"0": 3, "1": 1}}}, qs), lists)["pick"]
    assert a["choice"] == "Discord" and abs(a["confidence"] - 0.75) < 1e-9
    assert a["probabilities"] == {"Discord": 0.75, "WhatsApp": 0.25}


def test_broken_answers_are_made_safe():
    qs = {"done": {"type": "noul"}, "pick": {"type": "choice", "criteria": {"a": "A", "b": "B"}}}
    a = answers_from({"done": {"p": "nonsense"}, "pick": "oops"}, qs)
    assert a["done"]["noul"] == 0.0 and a["pick"]["probabilities"] == {"a": 0.5, "b": 0.5}
    assert answers_from({"done": {"p": 7}}, qs)["done"]["noul"] == 1.0


def test_only_api_models_decide():
    d = CloudDecider()
    assert not d.ready.is_set()
    d.configure(Provider(kind="claude_cli"))              # a command line is too slow per decision
    assert not d.ready.is_set() and d.label == "none"
    d.configure(Provider(kind="anthropic", model="claude-haiku-5-5", api_key="k"))
    assert d.ready.is_set()
    d.configure(None)
    assert not d.ready.is_set()


async def test_choose_asks_once_with_redacted_state():
    d = CloudDecider()
    d.configure(Provider(kind="anthropic", model="claude-haiku-5-5", api_key="k"))
    sent = []

    async def text(system, content, max_tokens):
        sent.append(content)
        return 'Sure: {"pick": {"probabilities": {"0": 0.1, "1": 0.9}}}'
    d.client.text = text
    r = await d.choose({"request": "message K on discord, key gsk_abcdefghijklmnopqrstuvwxyz0123"},
                       "which app", ["WhatsApp", "Discord"])
    assert r.choice == "Discord" and r.confidence == 0.9 and d.calls == 1
    assert "gsk_" not in sent[0] and json.loads(sent[0])["questions"]["pick"]["criteria"] == {"0": "WhatsApp", "1": "Discord"}


def test_hashed_vectors_rank_similar_text_first():
    v = hashed_vectors(["open spotify", "open spotify please", "add milk to my list"])
    assert float(v[0] @ v[1]) > float(v[0] @ v[2])
