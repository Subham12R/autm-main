"""Learning: decision-log examples, splits, adapter versions; the MLX trainer runs where MLX does."""

import pytest

from autm.actor.log import DecisionLog
from autm.actor.matcher import Element
from autm.learn import data
from autm.learn.adapters import BASE, Adapters
from autm.learn.data import Example


def _log(tmp_path):
    d = DecisionLog(tmp_path / "d.jsonl")
    save = [Element("1", "button", "Save", "Sheet: Export"), Element("2", "button", "Save", "Toolbar")]
    a = d.decision(task="save it", step="press save", app="x", options=save, choice=save[0], how="laya", confidence=0.7)
    d.outcome(a, "corrected", picked=save[1])
    b = d.decision(task="archive this", step="press archive", app="x",
                   options=[Element("3", "button", "Archive", "Toolbar"), Element("4", "row", "Archive", "Sidebar")],
                   choice=Element("3", "button", "Archive", "Toolbar"), how="direct", confidence=0.9)
    d.outcome(b, "ok")
    c = d.decision(task="send", step="press send", app="x", options=[Element("5", "button", "Send", "Toolbar")],
                   choice=Element("5", "button", "Send", "Toolbar"), how="direct", confidence=0.9)
    d.outcome(c, "denied")
    d.decision(task="pending", step="press x", app="x", options=[Element("6", "button", "X")], choice=None,
               how="none", confidence=0)                     # no outcome: not a label
    return list(d.read())


def test_corrections_become_the_strongest_labels(tmp_path):
    ex = data.from_log(_log(tmp_path))
    choice = [e for e in ex if e.question["type"] == "choice" and e.state["task"] == "save it"]
    assert len(choice) == 1 and choice[0].target == 1 and choice[0].weight == 2.0
    yes = {e.question["instructions"]: e.target for e in ex if e.state["task"] == "save it"
           and e.question["type"] == "noul"}
    assert yes == {"Using the button “Save” in Sheet: Export does: press save": 0,
                   "Using the button “Save” in Toolbar does: press save": 1}


def test_ok_and_denied_outcomes(tmp_path):
    ex = data.from_log(_log(tmp_path))
    archive = [e for e in ex if e.state["task"] == "archive this"]
    # a direct pick that worked: a choice label and a positive, but the runner-up isn't a known negative
    assert {(e.question["type"], e.target) for e in archive} == {("choice", 0), ("noul", 1)}
    send = [e for e in ex if e.state["task"] == "send"]
    assert [(e.target, e.act) for e in send] == [(0, 0)]
    assert not [e for e in ex if e.state["task"] == "pending"]


def test_statements_match_what_the_actor_asks():
    from autm.actor.decide import statement
    e = Element("1", "menuitem", "Bold", "Format › Font")
    assert data.statement("press bold", {"kind": "menuitem", "label": "Bold", "context": "Format › Font"}) == \
        statement("press bold", e)


def test_split_keeps_groups_together_and_replay_on_both_sides():
    ex = [Example({"t": i}, data.noul("x"), 1, source="log", group=f"g{i % 7}") for i in range(70)]
    ex += [Example({"r": 1}, data.noul("r"), -1, source="replay", group="replay")]
    train, test = data.split(ex)
    assert {e.group for e in train if e.source == "log"}.isdisjoint({e.group for e in test if e.source == "log"})
    assert any(e.source == "replay" for e in train) and any(e.source == "replay" for e in test)
    assert test and train


def test_replay_questions_cover_routing_and_fixtures():
    qs = data.replay_questions()
    assert any(g.startswith("replay:route") for _, _, g in qs) and any(g == "replay:mail" for _, _, g in qs)


def test_example_roundtrip(tmp_path):
    ex = [Example({"a": 1}, data.choice_question(["x", "y"]), 1, source="workflow", group="g")]
    data.save(ex, tmp_path / "e.jsonl")
    assert data.load(tmp_path / "e.jsonl") == ex


def test_adapter_versions_and_rollback(tmp_path):
    a = Adapters(tmp_path)
    assert a.current == BASE and a.next_name() == "v1"
    (tmp_path / "v1.safetensors").write_bytes(b"x")
    (tmp_path / "v2.safetensors").write_bytes(b"x")
    a.set_current("v2")
    assert a.current == "v2" and a.previous() == "v1" and a.next_name() == "v3"
    a.set_current("v1")
    assert a.previous() == BASE
    (tmp_path / "v1.safetensors").unlink()
    assert a.current == BASE                                  # a missing file falls back to base


# MARK: the trainer (needs a working MLX; skipped elsewhere)

def _mlx():
    try:
        import mlx.core as mx
        mx.array([1.0]) + 1
        from laya_mlx.model import DecisionModel, EncoderConfig  # noqa: F401
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _mlx(), reason="MLX isn't usable here (it runs on Apple silicon, or with mlx[cpu])")
def test_trainer_learns_a_skill_without_forgetting(tmp_path):
    import mlx.core as mx
    import numpy as np
    from laya_mlx.model import DecisionModel, EncoderConfig

    from autm.learn.train import train

    mx.random.seed(0)
    cfg = EncoderConfig.from_dict({"vocab_size": 64, "hidden_size": 64, "intermediate_size": 128,
                                   "num_hidden_layers": 2, "num_attention_heads": 2, "max_position_embeddings": 256})
    model = DecisionModel(cfg, {"head_layers": 1, "act_costs": {"click": 1}})
    mx.eval(model.parameters())

    # a toy skill: the right option is the one whose marker token matches the task token
    def prepare(e):
        task = e.state["k"]
        opts = e.question["criteria"]
        ids = [1, 10 + task]
        markers = []
        for o in opts:
            markers.append(len(ids) + 1)        # on the option token itself: its identity is what's scored
            ids += [2, 10 + o, 3]
        return {"ids": ids, "markers": markers, "qtype": 0}

    rng = np.random.default_rng(0)
    examples = []
    for i in range(80):
        k = int(rng.integers(0, 4))
        opts = [int(x) for x in rng.permutation(4)]
        examples.append(Example({"k": k}, {"type": "choice", "criteria": opts}, opts.index(k), source="workflow",
                                group=f"g{i}", act=1))
    for i in range(10):
        examples.append(Example({"k": 5}, {"type": "choice", "criteria": [6, 7]}, -1, source="replay", group="replay"))

    a = Adapters(tmp_path)
    r = train(model, examples, prepare, pad_id=0, adapters=a, epochs=300, lr=3e-3)
    assert r["new"]["acc"] > r["base"]["acc"], r
    assert r["accepted"] and r["version"] == "v1" and (tmp_path / "v1.safetensors").exists()
    saved = mx.load(str(tmp_path / "v1.safetensors"))
    assert saved and all(k.startswith(("head.", "scorer.", "act_head.")) for k in saved)   # encoder untouched

    # the weights load back into a fresh model (the hot-swap path)
    fresh = DecisionModel(cfg, {"head_layers": 1, "act_costs": {"click": 1}})
    fresh.load_weights(list(saved.items()), strict=False)


@pytest.mark.skipif(not _mlx(), reason="MLX isn't usable here (it runs on Apple silicon, or with mlx[cpu])")
async def test_laya_hot_swaps_and_rolls_back(tmp_path):
    import mlx.core as mx
    from laya_mlx.model import DecisionModel, EncoderConfig
    from mlx.utils import tree_flatten

    from autm.models.base import ModelWorker
    from autm.models.laya import HEAD_PREFIXES, LayaDecider

    cfg = EncoderConfig.from_dict({"vocab_size": 64, "hidden_size": 64, "intermediate_size": 128,
                                   "num_hidden_layers": 2, "num_attention_heads": 2, "max_position_embeddings": 256})
    model = DecisionModel(cfg, {"head_layers": 1, "act_costs": {"click": 1}})
    mx.eval(model.parameters())

    class Agent:
        dtype = mx.float32

    agent = Agent()
    agent.model, agent._inference = model, mx.compile(model)
    laya = LayaDecider(ModelWorker())
    laya.agent = agent
    laya._base_head = {k: v for k, v in tree_flatten(model.parameters()) if k.startswith(HEAD_PREFIXES)}
    laya.ready.set()

    key = "scorer.layers.3.bias"
    changed = {k: v + 1.0 for k, v in laya._base_head.items()}
    mx.save_safetensors(str(tmp_path / "v1.safetensors"), changed)
    await laya.use_adapter(tmp_path / "v1.safetensors", "v1")
    after = dict(tree_flatten(model.parameters()))
    assert laya.adapter == "v1" and mx.allclose(after[key], laya._base_head[key] + 1.0)
    assert agent._inference is not model                         # recompiled with the new weights
    await laya.use_adapter(None)
    assert mx.allclose(dict(tree_flatten(model.parameters()))[key], laya._base_head[key])

    mx.save_safetensors(str(tmp_path / "bad.safetensors"), {"encoder.embeddings.tok_embeddings.weight": mx.zeros((1,))})
    with pytest.raises(ValueError):
        await laya.use_adapter(tmp_path / "bad.safetensors", "bad")


def test_labels_keep_test_lines_out_of_training_and_follow_renames(tmp_path, monkeypatch):
    import json

    from autm.learn import tool_data
    monkeypatch.setenv("AUTM_DATA_DIR", str(tmp_path))
    (tmp_path / "labels").mkdir()
    rows = [{"request": "Stop the Spotify music", "expect": "media.pause", "source": "session"},
            {"request": "Stop the Spotify music.", "expect": "media.pause", "source": "paraphrase"},   # a copy: held out
            {"request": "Halt the Spotify music", "expect": "media.pause", "source": "paraphrase"},
            {"request": "halt the spotify music", "expect": "media.pause", "source": "paraphrase"},   # duplicate
            {"request": "close this tab", "expect": "browser.close_tab", "source": "flow"}]           # old name
    (tmp_path / "labels" / "s.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert tool_data.labeled() == [("Halt the Spotify music", "media.pause"),
                                   ("close this tab", "browser.close_current_tab")]
