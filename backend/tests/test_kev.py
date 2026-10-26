"""models/kev.py: Kev's request encoding, head.pt without torch, the pointer head, and the cached state
matching a full pass on a tiny random Qwen3.5 (the real weights are checked on the Mac)."""

import io
import math
import pickle
import sys
import types
import zipfile
from collections import OrderedDict

import numpy as np
import pytest

from autm.models import kev


class Tok:
    """A stand-in tokenizer: one id per character, Kev's five delimiters as their own ids."""

    def __init__(self):
        self.special = {t: 1000 + i for i, t in enumerate(kev.SPECIAL)}

    def __call__(self, text, add_special_tokens=False):
        return types.SimpleNamespace(input_ids=[ord(c) % 997 + 1 for c in text])

    def convert_tokens_to_ids(self, t):
        return self.special[t]


def test_questions_become_options_with_the_keys_answers_come_back_under():
    assert kev.options_of({"type": "noul", "instructions": "x"}) == (["false", "true"], ["no", "yes"])
    assert kev.options_of({"type": "choice", "criteria": ["Mail", "Notes"]}) == (["Mail", "Notes"], ["Mail", "Notes"])
    keys, opts = kev.options_of({"type": "choice", "criteria": {"timer": "start a timer", "none": None}})
    assert keys == ["timer", "none"] and opts == ["timer: start a timer", "none"]
    a = kev.answer({"type": "choice"}, ["a", "b", "a"], np.array([0.2, 0.5, 0.3]))
    assert a["choice"] == "a" and a["answer_confidence"] == pytest.approx(0.5)     # duplicate labels add up
    assert kev.answer({"type": "noul"}, ["false", "true"], np.array([0.1, 0.9])) == {"noul": pytest.approx(0.9)}


def test_state_objects_render_as_labelled_text():
    assert kev.render({"request": "set a timer", "app": "Mail", "done": ["opened", "typed"]}) == \
        "request: set a timer\napp: Mail\ndone:\n  - opened\n  - typed"


def test_rows_are_kevs_layout():
    """[<state> state] then per question [<q> instructions <opt> option </opt>... <decide>], with the readout
    at each </opt> and at <decide> (checked against kev/model.py encode + rows_of when this was written)."""
    S, rows = kev.encode(Tok(), "ab", [("q", ["x", "yz"]), ("r", ["no", "yes"])])
    assert S == [1000, 98, 99]
    assert rows[0] == ([1001, 114, 1002, 121, 1003, 1002, 122, 123, 1003, 1004], 9, [4, 8])
    assert rows[1][0][:2] == [1001, 115] and rows[1][1] == len(rows[1][0]) - 1


def test_a_delimiter_typed_by_the_user_is_never_a_delimiter():
    tok = Tok()
    S, rows = kev.encode(tok, "<|fim_prefix|> hi", [("q", ["a"])])
    assert S.count(tok.special["<|fim_prefix|>"]) == 1          # only Kev's own <state>


# head.pt as torch.save writes it, built without torch: the same GLOBALs and persistent ids

def _torch_save(obj, path):
    torch_mod = types.ModuleType("torch")
    utils_mod = types.ModuleType("torch._utils")
    FloatStorage = type("FloatStorage", (), {"__module__": "torch"})
    torch_mod.FloatStorage = FloatStorage

    def _rebuild_tensor_v2(*a):
        raise AssertionError("never called while saving")
    _rebuild_tensor_v2.__module__, _rebuild_tensor_v2.__qualname__ = "torch._utils", "_rebuild_tensor_v2"
    utils_mod._rebuild_tensor_v2 = _rebuild_tensor_v2
    saved = dict(sys.modules)
    sys.modules.update({"torch": torch_mod, "torch._utils": utils_mod})
    blobs = {}

    class Storage:
        def __init__(self, key, data):
            self.key, self.data = key, data

    class Tensor:
        def __init__(self, arr):
            self.storage = Storage(str(len(blobs)), np.ascontiguousarray(arr, np.float32))
            blobs[self.storage.key] = self.storage.data.tobytes()
            self.shape, self.stride = arr.shape, tuple(s // 4 for s in self.storage.data.strides)

        def __reduce_ex__(self, proto):
            return (_rebuild_tensor_v2, (self.storage, 0, self.shape, self.stride, False, OrderedDict()))

    def wrap(o):
        if isinstance(o, np.ndarray):
            return Tensor(o)
        if isinstance(o, dict):
            return type(o)((k, wrap(v)) for k, v in o.items())
        return o

    class Saver(pickle.Pickler):
        def persistent_id(self, o):
            if isinstance(o, Storage):
                return ("storage", FloatStorage, o.key, "cpu", o.data.size)
            return None
    try:
        buf = io.BytesIO()
        Saver(buf, protocol=2).dump(wrap(obj))
    finally:
        sys.modules.clear()
        sys.modules.update(saved)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("head/data.pkl", buf.getvalue())
        zf.writestr("head/version", "3\n")
        for k, b in blobs.items():
            zf.writestr(f"head/data/{k}", b)


def test_head_pt_reads_without_torch(tmp_path):
    rng = np.random.default_rng(0)
    head = OrderedDict([("q.weight", rng.normal(size=(4, 6))), ("q.bias", rng.normal(size=4)),
                        ("k.weight", rng.normal(size=(4, 6)).T.copy().T), ("k.bias", rng.normal(size=4))])
    _torch_save({"base": "Qwen/Qwen3.5-0.8B-Base", "base_revision": "abc", "head": head, "temperature": 2.35,
                 "head_dim": 4, "weights": "lora", "holdout": ["x"]}, tmp_path / "head.pt")
    meta = kev.read_torch_file(tmp_path / "head.pt")
    assert meta["base"] == "Qwen/Qwen3.5-0.8B-Base" and meta["temperature"] == 2.35
    for k, v in head.items():
        np.testing.assert_allclose(meta["head"][k], v.astype(np.float32))


def test_a_strange_class_in_head_pt_runs_no_code(tmp_path):
    class Boom:
        def __reduce__(self):
            return (eval, ("__import__('os').system('false')",))
    with zipfile.ZipFile(tmp_path / "head.pt", "w") as zf:
        zf.writestr("x/data.pkl", pickle.dumps({"base": "b", "evil": Boom()}, protocol=2))
    meta = kev.read_torch_file(tmp_path / "head.pt")
    assert meta["base"] == "b" and isinstance(meta["evil"], kev._Stub)


def test_pointer_head_is_kevs_formula():
    rng = np.random.default_rng(1)
    state = {"q.weight": rng.normal(size=(8, 5)), "q.bias": rng.normal(size=8),
             "k.weight": rng.normal(size=(8, 5)), "k.bias": rng.normal(size=8)}
    h = kev.PointerHead(state, temperature=2.0)
    d, o = rng.normal(size=5), rng.normal(size=(3, 5))
    z = ((o @ state["k.weight"].T + state["k.bias"]) @ (d @ state["q.weight"].T + state["q.bias"])) / math.sqrt(8) / 2.0
    want = np.exp(z) / np.exp(z).sum()
    np.testing.assert_allclose(h.probs(d, o), want, rtol=1e-5)


def tiny_model():
    mx = pytest.importorskip("mlx.core")
    qwen3_5 = pytest.importorskip("mlx_lm.models.qwen3_5")
    mx.random.seed(0)
    args = qwen3_5.ModelArgs.from_dict({
        "model_type": "qwen3_5", "hidden_size": 32, "intermediate_size": 64, "num_hidden_layers": 4,
        "num_attention_heads": 4, "num_key_value_heads": 2, "vocab_size": 1100, "head_dim": 8,
        "linear_num_value_heads": 2, "linear_num_key_heads": 2, "linear_key_head_dim": 8, "linear_value_head_dim": 8,
        "full_attention_interval": 2, "tie_word_embeddings": True})
    lm = qwen3_5.Model(args)
    mx.eval(lm.parameters())
    rng = np.random.default_rng(2)
    head = kev.PointerHead({"q.weight": rng.normal(size=(16, 32)), "q.bias": rng.normal(size=16),
                            "k.weight": rng.normal(size=(16, 32)), "k.bias": rng.normal(size=16)}, 2.4)
    return kev.KevModel(Tok(), lm, head)


def test_the_cached_state_gives_what_a_full_pass_gives():
    import mlx.core as mx
    m = tiny_model()
    state = "request: set a timer for ten minutes\napp: Clock\n" * 30
    qs = [("Which tool?", ["timer.start", "music.play", "none of these"]), ("Is it done?", ["no", "yes"]),
          ("Which tool?", ["timer.start", "music.play", "none of these"])]
    got = m.probs(state, qs)
    S, rows = kev.encode(m.tok, state, qs)
    for (ids, decide, opts), p in zip(rows, got):
        h = m.text(mx.array([S + ids], dtype=mx.int32))[0]
        picked = np.asarray(h[mx.array([len(S) + decide] + [len(S) + o for o in opts])].astype(mx.float32))
        np.testing.assert_allclose(p, m.head.probs(picked[0], picked[1:]), atol=1e-4)
        assert p.sum() == pytest.approx(1.0, abs=1e-5)
    np.testing.assert_allclose(got[0], got[2], atol=1e-6)                  # questions can't see each other


def test_a_long_state_is_read_in_chunks_with_the_same_answer(monkeypatch):
    m = tiny_model()
    state = "word " * 400
    qs = [("Is it a word?", ["no", "yes"])]
    whole = m.probs(state, qs)
    monkeypatch.setattr(kev, "PREFILL_CHUNK", 64)
    np.testing.assert_allclose(m.probs(state, qs)[0], whole[0], atol=1e-4)


async def test_the_decider_answers_in_the_shape_callers_read():
    from autm.models.base import ModelWorker
    d = kev.KevDecider(ModelWorker(), model="kev-0.8b")
    d.model = tiny_model()
    d.ready.set()
    decision = await d.choose({"request": "set a timer"}, "Which tool?", ["timer.start", "music.play"])
    assert decision.choice in ("timer.start", "music.play") and sum(decision.probabilities.values()) == pytest.approx(1)
    step = await d.step({"request": "x"}, ["OK button", "Cancel button"])
    from autm.models.decider import ACTIONS
    assert step.action in ACTIONS and 0 <= step.done <= 1
    assert 0 <= await d.check({"request": "x"}, "It worked.") <= 1


def test_the_bigger_kev_only_on_bigger_macs(monkeypatch):
    monkeypatch.delenv("AUTM_KEV_MODEL", raising=False)
    assert kev.default_model(16) == "kev-0.8b" and kev.default_model(32) == "kev-4b"
    monkeypatch.setenv("AUTM_KEV_MODEL", "kev-4b")
    assert kev.default_model(8) == "kev-4b"
