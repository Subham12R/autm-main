"""Kev (Jared Palmer, Apache-2.0): every decision Autm makes, on this Mac, zero-shot.

Kev is a small decision model on a Qwen3.5 base: a rank-16 LoRA adapter plus a pointer head. It reads a
state and typed questions and returns a probability for every option of every question, in one prefill:
no text is generated, so a decision costs a forward pass, not a reply (Kev-0.8B: ~150 ms for five
questions on an M5; Kev-4B: ~720 ms). Writing is the writer's job (models/local.py).

This is the inference half of github.com/jaredpalmer/kev (kev/model.py `encode`/`rows_of`/`PointerHead`,
kev/mlx_model.py, kev/api.py `render`/`to_record`) on MLX alone, so Autm doesn't ship torch:
  - the state runs once into an mlx-lm prompt cache; each question runs as its own row on a copy of it
    (Qwen3.5's DeltaNet layers can't take Kev's packed mask, so this is the form Kev serves too)
  - the pointer head scores each option's `</opt>` hidden state against the question's `<decide>` one,
    divided by the temperature the checkpoint carries (calibrated probabilities)
  - head.pt is read without torch (`read_torch_file`): only tensors, numbers and strings are rebuilt

Weights: the Kev adapter and its Qwen3.5 base from the Hub (pinned to the Kev 1.0 tag), the adapter folded
into the base one tensor at a time. Kev-0.8B on Macs under 24 GB, Kev-4B above; AUTM_KEV_MODEL overrides.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import pickle
import re
import time
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np

from .base import ModelWorker
from .decider import Decider, hashed_vectors

log = logging.getLogger("autm.kev")

MODELS = {"kev-0.8b": "jaredpalmer/kev-0.8b", "kev-4b": "jaredpalmer/kev-4b"}
REVISION = "v1.0"                    # the Kev 1.0 release tag on each repo
BIG_MAC_GB = 24                      # Kev-4B (8.4 GB in bf16) from here up
FILES = ["*.json", "*.safetensors", "*.pt", "*.txt", "*.jinja"]
# rarely used Qwen special tokens Kev reuses as its delimiters: <state>, <q>, <opt>, </opt>, <decide>
SPECIAL = ["<|fim_prefix|>", "<|fim_middle|>", "<|box_start|>", "<|box_end|>", "<|fim_suffix|>"]
MAX_STATE = 8192                     # Kev's validated context; longer states keep their first 8,192 tokens
PREFILL_CHUNK = 1024                 # state tokens per prefix pass (Kev measured: same time, lower peak)
CACHE_LIMIT = 1 << 30                # MLX keeps a buffer per request shape; Kev's measured cap


def default_model(memory_gb: float | None = None) -> str:
    if os.environ.get("AUTM_KEV_MODEL"):
        return os.environ["AUTM_KEV_MODEL"]
    gb = memory_gb if memory_gb is not None else physical_memory_gb()
    return "kev-4b" if gb >= BIG_MAC_GB else "kev-0.8b"


def physical_memory_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (ValueError, OSError, AttributeError):
        return 16.0


# MARK: request -> tokens (kev/api.py, kev/model.py)

def render(v: Any, indent: int = 0) -> str:
    """str | object | array as the text Kev reads; field names are kept as labels."""
    pad = "  " * indent
    if v is None:
        return ""
    if isinstance(v, (str, int, float, bool)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "\n".join(f"{pad}- {render(x, indent + 1).lstrip()}" for x in v)
    return "\n".join(f"{pad}{k}:\n{render(x, indent + 1)}" if isinstance(x, (dict, list, tuple)) else f"{pad}{k}: {render(x)}"
                     for k, x in v.items())


def option_text(name: str, desc: Any) -> str:
    return name if desc is None or desc == "" else f"{name}: {render(desc)}"


def options_of(q: dict) -> tuple[list[str], list[str]]:
    """(keys answers are reported under, option texts Kev reads) for one question."""
    if q.get("type") == "choice":
        c = q.get("criteria") or []
        if isinstance(c, dict):
            return [str(k) for k in c], [option_text(str(k), v) for k, v in c.items()]
        labels = [str(x) for x in c]
        return labels, labels
    c = q.get("criteria") or {}
    return ["false", "true"], [option_text("no", c.get("false")), option_text("yes", c.get("true"))]


_SPECIAL_RE = re.compile(r"<\|([A-Za-z0-9_]+)\|>")


def user_tokens(tok: Any, text: str) -> list[int]:
    """Caller text can never become a delimiter or control token: `<|name|>` is rewritten first."""
    return tok(_SPECIAL_RE.sub(r"<¦\1¦>", text), add_special_tokens=False).input_ids


def encode(tok: Any, state: str, questions: list[tuple[str, list[str]]],
           max_state: int = MAX_STATE) -> tuple[list[int], list[tuple[list[int], int, list[int]]]]:
    """(state ids, one row per question: its ids, the <decide> offset, each option's </opt> offset).

    A row is [<q> instructions <opt> option </opt>... <decide>]; fed after the state it sees exactly what
    Kev's packed form lets that question see, at the same positions."""
    state_ids = user_tokens(tok, state)
    if len(state_ids) + 1 > max_state:
        log.info("state of %d tokens cut to %d", len(state_ids) + 1, max_state)
    s_id, q_id, o_id, c_id, d_id = (tok.convert_tokens_to_ids(t) for t in SPECIAL)
    S = [s_id] + state_ids[: max_state - 1]
    rows = []
    for instr, options in questions:
        ids = [q_id] + user_tokens(tok, instr)
        ends = []
        for o in options:
            ids += [o_id] + user_tokens(tok, o) + [c_id]
            ends.append(len(ids) - 1)
        ids.append(d_id)
        rows.append((ids, len(ids) - 1, ends))
    return S, rows


# MARK: head.pt without torch

class _Stub:
    """Anything in head.pt that isn't a tensor, number, string or container (it's never read)."""

    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    def __setstate__(self, state: Any) -> None:
        pass

    def __call__(self, *a: Any, **k: Any) -> "_Stub":
        return _Stub()


_DTYPES = {"FloatStorage": np.float32, "DoubleStorage": np.float64, "HalfStorage": np.float16,
           "BFloat16Storage": "bfloat16", "LongStorage": np.int64, "IntStorage": np.int32, "ShortStorage": np.int16,
           "CharStorage": np.int8, "ByteStorage": np.uint8, "BoolStorage": np.bool_}


def _rebuild_tensor(storage: np.ndarray, offset: int, size: tuple, stride: tuple, *_: Any) -> np.ndarray:
    if not size:
        return storage[offset:offset + 1].reshape(()).copy()
    item = storage.itemsize
    return np.lib.stride_tricks.as_strided(storage[offset:], shape=tuple(size),
                                           strides=tuple(s * item for s in stride)).copy()


def read_torch_file(path: str | Path) -> Any:
    """A torch.save zip archive as plain Python: tensors become numpy arrays. Only the classes needed to
    rebuild tensors and containers are honoured; everything else loads as an inert stub (no code runs)."""
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        pkl = next(n for n in names if n.endswith("data.pkl"))
        root = pkl[: -len("data.pkl")]
        storages: dict[str, np.ndarray] = {}

        def storage(kind: Any, key: str) -> np.ndarray:
            if key not in storages:
                raw = zf.read(f"{root}data/{key}")
                dt = _DTYPES.get(kind if isinstance(kind, str) else getattr(kind, "__name__", ""), np.float32)
                if dt == "bfloat16":
                    storages[key] = (np.frombuffer(raw, np.uint16).astype(np.uint32) << 16).view(np.float32)
                else:
                    storages[key] = np.frombuffer(raw, dt)
            return storages[key]

        class Reader(pickle.Unpickler):
            def find_class(self, module: str, name: str) -> Any:
                if module == "torch._utils" and name in ("_rebuild_tensor_v2", "_rebuild_tensor"):
                    return _rebuild_tensor
                if module == "torch._utils" and name == "_rebuild_parameter":
                    return lambda data, *_: data
                if module == "torch" and name.endswith("Storage"):
                    return name
                if module == "collections" and name == "OrderedDict":
                    return OrderedDict
                if module == "builtins" and name in ("set", "frozenset", "tuple", "list", "dict", "slice"):
                    return {"set": set, "frozenset": frozenset, "tuple": tuple, "list": list, "dict": dict,
                            "slice": slice}[name]
                return _Stub

            def persistent_load(self, pid: Any) -> Any:
                # ('storage', storage type, key, location, numel)
                if isinstance(pid, tuple) and pid and pid[0] == "storage":
                    kind = pid[1]
                    if not isinstance(kind, str) and not hasattr(kind, "__name__"):
                        kind = getattr(kind, "dtype", "FloatStorage")
                    return storage(kind, str(pid[2]))
                raise pickle.UnpicklingError(f"unknown persistent id {pid!r}")

        import io
        return Reader(io.BytesIO(zf.read(pkl))).load()


# MARK: the model

class PointerHead:
    """logits = k(h_opts) · q(h_decide) / sqrt(dp) / T, in float32 (kev/model.py PointerHead, eval mode)."""

    def __init__(self, state: dict, temperature: float):
        self.qw, self.qb = np.asarray(state["q.weight"], np.float32), np.asarray(state["q.bias"], np.float32)
        self.kw, self.kb = np.asarray(state["k.weight"], np.float32), np.asarray(state["k.bias"], np.float32)
        self.scale = 1 / math.sqrt(self.qw.shape[0])
        self.temperature = float(temperature or 1.0)

    def probs(self, h_decide: np.ndarray, h_opts: np.ndarray) -> np.ndarray:
        q = h_decide @ self.qw.T + self.qb
        k = h_opts @ self.kw.T + self.kb
        z = (k @ q) * self.scale / self.temperature
        z = np.exp(z - z.max())
        return z / z.sum()


def merge_lora(lm: Any, adapter_dir: Path) -> int:
    """Fold the PEFT adapter into the weights as Kev does (W + B·A·alpha/r in fp32, one rounding), one tensor
    at a time and swapped in at once, so the peak stays near the weights (Kev's own merge holds two copies)."""
    import mlx.core as mx
    from mlx.utils import tree_flatten

    cfg = json.loads((adapter_dir / "adapter_config.json").read_text())
    if cfg.get("trainable_token_indices"):
        raise ValueError("this Kev checkpoint trains token embeddings; it needs Kev's torch backend")
    alpha = cfg["lora_alpha"] / (cfg["r"] ** 0.5 if cfg.get("use_rslora") else cfg["r"])
    weights = mx.load(str(adapter_dir / "adapter_model.safetensors"))
    params = dict(tree_flatten(lm.parameters()))
    n = 0
    with mx.stream(mx.cpu):       # the GPU's fp32 matmul is a reduced-precision fast path; the merge must be exact
        for name in [k for k in weights if k.endswith(".lora_A.weight")]:
            stem = name[: -len(".lora_A.weight")]
            target = stem.replace("base_model.model.", "language_model.model.", 1) + ".weight"
            if target not in params:
                raise ValueError(f"adapter tensor {stem} has no weight in the model (looked for {target})")
            base = params.pop(target)
            delta = (weights[stem + ".lora_B.weight"].astype(mx.float32) @ weights[name].astype(mx.float32)) * alpha
            merged = (base.astype(mx.float32) + delta).astype(base.dtype)
            mx.eval(merged)
            lm.load_weights([(target, merged)], strict=False)
            del base, delta, merged
            n += 1
    del params, weights
    mx.clear_cache()
    return n


class KevModel:
    """Loaded Kev: tokenizer, the mlx-lm Qwen3.5 backbone with the adapter merged, and the pointer head."""

    def __init__(self, tok: Any, lm: Any, head: PointerHead, name: str = "kev"):
        self.tok, self.lm, self.head, self.name = tok, lm, head, name
        self.text = lm.language_model.model                    # embeddings -> layers -> final norm

    @classmethod
    def load(cls, name: str) -> "KevModel":
        import mlx.core as mx
        from huggingface_hub import snapshot_download
        from mlx_lm.utils import load_model
        from transformers import AutoTokenizer

        repo, _, revision = MODELS.get(name, name).partition("@")
        t = time.perf_counter()
        ck = Path(snapshot_download(repo, revision=revision or REVISION, allow_patterns=FILES))
        meta = read_torch_file(ck / "head.pt")
        if meta.get("weights", "lora") != "lora" or not (ck / "adapter_config.json").exists():
            raise ValueError(f"{repo}: only Kev's adapter checkpoints run here")
        base = Path(snapshot_download(meta["base"], revision=meta.get("base_revision"), allow_patterns=FILES))
        mx.set_cache_limit(CACHE_LIMIT)
        lm = load_model(base)[0]
        if "lm_head" in lm.language_model:                       # Kev reads hidden states; the LM head is never used
            del lm.language_model["lm_head"]
        merged = merge_lora(lm, ck)
        lm.eval()
        tok = AutoTokenizer.from_pretrained(str(base))
        head = PointerHead(meta["head"], meta.get("temperature", 1.0))
        log.info("%s loaded in %.1fs (%d tensors merged, T=%.2f)", repo, time.perf_counter() - t, merged, head.temperature)
        return cls(tok, lm, head, name)

    def _prefix(self, state_ids: list[int]) -> list:
        import mlx.core as mx
        from mlx_lm.models.cache import make_prompt_cache

        cache = make_prompt_cache(self.lm)
        for start in range(0, len(state_ids), PREFILL_CHUNK):
            self.text(mx.array([state_ids[start:start + PREFILL_CHUNK]], dtype=mx.int32), cache=cache)
            mx.eval([c.state for c in cache])
        return cache

    def probs(self, state: str, questions: list[tuple[str, list[str]]]) -> list[np.ndarray]:
        """One probability vector per question, over its options in order."""
        import mlx.core as mx

        state_ids, rows = encode(self.tok, state, questions)
        cache = self._prefix(state_ids)
        out = []
        for ids, decide, opts in rows:
            branch = [type(c).merge([c]) for c in cache]          # a copy: the state cache stays as it was
            h = self.text(mx.array([ids], dtype=mx.int32), cache=branch)[0]
            picked = np.asarray(h[mx.array([decide, *opts], dtype=mx.int32)].astype(mx.float32))
            out.append(self.head.probs(picked[0], picked[1:]))
        return out


class KevDecider(Decider):
    """The `Decider` on Kev, on the one MLX thread. Screenshots aren't read (Kev takes text); the
    on-screen text and element labels in the state are what it decides from."""

    def __init__(self, worker: ModelWorker, model: str | None = None):
        self.worker = worker
        self.embedder = self
        self.model_name = model or default_model()
        self.model: KevModel | None = None
        self.ready = asyncio.Event()
        self.calls = 0

    @property
    def label(self) -> str:
        return self.model_name

    async def load(self) -> None:
        if self.ready.is_set():
            return
        self.model = await self.worker.run(KevModel.load, self.model_name)
        await self.worker.run(self.model.probs, "warm up", [("Ready?", ["no", "yes"])])   # first call compiles
        self.ready.set()
        log.info("%s ready", self.model_name)

    async def predict(self, state: dict | str, questions: dict, images: list | None = None) -> dict:
        await self.ready.wait()
        t = time.perf_counter()
        r = await self.worker.run(self._predict_sync, state, questions)
        self.calls += 1
        log.info("%s decided %s in %.0fms", self.model_name, ",".join(questions)[:60], (time.perf_counter() - t) * 1000)
        return r

    def _predict_sync(self, state: dict | str, questions: dict) -> dict:
        assert self.model is not None
        ids, keys, asked = list(questions), [], []
        for qid in ids:
            q = questions[qid]
            k, opts = options_of(q)
            keys.append(k)
            asked.append((render(q.get("instructions")), opts))
        probs = self.model.probs(render(state), asked)
        return {"answers": {qid: answer(questions[qid], k, p) for qid, k, p in zip(ids, keys, probs)}}

    async def embed(self, texts: list[str]):
        return hashed_vectors(texts)


def answer(q: dict, keys: list[str], p: np.ndarray) -> dict:
    """Kev's probabilities in the shape callers read (`noul`; `choice` with `answer_confidence` = P(choice))."""
    if q.get("type") != "choice":
        return {"noul": float(p[1])}
    probs: dict[str, float] = {}
    for k, v in zip(keys, p):
        probs[k] = probs.get(k, 0.0) + float(v)
    best = max(probs, key=probs.get)
    return {"choice": best, "answer_confidence": probs[best], "confidence": probs[best], "probabilities": probs}
