"""Fine-tune Needle with the Laya recipe: `python -m autm.learn.needle_train [--epochs 4] [--lr 1e-4]`.

  1. data      learn/needle_data.py from the same synth sets, decision log, flows and tool phrasings
  2. train     `needle finetune` (LoRA, JAX) with Laya's hyperparameters: 4 epochs, lr 1e-4, batch 16
  3. export    `needle build --lora` -> a 4-bit .cact
  4. gate      score the weights in use and the new ones on the held-out set (learn/needle_eval.py, each
               in its own process: the engine can't unload a tuned .cact). Keep the new ones only if
               held-out tool-call accuracy is higher and no question kind drops by more than REGRESS,
               like train.accept (higher held-out accuracy, no forgetting)
  5. keep      <data>/needle-adapters/vN.cact + vN.json, `current` -> vN; the backend loads it next start

Training needs the [train] extra (JAX, flax, optax), which the app doesn't ship: point --needle at a
`needle` CLI from a venv that has it (default: `needle` on PATH). Prints one JSON line at the end.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .adapters import Adapters

REGRESS = 0.05           # a question kind may not lose more than 5 points (Laya: replay agreement >= 95%)


def run(cmd: list[str], cwd: Path) -> None:
    env = dict(os.environ, NEEDLE_TELEMETRY="0", DO_NOT_TRACK="1")
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def evaluate(heldout: Path, weights: Path | None, out: Path) -> dict:
    cmd = [sys.executable, "-m", "autm.learn.needle_eval", "--data", str(heldout), "--out", str(out)]
    if weights is not None:
        cmd += ["--weights", str(weights)]
    run(cmd, Path(__file__).resolve().parents[2])
    return json.loads(out.read_text())


def accept(base: dict, new: dict) -> tuple[bool, str]:
    b, n = base["tool_call_accuracy"] or 0, new["tool_call_accuracy"] or 0
    for k, v in base["by_kind"].items():
        nv = new["by_kind"].get(k, {}).get("acc", 0)
        if nv < v["acc"] - REGRESS:
            return False, f"{k} dropped {v['acc']:.0%} -> {nv:.0%}"
    if n > b:
        return True, f"held-out tool-call accuracy {b:.1%} -> {n:.1%}"
    return False, f"no better on held-out ({b:.1%} -> {n:.1%})"


def main(argv: list[str] | None = None) -> None:
    from ..actor.log import data_dir

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--needle", default=shutil.which("needle") or "needle", help="needle CLI with the [train] extra")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--layers", type=int, default=20)
    ap.add_argument("--skip-train", action="store_true", help="reuse an adapter already in <work>/ckpt")
    a = ap.parse_args(argv)

    work = data_dir() / "needle"
    from . import needle_data
    train, held = needle_data.build(data_dir() / "synth" / "synth-train.jsonl", data_dir() / "synth" / "synth-heldout.jsonl")
    needle_data.write(train, work / "needle-train.jsonl")
    needle_data.write(held, work / "needle-heldout.jsonl")

    lora = work / "ckpt" / "needle-autm-lora.safetensors"
    if not a.skip_train:
        run([a.needle, "finetune", "needle-train.jsonl", "--epochs", str(a.epochs), "--lr", str(a.lr),
             "--batch-size", str(a.batch_size), "--val-split", "0.1", "--checkpoint-dir", "ckpt", "--out", str(lora)], work)
    cact = work / "ckpt" / "needle-autm.cact"
    base_ckpt = work / "ckpt" / "needle3.safetensors"
    run([a.needle, "build", str(base_ckpt), "--lora", str(lora), "--layers", str(a.layers), "--out", str(cact)], work)

    ad = Adapters(data_dir() / "needle-adapters", suffix=".cact")
    cur, cur_path = ad.current, ad.current_weights()
    (work / "eval").mkdir(parents=True, exist_ok=True)
    base = evaluate(work / "needle-heldout.jsonl", cur_path, work / "eval" / f"{cur}.json")
    new = evaluate(work / "needle-heldout.jsonl", cact, work / "eval" / "candidate.json")
    ok, reason = accept(base, new)
    result = {"accepted": ok, "version": None, "reason": reason,
              "base": {k: base[k] for k in ("tool_call_accuracy", "task_success", "by_kind")},
              "new": {k: new[k] for k in ("tool_call_accuracy", "task_success", "by_kind")}}
    if ok:
        name = ad.next_name()
        ad.folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cact, ad.path(name))
        ad.record(name, {k: v for k, v in result.items() if k != "version"})
        ad.set_current(name)
        result["version"] = name
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
