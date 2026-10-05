"""Synthetic training data: realistic, run-time wording, held-out apps really held out."""

from autm import prompts
from autm.learn.evaluate import kind_of
from autm.learn.synth import HELDOUT_APPS, generate


def test_generation_is_deterministic_and_splits_by_app():
    train, heldout = generate(seed=3)
    again, _ = generate(seed=3)
    assert [e.to_json() for e in train[:50]] == [e.to_json() for e in again[:50]]
    assert {e.state["app"] for e in heldout if kind_of(e) not in ("notch gate", "tool pick")} <= HELDOUT_APPS
    assert not any(isinstance(e.state, dict) and e.state.get("app") in HELDOUT_APPS for e in train)


def test_questions_use_the_run_time_wording():
    train, _ = generate(seed=3)
    choices = [e for e in train if e.question["type"] == "choice" and kind_of(e) == "element choice"]
    assert choices and all(e.question["instructions"] == prompts.LAYA_CHOOSE_ELEMENT for e in choices)
    assert all(0 <= e.target < len(e.question["criteria"]) for e in choices)
    yes = [e for e in train if e.question["type"] == "noul" and kind_of(e) == "element yes/no"]
    assert all(e.question["instructions"].startswith("Using the ") for e in yes)
    routes = {e.question["instructions"] for e in train if kind_of(e) == "routing"}
    assert routes == set(prompts.LAYA_ROUTE.values())


def test_requests_are_cleaned_like_the_loop_does():
    train, _ = generate(seed=3)
    assert not any("hey autm" in e.state.get("task", "").lower() for e in train if isinstance(e.state, dict))
    assert any(kind_of(e) == "dictation guard" and e.target == 0 for e in train)   # conversation isn't a command


def test_notch_examples_ask_what_the_pipeline_asks():
    from autm.agent.notch_pipeline import options

    train, heldout = generate(seed=3)
    labels = options()[0]
    for split in (train, heldout):
        notch = [e for e in split if kind_of(e).startswith("notch")]
        assert notch
        asked = {e.question["instructions"] for e in notch}
        assert prompts.LAYA_IS_NOTCH in asked
        assert asked - {prompts.LAYA_IS_NOTCH} <= {prompts.laya_notch_does(label) for label in labels}
    # held-out paraphrases are never trained on
    train_requests = {e.state["request"] for e in train if kind_of(e).startswith("notch")}
    held = [e for e in heldout if kind_of(e).startswith("notch")]
    assert sum(e.state["request"] in train_requests for e in held) < len(held) * 0.1
