"""Fine-tune Laya's decision head on the Mac with MLX: `python -m autm.learn.train`.

Laya is a 421M ModernBERT encoder plus a small decision head. The encoder stays frozen, so its
hidden states are computed once per example and cached; only `head`, `scorer` and `act_head`
train (a few epochs: minutes, not hours). Replay examples carry the starting model's own
answers as soft targets, so a new skill doesn't erase old ones.

The result is kept only if it scores better than the weights in use on a held-out split
(grouped by task, so paraphrases never leak), without drifting on the replay set. Accepted
weights become `laya-adapters/vN.safetensors`; the backend hot-swaps them into LayaDecider.

Prints one JSON line at the end: {"accepted": bool, "version": "vN"|null, "reason": ..., metrics}.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .adapters import Adapters
from .data import Example, from_log, load, replay_questions, split

log = logging.getLogger("autm.learn")

MIN_TRAIN = 6          # hard-labelled training examples needed to bother
MIN_HELDOUT = 2
REPLAY_AGREE = 0.95    # the new head must still agree with the old one on general questions
LOSS_GAIN = 0.98       # equal held-out accuracy counts as better only with >= 2% lower loss
ACC_NOISE = 0.001      # held-out accuracy this much lower is noise...
CLEAR_LOSS_GAIN = 0.95 # ...when the loss is at least 5% lower
CONFIDENT_MARGIN = 0.10  # replay questions count toward agreement only if the old model's top answer led by this


@dataclass
class Batch:
    h: Any                 # mx.array [n, len, dims]: frozen encoder output
    attention_mask: Any
    marker_pos: Any
    marker_mask: Any
    qtype: Any
    target: Any            # [n] int, -1 = soft (replay)
    weight: Any            # [n] float
    soft: Any              # [n, k] float, zeros for hard rows
    act: Any               # [n] int: 1 act, 0 don't, -1 no label
    source: list[str]


def head_forward(model, h, attention_mask, marker_pos, marker_mask, qtype):
    """DecisionModel.__call__ from the encoder output on (laya_mlx/model.py)."""
    import mlx.core as mx

    h = h + model.type_emb(qtype)[:, None, :]
    h = model.head(h, attention_mask[:, None, None, :].astype(mx.bool_))
    markers = h[mx.arange(h.shape[0])[:, None], mx.maximum(marker_pos, 0)]
    logits = model.scorer(markers).squeeze(-1).astype(mx.float32)
    logits = mx.where(marker_mask, logits, -1e4)
    p = mx.stop_gradient(mx.softmax(logits, axis=-1))      # act features only feed the act head
    k = mx.maximum(marker_mask.sum(axis=-1), 2).astype(mx.float32)
    entropy = -(p * mx.log(mx.maximum(p, 1e-9))).sum(axis=-1) / mx.log(k)
    top = mx.sort(p, axis=-1)[:, -2:]
    features = mx.stack([top[:, 1], top[:, 1] - top[:, 0], entropy, k / 255.0], axis=-1)
    pooled = mx.concatenate([h[:, 0].astype(mx.float32), features], axis=-1)
    action = model.act_head(pooled.astype(model.act_head.layers[0].weight.dtype))
    return logits, action.astype(mx.float32)


def featurize(model, examples: list[Example], prepare: Callable[[Example], dict], pad_id: int,
              batch_size: int = 16, max_length: int | None = None) -> list[Batch]:
    """Tokenize, run the frozen encoder once, and keep what the head needs."""
    import mlx.core as mx
    from laya_mlx.agent import collate_items

    items = [(prepare(e), e) for e in examples]
    items.sort(key=lambda x: len(x[0]["ids"]))               # similar lengths -> less padding
    batches = []
    for start in range(0, len(items), batch_size):
        chunk = items[start:start + batch_size]
        b = collate_items([it for it, _ in chunk], pad_id, max_length=max_length)
        ids, mask = mx.array(b["input_ids"]), mx.array(b["attention_mask"])
        h = model.encoder(ids, mask)
        mx.eval(h)
        k = b["marker_mask"].shape[1]
        soft = np.zeros((len(chunk), k), dtype=np.float32)
        for i, (_, e) in enumerate(chunk):
            if e.soft:
                soft[i, : len(e.soft)] = e.soft[:k]
        batches.append(Batch(
            h=h, attention_mask=mask, marker_pos=mx.array(b["marker_pos"]), marker_mask=mx.array(b["marker_mask"]),
            qtype=mx.array(b["qtype"]),
            target=mx.array(np.array([e.target for _, e in chunk], dtype=np.int32)),
            weight=mx.array(np.array([e.weight for _, e in chunk], dtype=np.float32)),
            soft=mx.array(soft),
            act=mx.array(np.array([-1 if e.act is None else e.act for _, e in chunk], dtype=np.int32)),
            source=[e.source for _, e in chunk],
        ))
    return batches


class HeadTrainer:
    def __init__(self, model, lr: float = 1e-4, act_weight: float = 0.2, replay_weight: float = 1.0):
        import mlx.optimizers as optim

        self.model = model
        model.freeze()
        for part in (model.head, model.scorer, model.act_head):
            part.unfreeze()
        self.opt = optim.AdamW(learning_rate=lr, weight_decay=0.01)
        self.act_weight, self.replay_weight = act_weight, replay_weight

    def loss(self, model, b: Batch):
        import mlx.core as mx

        logits, action = head_forward(model, b.h, b.attention_mask, b.marker_pos, b.marker_mask, b.qtype)
        logp = logits - mx.logsumexp(logits, axis=-1, keepdims=True)
        hard = b.target >= 0
        ce = -mx.take_along_axis(logp, mx.maximum(b.target, 0)[:, None], axis=-1).squeeze(-1)
        kl = (b.soft * (mx.log(mx.maximum(b.soft, 1e-9)) - logp) * b.marker_mask).sum(axis=-1)
        per = mx.where(hard, ce, self.replay_weight * kl) * b.weight
        alogp = action - mx.logsumexp(action, axis=-1, keepdims=True)
        p_act = mx.exp(alogp[:, 0])
        act_loss = mx.where(b.act == 1, -alogp[:, 0],
                            mx.where(b.act == 0, -mx.log(mx.maximum(1 - p_act, 1e-6)), mx.zeros_like(p_act)))
        return (per.sum() + self.act_weight * act_loss.sum()) / mx.maximum(b.weight.sum(), 1e-6)

    def fit(self, batches: list[Batch], epochs: int = 4, seed: int = 0) -> list[float]:
        import mlx.core as mx
        import mlx.nn as nn

        step = nn.value_and_grad(self.model, self.loss)
        rng = np.random.default_rng(seed)
        history = []
        for _ in range(epochs):
            total = 0.0
            for i in rng.permutation(len(batches)):
                value, grads = step(self.model, batches[i])
                self.opt.update(self.model, grads)
                mx.eval(self.model.trainable_parameters(), self.opt.state)
                total += float(value)
            history.append(total / max(1, len(batches)))
        return history

    def probabilities(self, batches: list[Batch]) -> list[np.ndarray]:
        import mlx.core as mx

        out = []
        for b in batches:
            logits, _ = head_forward(self.model, b.h, b.attention_mask, b.marker_pos, b.marker_mask, b.qtype)
            out.append(np.asarray(mx.softmax(logits, axis=-1)))
        return out

    def evaluate(self, batches: list[Batch], only: str | None = None) -> dict:
        """Accuracy and loss on hard rows (optionally of one source); agreement on replay rows."""
        n = correct = 0
        loss = 0.0
        agree = replay = 0
        for b, p in zip(batches, self.probabilities(batches)):
            target, soft = np.asarray(b.target), np.asarray(b.soft)
            for i in range(len(target)):
                if target[i] >= 0:
                    if only and b.source[i] != only:
                        continue
                    n += 1
                    correct += int(p[i].argmax() == target[i])
                    loss += -float(np.log(max(p[i][target[i]], 1e-9)))
                elif not only:
                    # only questions the old model was sure about count: when it was ~50/50, any
                    # change flips its top answer without anything having been forgotten
                    top2 = np.sort(soft[i][soft[i] > 0])[-2:]
                    if len(top2) == 2 and top2[1] - top2[0] < CONFIDENT_MARGIN:
                        continue
                    replay += 1
                    agree += int(p[i].argmax() == soft[i].argmax())
        return {"n": n, "acc": correct / n if n else 0.0, "loss": loss / n if n else 0.0,
                "replay": replay, "replay_agree": agree / replay if replay else 1.0}

    def fill_soft_targets(self, batches: list[Batch]) -> None:
        """Replay rows learn to keep answering like the starting model."""
        import mlx.core as mx

        for b, p in zip(batches, self.probabilities(batches)):
            soft = np.asarray(b.soft).copy()
            target = np.asarray(b.target)
            for i in range(len(target)):
                if target[i] < 0:
                    soft[i] = p[i]
            b.soft = mx.array(soft)

    def trainable_weights(self) -> dict:
        from mlx.utils import tree_flatten

        return dict(tree_flatten(self.model.trainable_parameters()))


def accept(base: dict, new: dict) -> tuple[bool, str]:
    if new["replay_agree"] < REPLAY_AGREE:
        return False, f"forgot general skills (replay agreement {new['replay_agree']:.0%})"
    if new["acc"] > base["acc"]:
        return True, f"held-out accuracy {base['acc']:.0%} -> {new['acc']:.0%}"
    if new["acc"] == base["acc"] and new["loss"] < base["loss"] * LOSS_GAIN:
        return True, f"same accuracy ({new['acc']:.0%}), loss {base['loss']:.3f} -> {new['loss']:.3f}"
    # per-example accuracy is mostly easy "no" answers and moves by noise; a clearly better-calibrated
    # head that is no worse than ~1 example in 1000 counts (the benchmark decides before it's used)
    if new["acc"] >= base["acc"] - ACC_NOISE and new["loss"] < base["loss"] * CLEAR_LOSS_GAIN:
        return True, (f"held-out accuracy {base['acc']:.1%} -> {new['acc']:.1%} (within noise), "
                      f"loss {base['loss']:.3f} -> {new['loss']:.3f}")
    return False, f"no better on held-out ({base['acc']:.0%} -> {new['acc']:.0%})"


def train(model, examples: list[Example], prepare: Callable[[Example], dict], pad_id: int, *,
          adapters: Adapters | None = None, epochs: int = 4, lr: float = 1e-4, max_length: int | None = None,
          save: bool = True, replay_weight: float = 1.0) -> dict:
    """Split, featurize, measure the weights in use, train, measure again, keep only if better."""
    import mlx.core as mx

    t0 = time.perf_counter()
    train_set, test_set = split(examples)
    hard_train = sum(e.target >= 0 for e in train_set)
    hard_test = sum(e.target >= 0 for e in test_set)
    if hard_train < MIN_TRAIN or hard_test < MIN_HELDOUT:
        return {"accepted": False, "version": None, "reason": f"not enough examples yet ({hard_train} to learn from, "
                f"{hard_test} to test on)", "train": hard_train, "heldout": hard_test}

    trainer = HeadTrainer(model, lr=lr, replay_weight=replay_weight)
    train_b = featurize(model, train_set, prepare, pad_id, max_length=max_length)
    test_b = featurize(model, test_set, prepare, pad_id, max_length=max_length)
    trainer.fill_soft_targets(train_b)
    trainer.fill_soft_targets(test_b)
    start = {k: np.array(v) for k, v in trainer.trainable_weights().items()}
    base = trainer.evaluate(test_b)
    base_log = trainer.evaluate(train_b + test_b, only="log")
    history = trainer.fit(train_b, epochs=epochs)
    new = trainer.evaluate(test_b)
    new_log = trainer.evaluate(train_b + test_b, only="log")
    ok, reason = accept(base, new)
    result = {"accepted": ok, "version": None, "reason": reason, "base": base, "new": new,
              "decision_log": {"base": base_log, "new": new_log}, "loss_history": history,
              "train": hard_train, "heldout": hard_test, "seconds": round(time.perf_counter() - t0, 1)}
    if ok and save:
        adapters = adapters or Adapters()
        name = adapters.next_name()
        adapters.folder.mkdir(parents=True, exist_ok=True)
        weights = {k: v.astype(mx.float16) for k, v in trainer.trainable_weights().items()}
        mx.save_safetensors(str(adapters.path(name)), weights)
        adapters.record(name, {k: v for k, v in result.items() if k != "loss_history"})
        result["version"] = name
    elif not ok:
        model.update(_unflatten({k: mx.array(v) for k, v in start.items()}))   # leave the model as it was
    return result


def _unflatten(flat: dict):
    from mlx.utils import tree_unflatten

    return tree_unflatten(list(flat.items()))


def agent_prepare(agent) -> Callable[[Example], dict]:
    def prepare(e: Example) -> dict:
        items, _ = agent.prepare(e.state, {"q": e.question})
        return items[0]
    return prepare


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, action="append", default=[], help="examples JSONL (repeatable)")
    ap.add_argument("--from-log", action="store_true", help="add examples from the decision log")
    ap.add_argument("--no-replay", action="store_true")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--replay-weight", type=float, default=1.0,
                    help="how strongly to keep the old answers on general questions (raise if training forgets)")
    ap.add_argument("--model", default=None)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(name)s: %(message)s")

    import warnings

    import laya_mlx

    from ..actor.log import DecisionLog
    from ..models.laya import MODEL_ID

    examples: list[Example] = []
    for path in args.data:
        examples += load(path)
    if args.from_log:
        examples += from_log(DecisionLog().read())
    if not args.no_replay:
        examples += [Example(s, q, -1, source="replay", group=g) for s, q, g in replay_questions()]

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        agent = laya_mlx.load(args.model or MODEL_ID, dtype="float32")
    adapters = Adapters()
    if current := adapters.current_weights():                 # continue from the weights in use
        import mlx.core as mx
        # adapters are saved as float16; training them in float16 underflows AdamW's epsilon and
        # the first update turns every weight into NaN, so train in the model's float32
        agent.model.load_weights([(k, v.astype(mx.float32)) for k, v in mx.load(str(current)).items()],
                                 strict=False)
    log.info("training on %d examples (%d replay)", len(examples), sum(e.source == "replay" for e in examples))
    result = train(agent.model, examples, agent_prepare(agent), agent.tok.pad_token_id, adapters=adapters,
                   epochs=args.epochs, lr=args.lr, max_length=agent.cfg.get("max_len", 512),
                   replay_weight=args.replay_weight)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
