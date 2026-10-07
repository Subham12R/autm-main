"""Big jobs as one script: "rename these 200 photos by date", "fill this sheet from that CSV", "convert
every PNG in Downloads to JPEG". Clicking through hundreds of rows is slow and drifts; one small script
does the whole batch at once, the way Incredible's "live code" does (item 10).

  1. wants()   the request is a batch: all / every / each / N (>= 10) of files, rows, records, images...
  2. write     Gemma writes ONE script (Python, or a shell one-liner) for the whole batch, printing one
               line per change, and states what it reads and what it changes
  3. check     a static scan before anything runs: the terminal policy's never-list (sudo, rm -rf ~, curl | sh,
               reading keys and saved passwords...) blocks it; network access, deleting and writing are
               classified so the approval says what will happen
  4. approve   anything that changes or deletes asks you in the notch first, with the script's summary
               and its first lines; a read-only script (count, list, measure) runs straight away
  5. run       in Autm's own terminal pane (autm/terminal.py: tmux, so you can attach and watch), saved under
               <data>/scripts/ so you can see exactly what ran
"""

from __future__ import annotations

import logging
import re
import shlex
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .. import guard
from ..actor.log import data_dir
from .policy import BLOCK_PATTERNS

log = logging.getLogger("autm.bulk")

RUN_TIMEOUT = 300.0
MAX_SCRIPT = 6000

_OBJECTS = (r"files?|folders?|photos?|pictures?|images?|screenshots?|pngs?|jpe?gs?|pdfs?|docs?|documents?|videos?|"
            r"songs?|tracks?|rows?|lines?|records?|entries|cells?|columns?|csvs?|sheets?")
_BATCH = re.compile(
    rf"\b(?:all|every|each)\b(?: (?:the|my|of|of the|of my|these|those))*(?: \w+)?(?: \w+)? (?:{_OBJECTS})\b"
    rf"|\b(?:these|those|the) (?P<n>\d{{2,}}) (?:\w+ )?(?:{_OBJECTS})\b|\b(?P<m>\d{{2,}}) (?:\w+ )?(?:{_OBJECTS})\b"
    rf"|\b(?:fill|populate|update) (?:this|the|my) (?:sheet|spreadsheet|table) (?:from|with|using) (?:this|that|the|my) (?:csv|file|list)\b"
    rf"|\bin bulk\b|\bbatch (?:rename|convert|resize|move)\b", re.I)
_VERB = re.compile(r"\b(?:rename|convert|resize|move|copy|sort|organi[sz]e|tag|compress|merge|split|fill|populate|"
                   r"update|count|list|find|dedupe|deduplicate|delete|remove|clean|extract|export|import|"
                   r"strip|replace|add|prefix|suffix|number|date)\b", re.I)

NETWORK = re.compile(r"\b(?:requests|urllib|http\.client|socket|curl|wget|httpx|aiohttp|ftplib|smtplib|scp|rsync)\b")
DELETES = re.compile(r"\b(?:os\.remove|os\.unlink|unlink\(|rmtree|os\.rmdir|rmdir|send2trash|\brm\b)")
WRITES = re.compile(r"\b(?:rename|replace\(|os\.replace|shutil\.(?:move|copy\w*)|\bmv\b|\bcp\b|write_text|write_bytes|"
                    r"open\([^)]*['\"][wax]\+?b?['\"]|\.save\(|to_csv|to_excel|mkdir|makedirs|touch|sips|convert|"
                    r"ffmpeg|tee|>)")


def wants(task: str) -> bool:
    """A batch job worth a script (and not a single click)."""
    m = _BATCH.search(task)
    if not m or not _VERB.search(task):
        return False
    n = m.group("n") or m.group("m")
    return n is None or int(n) >= 10


@dataclass
class Plan:
    language: str             # python | bash
    script: str
    summary: str              # one line: what it does
    changes: str              # what it changes ("renames 214 files in ~/Pictures/Trip") or ""
    path: str = ""


@dataclass
class Scan:
    blocked: str | None       # why it can't run at all
    deletes: bool
    writes: bool
    network: bool

    @property
    def read_only(self) -> bool:
        return not (self.deletes or self.writes or self.network)

    def describe(self) -> str:
        parts = (["deletes files"] if self.deletes else []) + (["changes files"] if self.writes else []) + \
                (["uses the network"] if self.network else [])
        return ", ".join(parts) or "only reads"


def scan(plan: Plan) -> Scan:
    text = plan.script
    for pattern, reason in BLOCK_PATTERNS:
        if re.search(pattern, text):
            return Scan(reason, False, False, False)
    if re.search(r"\b(?:eval|exec)\s*\(|__import__\(|subprocess\.[a-z_]+\([^)]*shell\s*=\s*True", text):
        return Scan("runs code it builds on the fly", False, False, False)
    return Scan(None, bool(DELETES.search(text)), bool(WRITES.search(text)), bool(NETWORK.search(text)))


def parse(d: dict) -> Plan | None:
    script = str(d.get("script") or "").strip()
    script = re.sub(r"^```\w*\n|\n?```$", "", script).strip()
    if not script or len(script) > MAX_SCRIPT:
        return None
    lang = "bash" if str(d.get("language", "")).lower() in ("bash", "sh", "zsh", "shell") else "python"
    return Plan(lang, script, str(d.get("summary") or "")[:120], str(d.get("changes") or "")[:160])


def save(plan: Plan) -> str:
    folder = data_dir() / "scripts"
    guard.private_dir(folder)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}.{'py' if plan.language == 'python' else 'sh'}"
    path.write_text(plan.script + "\n")
    path.chmod(0o600)
    plan.path = str(path)
    return plan.path


def preview(plan: Plan, lines: int = 3) -> str:
    body = [l for l in plan.script.splitlines() if l.strip() and not l.lstrip().startswith(("#", "import ", "from "))]
    return "\n".join(body[:lines])


async def run(task: str, writer: Any, mux: Any, confirm: Callable[[str, str | None], Awaitable[bool]],
              progress: Callable[[str], Awaitable[None]], cwd: str | None = None) -> str:
    """Write, check, approve, run. Returns a one-line summary (and the output's tail)."""
    await progress("Writing a script for it")
    d = await writer.generate_json("bulk", f"Request: {task}" + (f"\nCurrent folder: {cwd}" if cwd else ""), max_tokens=900)
    plan = parse(d if isinstance(d, dict) else {})
    if plan is None:
        raise BulkFailure("I couldn't write a script for that")
    s = scan(plan)
    if s.blocked:
        log.info("bulk script blocked: %s", s.blocked)
        raise BulkFailure(f"I won't run that script: it {s.blocked}")
    path = save(plan)
    if not s.read_only:
        ok = await confirm(f"Run a script that {s.describe()}?"[:60],
                           f"{plan.changes or plan.summary}\n{preview(plan)}"[:300])
        if not ok:
            return f"Okay, I didn't run it. It's saved at {path}"
    await progress(plan.summary[:40] or "Running the script")
    pane = (await mux.open("autm-jobs")).id
    cmd = f"python3 {shlex.quote(path)}" if plan.language == "python" else f"/bin/zsh {shlex.quote(path)}"
    r = await mux.run(pane, cmd, timeout=RUN_TIMEOUT)
    out = [l for l in guard.redact(r.output).splitlines() if l.strip()]
    if r.exit_code is None:
        return f"Still running in the autm-jobs terminal ({len(out)} lines so far)"
    if r.exit_code != 0:
        raise BulkFailure(f"The script stopped with an error: {(out[-1] if out else 'no output')[:80]}")
    return f"{plan.summary or 'Done'} ({len(out)} lines of output)" + (f"\n{chr(10).join(out[-5:])}" if out else "")


class BulkFailure(Exception):
    pass
