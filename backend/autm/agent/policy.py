"""What the agent may do on its own, what needs your approval, and what it never does."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from enum import StrEnum

from .rules import is_risky_label

# Laya confidence thresholds (answer_confidence of the chosen option)
ACT = 0.60          # confident: just do it
MAYBE = 0.35        # unsure: only reversible, non-risky steps; otherwise escalate
RISKY_P = 0.30      # P(irreversible) above this -> ask first
DONE_P = 0.60       # P(task complete) above this -> stop

MAX_STEPS = 15
MAX_SECONDS = 60.0            # the click loop
TASK_TIMEOUT = 150.0          # any task, end to end (includes waiting up to 2 min for an approval)


class StepCall(StrEnum):
    ACT = "act"
    ESCALATE = "escalate"   # ask Gemma to re-rank, then the user


def step_call(confidence: float, risky: float) -> StepCall:
    if confidence >= ACT:
        return StepCall.ACT
    if confidence >= MAYBE and risky < RISKY_P:
        return StepCall.ACT
    return StepCall.ESCALATE


def needs_confirm(label: str, risky: float) -> bool:
    return is_risky_label(label) or risky > RISKY_P


# MARK: terminal

class Verdict(StrEnum):
    AUTO = "auto"           # read-only, run now
    CONFIRM = "confirm"     # ask in the notch first
    BLOCK = "block"         # never


@dataclass
class CommandCheck:
    verdict: Verdict
    reason: str


READ_ONLY = frozenset({"ls", "cat", "head", "tail", "wc", "grep", "rg", "find", "pwd", "which", "whoami",
                       "date", "du", "df", "file", "stat", "echo", "sort", "uniq", "cut", "tr", "basename",
                       "dirname", "realpath", "uptime", "sw_vers", "uname", "mdfind", "mdls", "printf"})
GIT_READ_ONLY = frozenset({"status", "log", "diff", "show", "branch", "remote", "rev-parse", "ls-files", "blame"})
FIND_WRITES = ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fls")

BLOCK_PATTERNS = [
    (r"\bsudo\b|\bdoas\b", "runs as administrator"),
    (r"\brm\s+(-\w*\s+)*-\w*[rf]\w*\s+(-\w*\s+)*(/|~|\$HOME)/?(\s|$)", "deletes your whole disk or home folder"),
    (r"\bmkfs\b|\bnewfs\b", "formats a disk"),
    (r"\bdiskutil\s+(erase|zero|secureErase|partition|reformat)", "erases a disk"),
    (r"\bdd\b\s", "writes raw disk blocks"),
    (r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(sh|bash|zsh|python3?|perl|ruby)\b", "runs code from the internet"),
    (r"\bchmod\s+(-\w+\s+)*-R\s+(-\w+\s+)*[0-7]*777\s+/", "opens permissions on the whole disk"),
    (r":\s*\(\s*\)\s*\{", "fork bomb"),
    (r"\b(shutdown|reboot|halt)\b", "restarts or shuts down the Mac"),
    (r"\bcsrutil\b|\bnvram\b|\bspctl\s+--master-disable", "changes system security"),
    (r">\s*/dev/(disk|rdisk)", "writes to a raw disk"),
    # secrets: an assistant never needs to read these, and their contents would reach Gemma and the notch
    (r"\bsecurity\s+(find-(generic|internet)-password|dump-keychain|export|unlock-keychain)", "reads saved passwords"),
    (r"(\.ssh/(id_[\w-]+|[\w-]*_key)\b(?!\.pub)|\.gnupg/|\.aws/credentials|\.netrc|\.pgpass|\.docker/config\.json"
     r"|\.kube/config|keychain-db|Login Data|Cookies\b|\.git-credentials)", "reads private keys or saved credentials"),
]
SECRET_FILES = r"""(^|[\s/'"])\.env(\.[\w-]+)?\b|credentials|secret|token|\.pem\b|\.p12\b|\.key\b"""

# every way zsh runs a second command: ;  &&  ||  |  |&  &  and a newline
_SPLIT = re.compile(r"\|\||&&|\|&|[;|&\n]")


def check_command(cmd: str) -> CommandCheck:
    cmd = cmd.strip()
    if not cmd:
        return CommandCheck(Verdict.BLOCK, "empty command")
    for pattern, reason in BLOCK_PATTERNS:
        if re.search(pattern, cmd):
            return CommandCheck(Verdict.BLOCK, reason)
    # say plainly what these do: "defaults delete com.google.Chrome" was approved as "Remove Chrome from my Dock"
    if m := re.search(r"\bdefaults\s+delete\s+(\S+)\s*$", cmd):
        return CommandCheck(Verdict.CONFIRM, f"erases every setting of {m.group(1)}")
    if re.search(r"\bdefaults\s+(delete|write|import|rename)\b", cmd):
        return CommandCheck(Verdict.CONFIRM, "changes an app's settings")
    if re.search(r"\bkillall\s+(-\w+\s+)*(Dock|Finder|SystemUIServer|WindowServer|loginwindow)\b", cmd):
        return CommandCheck(Verdict.CONFIRM, "restarts part of macOS")
    if "`" in cmd or "$(" in cmd or "<(" in cmd or ">(" in cmd:
        return CommandCheck(Verdict.CONFIRM, "runs a nested command")
    if "\n" in cmd or "\r" in cmd:
        return CommandCheck(Verdict.CONFIRM, "is several commands")        # never auto-run hidden extra lines
    if re.search(SECRET_FILES, cmd, re.I):
        return CommandCheck(Verdict.CONFIRM, "reads a file that may hold secrets")
    if re.search(r"(?<![0-9&])>|>>|\btee\b", cmd):
        return CommandCheck(Verdict.CONFIRM, "writes to a file")
    for part in _SPLIT.split(cmd):
        part = part.strip()
        if not part:
            continue
        try:
            words = shlex.split(part)
        except ValueError:
            return CommandCheck(Verdict.CONFIRM, "couldn't parse it")
        while words and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0]):
            words = words[1:]                       # FOO=bar cmd ...
        if not words:
            continue
        prog = words[0].rsplit("/", 1)[-1]
        if prog == "git":
            sub = next((w for w in words[1:] if not w.startswith("-")), "")
            if sub not in GIT_READ_ONLY:
                return CommandCheck(Verdict.CONFIRM, f"git {sub} changes things")
            continue
        if prog in ("env", "printenv", "set", "export"):
            return CommandCheck(Verdict.CONFIRM, "shows environment variables, which can hold secrets")
        if prog not in READ_ONLY:
            return CommandCheck(Verdict.CONFIRM, f"{prog} isn't on the read-only list")
        if prog == "find" and any(w in FIND_WRITES for w in words):
            return CommandCheck(Verdict.CONFIRM, "find would change files")
    return CommandCheck(Verdict.AUTO, "read-only")
