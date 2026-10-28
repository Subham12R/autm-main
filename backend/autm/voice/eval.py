"""Voice eval: word error rate and end-to-end tool calls, per speech engine, voice vs. typed.

    python -m autm.voice.eval synth   [--n 60]     speak held-out prompts with several voices and speeds,
                                                   then augment (noise, phone-quality mic, quiet/clipped)
    python -m autm.voice.eval record  [--n 15]     you read prompts aloud (ffmpeg, default mic): your held-out set
    python -m autm.voice.eval run     [--engines apple,whisper]
                                                   transcribe every clip, score WER, send each transcript to
                                                   Autm's tool selector; the typed prompt is the
                                                   baseline. WER is scored on what the engine wrote and
                                                   again after the dictation cleanup (voice/pipeline.py).
                                                   Writes <data>/voice-eval/report.json + .md

Prompts are the held-out phrasings (learn/flows.py and each tool's held-out examples),
and the tool-call check is Autm's own tool selector (exact phrases, then Kev) on what each engine heard:
did the same tool get picked as for the typed request.
Speech is made with macOS `say` (on this Mac, no download): US, UK, Irish, Australian, South African and Indian voices at
three speeds. Your own voice goes in <data>/voice-eval/real/: <name>.wav (16 kHz mono) + <name>.txt (what
you said); those clips are scored separately and never used for anything else (held out).

Apple Speech is the app's own module (SpeechAnalyzer, scripts/apple_stt.swift, built on first run).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np


RATE = 16000
# natural-sounding voices only (Albert, Fred, Ralph are novelty voices nobody speaks like)
VOICES = ["Samantha (English (US))", "Kathy", "Eddy (English (US))", "Flo (English (US))", "Daniel (English (UK))",
          "Moira (English (Ireland))", "Karen", "Tessa (English (South Africa))", "Rishi (English (India))", "Aman"]
SPEEDS = [150, 190, 230]                        # words per minute
AUGMENTS = ["clean", "noise-20db", "noise-10db", "phone", "quiet-clipped"]
KINDS = ("flow", "tool pick", "tool args", "routing")
ROOT = Path(__file__).resolve().parents[3]


def data() -> Path:
    from ..actor.log import data_dir
    return data_dir() / "voice-eval"


# MARK: audio

def read(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1, f"{path}: needs 16 kHz mono"
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


def write(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


def augment(x: np.ndarray, how: str, rng: np.random.Generator) -> np.ndarray:
    if how.startswith("noise"):
        snr = float(re.search(r"\d+", how).group())
        # pink-ish noise (a room, a fan): white noise through a one-pole low-pass
        white = rng.standard_normal(len(x)).astype(np.float32)
        pink = np.empty_like(white)
        acc = 0.0
        for i, v in enumerate(white):
            acc = 0.97 * acc + 0.03 * v
            pink[i] = acc
        sig = float(np.sqrt(np.mean(x ** 2)) or 1e-4)
        noise = pink / (np.sqrt(np.mean(pink ** 2)) or 1) * sig / (10 ** (snr / 20))
        return x + noise
    if how == "phone":                       # 8 kHz narrowband mic, then back to 16 kHz
        down = x[::2]
        kernel = np.ones(3, dtype=np.float32) / 3
        down = np.convolve(down, kernel, mode="same")
        return np.repeat(down, 2)[: len(x)]
    if how == "quiet-clipped":               # far from the mic, cheap preamp
        return np.clip(x * 0.25 * 3.5, -0.3, 0.3)
    return x


def say(text: str, voice: str, wpm: int, out: Path) -> None:
    subprocess.run(["say", "-v", voice, "-r", str(wpm), "-o", str(out), "--data-format=LEI16@16000", text],
                   check=True, capture_output=True)


# MARK: corpus

def prompts(n: int, seed: int = 0) -> list[dict]:
    """Held-out command phrasings with the tool they should reach, balanced between whole flows and tools."""
    from ..learn.flows import FLOWS
    from ..learn.tool_data import decider_tools, phrasings
    rows = [{"query": t, "kind": "flow", "expect": f.steps[0][0]} for f in FLOWS for t in f.heldout]
    rows += [{"query": t, "kind": "tool pick", "expect": tool.name} for tool in decider_tools() for t in phrasings(tool)[1]]
    rows = [r for r in rows if 2 <= len(r["query"].split()) <= 20]
    rng = random.Random(seed)
    rng.shuffle(rows)
    flows = [r for r in rows if r["kind"] == "flow"]
    tools = [r for r in rows if r["kind"] != "flow"]
    out: list[dict] = []
    while len(out) < n and (flows or tools):
        for pool in (flows, tools):
            if pool and len(out) < n:
                out.append(pool.pop())
    return out


def synth(n: int, seed: int = 0) -> list[dict]:
    rng = random.Random(seed)
    nrng = np.random.default_rng(seed)
    folder = data() / "synth"
    folder.mkdir(parents=True, exist_ok=True)
    installed = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    voices = [v for v in VOICES if v.split(" (")[0] in installed] or ["Samantha"]
    items = []
    for i, r in enumerate(prompts(n, seed)):
        voice, wpm, how = rng.choice(voices), rng.choice(SPEEDS), AUGMENTS[i % len(AUGMENTS)]
        raw = folder / f"{i:03d}-raw.wav"
        say(r["query"], voice, wpm, raw)
        clip = folder / f"{i:03d}.wav"
        write(clip, augment(read(raw), how, nrng))
        raw.unlink()
        items.append({"id": f"{i:03d}", "wav": str(clip), "text": r["query"], "voice": voice, "wpm": wpm,
                      "augment": how, "kind": r["kind"], "expect": r["expect"]})
    (folder / "manifest.jsonl").write_text("".join(json.dumps(x) + "\n" for x in items))
    return items


def record(n: int, seconds: float = 5.0) -> int:
    """Show a prompt, record you saying it (Enter to start, stops after `seconds`), save it held out."""
    folder = data() / "real"
    folder.mkdir(parents=True, exist_ok=True)
    have = len(list(folder.glob("*.wav")))
    done = 0
    for r in prompts(n, seed=7):
        name = f"me-{have + done:03d}"
        input(f"\nSay: “{r['query']}”   (Enter to record {seconds:.0f} s, Ctrl-C to stop) ")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "avfoundation", "-i", ":default", "-t", str(seconds),
                        "-ac", "1", "-ar", str(RATE), "-y", str(folder / f"{name}.wav")], check=True)
        (folder / f"{name}.txt").write_text(r["query"] + "\n")
        (folder / f"{name}.json").write_text(json.dumps({"expect": r["expect"]}))
        done += 1
    return done


def real() -> list[dict]:
    """Your recordings: <name>.wav + <name>.txt (+ optional <name>.json with tools/answers)."""
    folder = data() / "real"
    out = []
    for wav in sorted(folder.glob("*.wav")) if folder.is_dir() else []:
        txt = wav.with_suffix(".txt")
        if not txt.exists():
            continue
        item = {"id": f"real:{wav.stem}", "wav": str(wav), "text": txt.read_text().strip(), "augment": "real",
                "voice": "you", "kind": "real"}
        if (meta := wav.with_suffix(".json")).exists():
            item.update(json.loads(meta.read_text()))
        out.append(item)
    return out


# MARK: scoring

def words(s: str) -> list[str]:
    """Whisper-style normalising: case, punctuation, "40%" = "40 percent", "to-do" = "to do", spelled numbers."""
    s = s.lower().replace("’", "'").replace("%", " percent").replace("-", " ")
    s = re.sub(r"[^\w\s']", " ", s)
    return [NUMBERS.get(w, w) for w in s.split()]


NUMBERS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
NUMBERS.update({"fifteen": "15", "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60",
                "ninety": "90", "hundred": "100"})


def wer(ref: str, hyp: str) -> tuple[int, int]:
    """(edits, reference words): word-level Levenshtein."""
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)], len(r)


def apple(paths: list[str]) -> dict[str, dict]:
    exe = ROOT / "build" / "apple_stt"
    if not exe.exists():
        exe.parent.mkdir(exist_ok=True)
        subprocess.run(["swiftc", "-O", str(ROOT / "scripts" / "apple_stt.swift"), "-o", str(exe)], check=True)
    out = subprocess.run([str(exe), *paths], capture_output=True, text=True, check=True).stdout
    return {d["path"]: {"text": d.get("text", ""), "ms": d.get("ms"), "confidence": None}
            for d in map(json.loads, out.splitlines())}


def whisper(paths: list[str], terms: list[str]) -> dict[str, dict]:
    """Whisper small as the app runs it: the audio check, the context prompt, then the model."""
    import time

    from .stt import _local_sync
    out = {}
    for p in paths:
        t = time.perf_counter()
        h = _local_sync(p, None, terms, "en", None)
        out[p] = {"text": h.text, "confidence": h.confidence, "quality": h.quality,
                  "ms": round((time.perf_counter() - t) * 1000)}
    return out


async def tool_calls(items: list[dict], texts: dict[str, str], decider) -> dict[str, bool]:
    """Autm's selector (exact phrases, then Kev) on each text: did it reach the expected tool?"""
    from ..agent.loop import DECIDER_TOOLS
    from ..tools import select

    async def pick(text: str) -> str | None:
        p = select.by_rule(text) or await select.by_decider(decider, text, DECIDER_TOOLS, gemma=None)
        return p.tool.name if p else None

    return {it["id"]: (await pick(texts[it["id"]] or " ")) == it["expect"] for it in items if it.get("expect")}


async def run(engines: list[str], terms: list[str]) -> dict:
    from . import pipeline
    decider = await _decider()
    folder = data()
    items = [json.loads(x) for x in (folder / "synth" / "manifest.jsonl").read_text().splitlines() if x] + real()
    paths = [it["wav"] for it in items]
    heard: dict[str, dict[str, dict]] = {}
    for e in engines:
        res = apple(paths) if e == "apple" else whisper(paths, terms) if e == "whisper" else {}
        heard[e] = {it["id"]: res.get(it["wav"], {"text": ""}) for it in items}
    typed = await tool_calls(items, {it["id"]: it["text"] for it in items}, decider)
    report: dict = {"clips": len(items), "real_clips": sum(it["kind"] == "real" for it in items),
                    "typed_tool_call_accuracy": _pct(typed.values()), "engines": {}}
    for e in engines:
        voice = await tool_calls(items, {k: v.get("text", "") for k, v in heard[e].items()}, decider)
        per_aug: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        per_voice: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        edits = refs = cleaned = 0
        conf_ok, conf_bad = [], []
        rejected = 0
        for it in items:
            h = heard[e][it["id"]]
            ed, n = wer(it["text"], h.get("text", ""))
            rejected += h.get("quality") == "no_speech"
            if it["kind"] != "real":
                edits, refs = edits + ed, refs + n
                cleaned += wer(it["text"], pipeline.tidy(h.get("text", "")))[0]
            per_aug[it["augment"]][0] += ed
            per_aug[it["augment"]][1] += n
            per_voice[it.get("voice", "?")][0] += ed
            per_voice[it.get("voice", "?")][1] += n
            if h.get("confidence") is not None:
                (conf_ok if ed == 0 else conf_bad).append(h["confidence"])
        ms = [h.get("ms") or 0 for h in heard[e].values()]
        report["engines"][e] = {
            "wer_synth": round(edits / max(refs, 1), 4),
            "wer_synth_after_cleanup": round(cleaned / max(refs, 1), 4),
            "no_speech_rejected": rejected,
            "wer_by_condition": {k: round(v[0] / max(v[1], 1), 4) for k, v in sorted(per_aug.items())},
            "wer_by_voice": {k: round(v[0] / max(v[1], 1), 4) for k, v in sorted(per_voice.items())},
            "voice_tool_call_accuracy": _pct(voice.values()),
            "typed_tool_call_accuracy": report["typed_tool_call_accuracy"],
            "median_ms": float(np.median(ms)) if ms else None,
            "confidence_when_exact": round(float(np.mean(conf_ok)), 3) if conf_ok else None,
            "confidence_when_wrong": round(float(np.mean(conf_bad)), 3) if conf_bad else None,
        }
        report.setdefault("examples", {})[e] = [{"said": it["text"], "heard": heard[e][it["id"]].get("text"),
                                                 "augment": it["augment"]} for it in items[:12]]
    (folder / "report.json").write_text(json.dumps(report, indent=1))
    (folder / "report.md").write_text(markdown(report))
    return report


async def _decider():
    from ..models.local import load_local
    return (await load_local(writer=False))[0]


def _pct(vals) -> float | None:
    vals = list(vals)
    return round(sum(vals) / len(vals), 4) if vals else None


def markdown(r: dict) -> str:
    def p(v):
        return "n/a" if v is None else f"{v:.0%}"
    conds = sorted({c for e in r["engines"].values() for c in e["wer_by_condition"]})
    lines = [f"Voice eval: {r['clips']} clips ({r['real_clips']} of your own); tool calls by Autm's selector", "",
             "| Engine | WER (synth) | WER after cleanup | " + " | ".join(f"WER {c}" for c in conds)
             + " | Tool calls, voice | Tool calls, typed | Median ms |",
             "|---|---|---|" + "---|" * len(conds) + "---|---|---|"]
    for name, e in r["engines"].items():
        lines.append(f"| {name} | {p(e['wer_synth'])} | {p(e.get('wer_synth_after_cleanup'))} | "
                     + " | ".join(p(e["wer_by_condition"].get(c)) for c in conds)
                     + f" | {p(e['voice_tool_call_accuracy'])} | {p(e['typed_tool_call_accuracy'])} | {e['median_ms']:.0f} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["synth", "record", "run"])
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--engines", default="apple,whisper")
    a = ap.parse_args(argv)
    if a.cmd == "synth":
        items = synth(a.n)
        print(json.dumps({"clips": len(items), "folder": str(data() / "synth")}))
        return
    if a.cmd == "record":
        print(json.dumps({"recorded": record(a.n), "folder": str(data() / "real")}))
        return
    terms: list[str] = []
    try:
        from ..actor.log import data_dir
        terms = [d.get("term") for d in json.loads((data_dir() / "dictionary.json").read_text()).get("terms", [])
                 if isinstance(d, dict) and d.get("term")][:40]
    except Exception:
        pass
    import asyncio
    r = asyncio.run(run(a.engines.split(","), terms))
    print(markdown(r))


if __name__ == "__main__":
    main()


__all__ = ["wer", "augment", "synth", "run"]
