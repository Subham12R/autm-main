"""The agent loop (spec 8): route, then observe -> decide -> act -> verify.

Rules first (~0 ms), Clef for every decision (~0.5 s), Gemma only to write words. The click and
form paths run through the Clef-first actor (autm.actor); its only path to Gemma is TextNeed.
Every task narrates itself in the notch and logs per-stage timings.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
from typing import Any

from ..actor import intent as intents
from .. import guard, prompts
from ..actor.actor import Actor, ActorFailure
from ..actor.log import DecisionLog
from ..actor.text_need import TextNeed
from ..control import Control, ControlError
from ..learn import teach
from ..learn import workflow as workflows
from ..learn.workflow import Library
from ..models.base import Timings
from ..perception.tree_prune import Item, prune
from ..protocol import (AppRef, Ask, AskResult, ChatReply, Confirm, ConfirmResult, ConfirmRisk, Speak, TaskFinished, TaskProgress,
                        TaskStarted, Tree)
from . import osa, policy, rules, terminal
from . import assistant, autopilot, browser_pilot, bulk, mcp_client, planner
from .. import browser as browser_tool
from .conversation import Conversation
from . import answer as answers
from .answer import Answerer
from ..memory import Advice
from ..perception import eyes, snapshot
from .apps import ADAPTERS, AppAdapter, Ctx, Intent
from .screen import screen_question
from .apps import notch
from ..tools import registry as tool_registry
from ..tools import select as tool_select
from ..tools.spec import ArgError, Tool
from ..tools.domains import browser as browser_tools
from ..tools.domains import connect as connectors
from ..tools.domains import page as page_tools
from ..tools.domains import web as web_tools
from .policy import Verdict

log = logging.getLogger("autm.agent")

GEMMA_SKILLS = {"compose_text", "terminal", "teach", "bulk", "answer"}
TERMINAL_APPS = {"com.mitchellh.ghostty": "Ghostty", "com.googlecode.iterm2": "iTerm", "dev.warp.Warp-Stable": "Warp",
                 "com.apple.Terminal": "Terminal"}     # preference order when you just say "the terminal"
NEVER_QUIT = {"com.autm.app", "com.apple.loginwindow", "com.apple.dock", "com.apple.systemuiserver"}

# verbs that change *which kind* of thing happens: if the request says one and Clef's pick among an
# app's actions doesn't, the pick is wrong ("close Spotify" once became "pause the music")
_CONTROL_VERBS = {"close", "quit", "exit", "kill", "hide", "minimize", "minimise", "uninstall", "delete",
                  "remove", "open", "launch", "send", "message", "text", "call", "share", "download", "install"}


_MESSAGE_FIELD = re.compile(r"\b(?:message|reply|chat|comment|post|tweet|compose|write a|whatsapp|telegram|slack|"
                            r"discord|messages|messenger|signal|teams)\b", re.I)


def _needs_plan(task: str, steps: list) -> bool:
    """Rule steps are fine for short, clear requests; longer or chained ones get a plan."""
    if not steps:
        return True
    if any(st.implied for st in steps):
        return len(task.split()) > 4                  # short verbless requests were handled above
    words = len(task.split())
    chained = bool(re.search(r"\b(?:and|then|after that)\b|,", task, re.I))
    # a "button" named like a sentence or a person ("press him I'm outside") means the rule parser
    # didn't understand the request: plan it instead of asking "which one?"
    garbled = any(st.verb in ("press", "open", "select") and (len(st.target.split()) > 3 or re.search(
        r"\b(?:him|her|them|me|it|that|saying)\b", st.target, re.I)) for st in steps)
    return (words > 7 and len(steps) == 1) or (chained and len(steps) < 2) or garbled


def _past(st) -> str:
    if st.verb == "key":
        return f"pressed {st.combo}"
    if st.verb == "type":
        return f"typed “{(st.text or '')[:30]}”" + (f" into {st.target}" if st.target else "")
    return f"clicked {st.target}"


def _verb_conflict(task: str, action: Tool | Intent) -> str | None:
    said = set(re.findall(r"[a-z]+", task.lower())) & _CONTROL_VERBS
    key = action.name.split(".", 1)[-1] if isinstance(action, Tool) else action.key
    offered = set(re.findall(r"[a-z]+", f"{key} {action.description}".lower()))
    missing = said - offered
    return min(missing) if said and missing == said else None   # form_fill, ui_action and workflows make no Gemma calls
# a handler's summary that admits nothing was done (they used to be reported as done)
_SAYS_FAILED = re.compile(r"^\s*(?:I couldn't|I could not|I can't|I cannot|I don't see|I didn't find|I wasn't able|"
                          r"Couldn't|Can't|Nothing to|No\s+(?:\S+\s+)?(?:tab|window|chat|song|result)s? (?:is|are|was|were) )", re.I)
# an answer to a question that means "stop", not a value
_CANCEL_ANSWER = re.compile(r"^(?:no|nope|nah|cancel|stop|never ?mind|forget it|leave it|don't)"
                            r"(?:[\s,.!]+(?:no|cancel|stop|it|that|thanks|this|please))*[\s.!]*$", re.I)
SKILL_P = 0.70          # Clef yes/no needed to run a taught skill whose trigger wasn't said verbatim
_QUOTED = re.compile(r"[\"“‘'](.+?)[\"”’']")

FRIENDLY = {
    "denied": "Okay, I left it as it was",
    "stopped": "Stopped",
    "needs_confirmation": "That step needs your OK",
    "app_changed": "Another app came to the front, so I stopped typing",
    "permission_denied": "Allow Accessibility for Autm in System Settings first",
    "app_not_found": "I couldn't find that app",
    "node_not_found": "The window changed before I could click",
    "timeout": "The app stopped responding",
}


# tools whose phrases cover a whole multi-part request themselves ("open dia and search …")
WHOLE_FLOW_TOOLS = {"sheets.create", "sheets.fill", "docs.write", "gmail.draft", "web.search", "web.open",
                    "media.new_playlist", "prompter.write", "youtube.search"}

# a long voice request that asks something of Autm ("so maybe you can remove the event…") is a request
_ADDRESSED = re.compile(r"\b(?:can you|could you|would you|will you|please|i want you to|i need you to|for me|"
                        r"maybe you can|you can|help me|let'?s)\b|^(?:(?:in|on) (?:the |my )?[\w ]{1,25}?,?\s+)?(?:write|open|turn|set|add|remove|delete|play|"
                        r"show|find|start|stop|move|make|create|search|send|message|close|put|take)\b", re.I)


# Tools Clef may pick for a request no exact phrase covered: global ones (widgets, the Mac, the new
# domains). App actions get their own app-aware choice (_adapter_for); the agent's skills (apps,
# clicking, typing, the terminal, answers) keep their own rungs of the ladder.
# Browser keys (back, close tab...) only make sense with a browser in front: _in_browser picks them.
WRITES = {"gmail.draft", "mail.reply", "slack.send"}     # connector tools whose who/what the assistant fills in
DECIDER_TOOLS = [t for t in tool_registry.TOOLS
                 if t.app is None and t.domain not in ("app", "screen", "text", "terminal", "answer", "browser")]


async def _app_processes(name: str) -> list[int]:
    """Processes running from inside /Applications/<name>.app (helpers left behind after the app closes)."""
    proc = await asyncio.create_subprocess_exec("/usr/bin/pgrep", "-if", f"/{re.escape(name)}[^/]*\\.app/",
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    own = os.getpid()
    return [int(p) for p in out.split() if p.isdigit() and int(p) != own]


class AgentFailure(Exception):
    """Stop the task with a message for the notch."""


_PLAIN_WORDS = {"the", "and", "for", "you", "your", "my", "me", "can", "could", "please", "what", "what's", "whats",
                "this", "that", "with", "from", "into", "onto", "about", "check", "open", "show", "tell", "get",
                "make", "do", "is", "are", "it", "its", "on", "in", "to", "of", "a", "an", "today", "now", "just"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) >= 3 and w not in _PLAIN_WORDS}


async def _pid_of(bundle_id: str) -> int | None:
    """The running app's pid from Launch Services (`lsappinfo`), which needs no Automation permission."""
    p = await asyncio.create_subprocess_exec("lsappinfo", "info", "-only", "pid", "-app", bundle_id,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await p.communicate()
    m = re.search(rb"=\s*(\d+)", out or b"")
    return int(m.group(1)) if m else None


def _shares_a_word(task: str, wf: workflows.Workflow) -> bool:
    """A taught skill is only considered when the request names something from it (its app, a noun in
    its name, description or triggers); "mail" matches "email", "orders" matches "order"."""
    said = _words(task)
    own = _words(" ".join([wf.name, wf.description or "", *wf.triggers, (wf.app or "").rsplit(".", 1)[-1]]))
    return any(a == b or (len(a) >= 4 and (a in b or b in a)) or a[:5] == b[:5] and len(a) >= 5 and len(b) >= 5
               for a in said for b in own)


class AgentLoop:
    def __init__(self, session: Any, decider: Any, gemma: Any, apps: rules.AppIndex, control: Control | None = None,
                 decisions: DecisionLog | None = None, teacher: teach.Teacher | None = None,
                 skills: Library | None = None, conversation: Conversation | None = None,
                 eyes: Any = None, memory: Any = None, answerer: Answerer | None = None):
        self.s = session
        self.memory = memory                      # autm.memory.Memory: what worked and failed before
        self.advice = Advice()
        self.decider = decider
        self.gemma = gemma
        self.text = TextNeed(gemma)
        self.apps = apps
        self.control = control or Control(session)
        self.decisions = decisions or DecisionLog()
        self.teacher = teacher or teach.Teacher()
        self.skills = skills or Library()
        self.task = ""
        self.t = Timings()
        self.conversation = conversation or Conversation()
        self.answerer = answerer or Answerer()   # spoken questions: screen, live lookup or Gemma
        self.eyes = eyes                          # models.providers.RemoteEyes (None until picked): questions about the screen
        self.context_app: str | None = None      # set by "open X and …": the rest is about X
        self.routed: tuple[str, str | None, str | None] = ("", None, None)
        self.spoken = False                       # the summary is an answer to read aloud
        self.notch_ref: str | None = None         # decision-log id of this task's notch pick
        self.denied = False                       # you said no to an approval in this task
        self._budget: Any = None                  # the task's time limit (Autopilot extends it)

    def actor(self) -> Actor:
        return Actor(self.control, self.decider, self.text, decisions=self.decisions, ask=self._ask,
                     confirm=lambda prompt, detail: self._confirm(prompt, detail, ConfirmRisk.DESTRUCTIVE),
                     progress=self._progress, timings=self.t, app_name=self._app_name)

    # MARK: entry

    async def run(self, text: str, source: str = "text") -> None:
        self.task = rules.clean(text) or text
        # one structured line per request (`review {...}`), for reviewing test sessions
        self.trace: dict[str, Any] = {"said": text, "source": source, "task": self.task, "asks": [], "confirms": []}
        self.t = Timings()
        self.spoken = False
        self.notch_ref, self.denied = None, False
        if follow := self.conversation.follow_up(self.task):
            log.info("follow-up %r -> %r", self.task, follow)
            self.task = follow
            self.trace["follow_up"] = follow
        await self.s.send("task_started", TaskStarted(label=text[:60], activity="Thinking"))
        self.advice = await self._recall()
        prefetch = asyncio.create_task(self._tree("frontmost"))       # observe while we route
        ok, summary = False, "Something went wrong"
        try:
            if source == "voice" and not self.conversation.recently_active() and not await self._sounds_like_a_request():
                raise AgentFailure("That sounded like conversation, so I left it")
            with self.t.stage("route"):
                skill, args = await self._route(prefetch)
            self._note_route(skill, args)
            log.info("task %r -> %s %s", self.task, skill, {k: v for k, v in args.items() if k != "text"})
            if skill in GEMMA_SKILLS:
                if not self.gemma.loaded:
                    await self._progress("Getting my words ready…")
                self.gemma.prewarm()                                # load in parallel with the rest
            handler = getattr(self, f"_do_{skill}")
            if skill == "teach":
                summary = await handler(args, prefetch)
            else:
                try:
                    async with asyncio.timeout(policy.TASK_TIMEOUT) as self._budget:
                        summary = await handler(args, prefetch)
                except TimeoutError:
                    raise AgentFailure("That took too long, so I stopped")
                finally:
                    self._budget = None
            ok = not _SAYS_FAILED.match(summary or "")       # "I couldn't find K" is not a success
        except asyncio.CancelledError:
            summary = "Stopped"
        except (AgentFailure, ActorFailure) as e:
            summary = str(e)
        except osa.OsaError as e:                            # an app refused an Apple Event
            summary = ("Allow Autm to control that app in Privacy & Security › Automation" if e.not_allowed
                       else f"That didn't work: {str(e)[:80]}")
            log.warning("osascript failed: %s", e)
        except ControlError as e:
            summary = FRIENDLY.get(e.code, e.message)
            if "Screen Recording" in (e.message or ""):          # not the Accessibility message
                summary = "Allow Screen Recording for Autm in Privacy & Security, then try again"
            log.warning("control error: %s", e)
        except Exception:
            log.exception("task failed")
        finally:
            prefetch.cancel()
            skill, adapter, intent = self.routed
            if skill:
                self.conversation.record(self.task, skill, adapter, intent, ok)
            self.conversation.note(text, summary, ok)
            if self.notch_ref:
                self.decisions.outcome(self.notch_ref, "ok" if ok else "denied" if self.denied else "failed")
            log.info("task done ok=%s %r gemma_calls=%d | %s", ok, summary, self.text.calls, self.t.summary())
            self.trace.update(route=skill, ok=ok, summary=summary[:160], denied=self.denied,
                              gemma_calls=self.text.calls, ms=self.t.summary())
            await self._remember(skill, ok, summary)
            try:
                log.info("review %s", json.dumps(self.trace, default=str, ensure_ascii=False))
            except Exception:
                pass
        await self.s.send("task_finished", TaskFinished(ok=ok, summary=summary[:120]))
        if ok and self.spoken and source == "voice":           # asked out loud: answer out loud
            await self.s.send("speak", Speak(text=summary))

    async def _route(self, prefetch: asyncio.Task) -> tuple[str, dict]:
        if (hint := teach.is_teach(self.task)) is not None:  # "learn this" / "learn how to X"
            return "teach", {"hint": hint}
        if (r := teach.routine(self.task)) is not None:    # "when I say start dev, open Cursor and …"
            return "routine", {"trigger": r[0], "steps": r[1]}
        if pick := await self._connector():                 # Gmail/Outlook/Slack connected: they answer mail and Slack
            if pick.match is None and pick.tool.name in WRITES and self._has_writer():
                return "assistant", {"prefer": [pick.tool]}   # who and what come from the request, chat and screen
            return "tool", self._tool_args(pick)
        if found := self.skills.match(self.task):           # a taught skill's trigger phrase
            return "workflow", {"workflow": found[0], "params": found[1]}
        if pick := self._shortcut():                        # worked the same way several times before
            return "tool", self._tool_args(pick)
        if self._question():                                # before "and" splits "check my screen and tell me …"
            if self.eyes is not None and answers.about_screen(self.task):   # "what's this error", "what's this wallpaper"
                return "look", {}
            if answers.live_need(self.task, last_fx=self.answerer.last_fx) is not None:   # "what's the dollar at in rupees", "who won the match"
                return "answer", {}
        if autopilot._EXPLICIT.match(self.task) and self._autopilot_on():   # "autopilot: …"
            return "autopilot", {"goal": autopilot.wants(self.task)}
        if m := rules.quit_browser(self.task, self.apps):   # "close my browser" quits it, not one tab
            return m.skill, m.args
        if parts := self._chain_parts():                    # "play lo-fi and set a 25 minute timer"
            return "chain", {"parts": parts}
        self._prefetch = prefetch
        if pick := self._usable(await self._in_browser()):   # "play the first song", "go back", "close this tab"
            return "tool", self._tool_args(pick)
        if pick := self._usable(tool_select.by_rule(self.task)):   # a tool's exact phrase ("show my calendar")
            return "tool", self._tool_args(pick)
        scoped, where = browser_tools.scoped(self.task)      # "in YouTube, play a video of C Bum"
        if where and (pick := tool_select.by_rule(scoped)) and pick.tool.domain in ("youtube", "web", "browser", "tabs", "page", "media"):
            return "tool", self._tool_args(pick)
        if self.eyes is not None and screen_question(self.task):   # "what's on my screen", "explain this error"
            return "look", {}
        if bulk.wants(self.task):                           # "rename these 200 photos": one script, not 200 clicks
            return "bulk", {}
        if (goal := autopilot.wants(self.task)) and self._autopilot_on():   # "book an uber to …", "order … on amazon"
            return "autopilot", {"goal": goal}
        if m := rules.match(self.task, self.apps):          # exact commands: open X, press Y, type "Z"
            return m.skill, m.args
        if pick := self._usable(await self._adapter_for(prefetch)):   # the app's own scripting beats clicking
            return "tool", self._tool_args(pick)
        tools = [t for t in DECIDER_TOOLS if t.name not in self.advice.avoid_tools]
        if pick := self._usable(await tool_select.by_decider(self.decider, self.task, tools, gemma=self.gemma)):
            return "tool", self._tool_args(pick)
        if wf := await self._taught_skill_for():             # said differently than the trigger
            return "workflow", {"workflow": wf, "params": {}}
        if self._question() and not answers.personal(self.task):   # general knowledge never falls into the terminal;
            return "answer", {}                                     # "how big is my downloads folder" still can
        if self._has_writer():                                # the general assistant: request + chat + screen -> one move
            return "assistant", {}
        return await self._fallback_route()

    async def _fallback_route(self) -> tuple[str, dict]:
        """Without a writing model: keyword hints, then Clef's yes/no per skill."""
        if h := rules.hint(self.task):                        # strong keywords
            return h, {}
        if not self.decider.ready.is_set():                 # no API model: only the rules above understand
            return "no_model", {}
        d = await self.decider.route(self.task)                  # yes/no per skill, one call
        log.info("decider route %s (%.2f) %s", d.choice, d.confidence, {k: round(v, 2) for k, v in d.probabilities.items()})
        self.trace["decider_route"] = {"choice": d.choice, "confidence": round(d.confidence, 3)}
        return d.choice, {}

    # MARK: memory

    async def _recall(self) -> "Advice":
        if self.memory is None:
            return Advice()
        try:
            with self.t.stage("recall"):
                a = await asyncio.wait_for(self.memory.advice(self.task), 2.0)
        except Exception as e:
            log.info("memory recall skipped: %s", e)
            return Advice()
        if a.recalled:
            self.trace["memory"] = {"avoid": sorted(a.avoid_tools), "shortcut": a.shortcut.tool if a.shortcut else None,
                                    "notes": a.notes[:3]}
        return a

    def _usable(self, pick: tool_select.Pick | None) -> tool_select.Pick | None:
        """A tool that failed for this request before (memory's reflection) isn't picked again, and after
        "open Discord and …" a tool for another app (WhatsApp's message) isn't used for the rest."""
        if pick is not None and self.context_app and (a := pick.tool.app) is not None and a.bundle_ids \
                and self.context_app.lower() not in {b.lower() for b in a.bundle_ids}:
            log.info("not %s: the request is about %s", pick.tool.name, self.context_app)
            return None
        if pick is not None and pick.tool.name in self.advice.avoid_tools:
            log.info("memory: not %s again for %r", pick.tool.name, self.task)
            self.trace.setdefault("avoided", []).append(pick.tool.name)
            return None
        return pick

    async def _connector(self) -> tool_select.Pick | None:
        """A connected account's tool before a taught skill, the browser or the terminal: "check my
        emails and tell me …" reads Gmail instead of clicking through it, "mark them as read" marks
        them there, and "write a reply to him" (just after) replies to that email."""
        if not (name := await connectors.claims(self.task, after_mail=connectors.recently_read())):
            return None
        t = tool_registry.BY_NAME[name]
        m = t.trigger(self.task)
        log.info("connector %r -> %s", self.task, name)
        return tool_select.Pick(t, m, "rule", 1.0, args={k: v for k, v in (m.groupdict() if m else {}).items() if v})

    def _shortcut(self) -> tool_select.Pick | None:
        sc = self.advice.shortcut
        if sc is None or sc.route != "tool" or not (t := tool_registry.find(sc.tool)):
            return None
        log.info("memory: shortcut %r -> %s", self.task, t.name)
        return tool_select.Pick(t, None, "memory", 1.0, args=dict(sc.args))

    async def _remember(self, skill: str | None, ok: bool, summary: str) -> None:
        if self.memory is None or not skill or skill in ("teach", "ask_user"):
            return
        if not ok and summary == "Something went wrong":     # a crash says nothing about whether the route was right
            return
        picks = self.trace.get("picks") or []
        tool = picks[0]["tool"] if picks else ""
        args = picks[0].get("args", {}) if picks else {}
        try:
            await asyncio.wait_for(self.memory.remember(self.task, ok, route=skill, tool=tool, args=args,
                                                        summary=summary, denied=self.denied), 3.0)
        except Exception as e:
            log.info("memory write skipped: %s", e)

    # MARK: adapters (tier 1: the app's own scripting)

    async def _adapter_for(self, prefetch: asyncio.Task) -> tool_select.Pick | None:
        named = [a for a in ADAPTERS if not a.always and (a.mentioned(self.task)
                                                          or (self.context_app and self.context_app in a.bundle_ids))]
        candidates = list(named)
        if not named:
            try:
                tree = await asyncio.wait_for(asyncio.shield(prefetch), 0.15)
            except Exception:
                tree = None
            if tree is not None:
                candidates = [a for a in ADAPTERS if tree.app in a.bundle_ids]
            # then apps that claim this kind of request ("message X that …" -> WhatsApp,
            # "play <song>" -> Spotify); the app in front still gets the first chance
            claimed = [a for a in ADAPTERS if not a.always and a not in candidates and a.claimed(self.task)]
            candidates += claimed
            named = claimed
        candidates += [a for a in ADAPTERS if a.always]
        for a in candidates:                                  # regex triggers: ~0 ms (case-insensitive;
            text = a.strip_mention(self.task)                 # keep the case so names stay "Archie")
            for intent in a.intents:
                if intent.named_only and a not in named:
                    continue
                if m := intent.trigger(text):
                    return tool_select.Pick(tool_registry.for_intent(intent), m, "rule", 1.0,
                                            args={k: v for k, v in m.groupdict().items() if v})
        scoped = [a for a in candidates if not a.always]
        if not scoped or not self.decider.ready.is_set():
            return None
        options: dict[str, Tool] = {}
        for a in scoped:                                      # Clef picks within a small, closed set:
            for t in tool_registry.for_app(a):                # the app's actions and the tools for it
                if t.named_only and a not in named:
                    continue
                label = t.description.split(": ", 1)[-1]
                options.setdefault(label if len(scoped) == 1 else f"{a.name}: {label}", t)
        d = await self.decider.choose({"request": self.task, "app": ", ".join(a.name for a in scoped)},
                                      prompts.DECIDER_WHICH_INTENT, list(options) + ["something else"])
        log.info("adapter choice %r (%.2f)", d.choice, d.confidence)
        if d.choice in options and d.confidence >= 0.5:
            t = options[d.choice]
            if conflict := _verb_conflict(self.task, t):
                log.info("adapter choice rejected: the request says %r, %r doesn't", conflict, t.description)
                return None
            if why := tool_select.allowed(t, self.task):
                log.info("adapter choice %s refused by policy: %s", t.name, why)
                return None
            return tool_select.Pick(t, None, "decider", d.confidence, options=list(options))
        return None

    async def _in_browser(self) -> tool_select.Pick | None:
        """With a browser in front, short requests about the page act on it: a result ("play the first
        song", "play it"), a browser key (back, reload, close tab, scroll), or a search in that browser.
        Saying where ("in YouTube, play the second video", "in the tab you opened in Dia") brings that
        browser to the front first."""
        t, named = browser_tools.scoped(self.task)
        if not named and re.search(r"\b(?:youtube|shorts|shots|videos?)\b", t, re.I) and page_tools.PAGE_REF.search(t):
            named = True                                      # "play the first YouTube shorts"
        words = len(t.split())
        cmd = page_tools.browser_command(t) if words <= 6 else None
        ref = words <= 10 and (page_tools.PAGE_REF.search(t) or page_tools.PLAY_IT.match(t))
        here = (page_tools.SEARCH_HERE.match(t) if words <= 12 and not tool_select.by_rule(t)
                and not tool_select.CONJ.search(t) else None)
        if not (cmd or ref or here):
            return None
        front = ""
        try:                                                  # the tree already on its way, if it's quick
            tree = await asyncio.wait_for(asyncio.shield(self._prefetch), 0.4) if self._prefetch else None
            front = (tree.app or "").lower() if tree is not None else ""
        except Exception:
            pass
        if not front:
            try:                                              # else ask macOS: ~50 ms, not the whole tree
                front = (await osa.run('tell application "System Events" to get bundle identifier of first process '
                                       'whose frontmost is true')).lower()
            except Exception:
                return None
        if front not in web_tools.BROWSERS:
            if not named or here or not (bid := await browser_tools.running_browser()):
                return None
            await osa.run(f"tell application id {osa.quote(bid)} to activate")
            await asyncio.sleep(0.35)
            self._prefetch = None                             # the tree we fetched was the other app's
        if cmd:
            return tool_select.Pick(tool_registry.BY_NAME[cmd[0]], None, "rule", 1.0)
        if ref:
            return tool_select.Pick(tool_registry.BY_NAME["page.pick"], None, "rule", 1.0)
        query = here.group("query")
        name = "youtube.search" if re.search(r"\b(?:video|videos|song|music|youtube|yt)\b", query, re.I) else "web.search"
        return tool_select.Pick(tool_registry.BY_NAME[name], None, "rule", 1.0, args={"query": query})

    def _tool_args(self, pick: tool_select.Pick) -> dict:
        if hasattr(self, "trace"):
            self.trace.setdefault("picks", []).append({"tool": pick.tool.name, "how": pick.how,
                                                       "confidence": round(pick.confidence, 3), "args": dict(pick.args)})
        options = [o for o in pick.options if o != pick.tool.description] + [pick.tool.description] \
            if pick.how in ("decider", "gemma") and pick.options else [pick.tool.description]
        self.notch_ref = self.decisions.route(kind="tool", task=self.task, options=options,
                                              choice=options.index(pick.tool.description), how=pick.how,
                                              confidence=pick.confidence, tool=pick.tool.name, domain=pick.tool.domain)
        return {"pick": pick}

    def _chain_parts(self, task: str | None = None) -> list[str]:
        """A compound request whose parts are each their own instruction ("open YouTube and play the
        first song"): run them one after another. Message text is never split ("message mom that
        I'm late and tired"); "open <app> and …" keeps its own handling (it runs the rest as a chain)."""
        task = task or self.task
        if task is self.task and (m := rules.match(task, self.apps)) and m.skill == "compound":
            return []
        parts = tool_select.clauses(task)
        whole = tool_select.by_rule(rules.clean(task) or task)
        # a flow tool's phrase covering the whole request wins ("open google sheets and make a budget sheet"),
        # unless what it caught still has a next step in it ("… and then play the second one")
        if not parts or (whole and whole.tool.name in WHOLE_FLOW_TOOLS
                         and not any(re.search(r"\b(?:and then|then|and (?:play|open|click))\b", str(v), re.I)
                                     for v in whole.args.values())):
            return []

        def known(c: str) -> bool:                            # a tool, an app rule or an app action
            c = rules.clean(c) or c
            if tool_select.by_rule(c) or rules.match(c, self.apps) or screen_question(c):
                return True
            return any(i.trigger(a.strip_mention(c)) for a in ADAPTERS for i in a.intents
                       if a.always or a.mentioned(c))                  # an app's action counts when it's named

        # at least one part is a known command; the others at least start like commands. Steps that
        # are all on-screen ("search for RG and send him hi") go to the planner, which sees the screen
        flags = [known(p) for p in parts]
        if any(flags) and all(f or tool_select.instruction(rules.clean(p) or p) or page_tools.PAGE_REF.search(p)
                              for f, p in zip(flags, parts)):
            return parts
        return []

    async def _do_chain(self, args: dict, prefetch) -> str:
        """Each part routed and run in order, as if asked one by one, each against a fresh look at the
        screen (what the step before opened); summaries joined. A step that fails stops the chain."""
        whole, done = self.task, []
        try:
            for i, part in enumerate(args["parts"]):
                self.task = rules.clean(part) or part
                if i > 0:
                    await asyncio.sleep(0.8)                      # let the last step's window / page settle
                    prefetch = asyncio.create_task(self._tree("frontmost"))
                await self._progress(f"Step {i + 1} of {len(args['parts'])}: {self.task[:40]}")
                skill, sub = await self._route(prefetch)
                if skill == "chain":
                    raise AgentFailure("That's a lot at once. Try one step at a time")
                log.info("chain %r -> %s", self.task, skill)
                try:
                    done.append(await getattr(self, f"_do_{skill}")(sub, prefetch))
                except (AgentFailure, ActorFailure) as e:
                    if self._can_autopilot(e):              # a step didn't work: Autopilot picks it up from here
                        log.info("chain step %r failed (%s); Autopilot takes over", self.task, e)
                        self.task = whole
                        return await self._autopilot(whole, done=[d for d in done if d])
                    raise AgentFailure(". ".join([*done, f"Then: {e}"])[:240] if done else str(e))
        finally:
            self.task = whole
        return ". ".join(s.rstrip(".") for s in done if s)[:240]

    async def _do_tool(self, args: dict, prefetch) -> str:
        """Run a tool: typed arguments from the phrase, else Gemma's tool call, else ask; policy
        confirms what needs confirming; the tool's own code does the work."""
        pick: tool_select.Pick = args["pick"]
        t = pick.tool
        bundle = t.app.bundle_ids[0] if t.app and t.app.bundle_ids else None
        await self._progress(t.description[:1].upper() + t.description[1:40], bundle)
        if t.confirm == "always" and not await self._confirm(f"{t.description[:1].upper()}{t.description[1:]}?", None,
                                                             ConfirmRisk.WRITE):
            raise AgentFailure("Okay, I left it")

        async def confirm(prompt: str, detail: str | None) -> bool:
            ok = await self._confirm(prompt, detail, ConfirmRisk.WRITE)
            self.denied = self.denied or not ok
            return ok

        async def fill() -> dict:
            """Gemma 4's native tool call for this tool's arguments (validated, unknown keys dropped)."""
            if self.gemma is None or not hasattr(self.gemma, "tool_calls"):
                return {}
            await self._progress("Reading your request", bundle)
            from ..tools.calls import checked_call
            with self.t.stage("tool_args"):
                got = await checked_call(self.gemma, self.task, [t])
            if got.error:                         # still wrong after one retry: say so, and ask for what's missing
                log.info("tool args %s rejected after a retry: %s", t.name, got.error)
                if hasattr(self, "trace"):
                    self.trace.setdefault("tool_errors", []).append(f"{t.name}: {got.error}"[:160])
                return {}
            return got.args

        ctx = Ctx(task=self.task, match=pick.match, gemma=self.gemma, ask=self._ask, confirm=confirm,
                  progress=lambda activity: self._progress(activity, bundle), control=self.control,
                  how=pick.how, args=dict(pick.args), fill=fill if t.params else None,
                  skill=lambda name, a: self._skill(name, a, prefetch))
        required = [p for p in t.params if p.required]
        # most tools parse the request themselves and ask Gemma (ctx.param -> fill) only when they must;
        # the ones that can't get their arguments filled here, and asked for when still missing
        if t.prefill and required and any(not ctx.args.get(p.name) for p in required):
            ctx.args.update({k: v for k, v in (await fill()).items() if v not in (None, "")})
            ctx.fill = None
            for p in required:                          # still missing: ask rather than guess
                if not ctx.args.get(p.name):
                    answer = await self._ask(f"{p.description[:1].upper()}{p.description[1:]}?", p.enum)
                    if not answer:
                        raise AgentFailure("Okay, never mind")
                    ctx.args[p.name] = answer
        self.spoken = t.spoken
        if hasattr(self, "trace"):
            self.trace.setdefault("ran", []).append({"tool": t.name, "args": dict(ctx.args)})
        try:
            with self.t.stage(f"tool_{t.name}"):
                summary = await t.run(ctx)
        except notch.WidgetFailure as e:
            raise AgentFailure(str(e))
        except osa.OsaError as e:
            app = t.app.name if t.app else t.domain.capitalize()
            log.warning("%s failed: %s", t.name, e)
            if e.not_allowed:
                raise AgentFailure(f"Allow Autm to control {app} in Privacy › Automation")
            raise AgentFailure(f"{app} didn't do it: {str(e)[:60]}")
        self.spoken = self.spoken or ctx.speak
        return summary

    async def _skill(self, name: str, a: dict, prefetch) -> str:
        """The agent's own handlers, for tools built on them."""
        if name in ("open_app", "quit_app", "hide_app") and a.get("name") and not a.get("bundle_id"):
            if found := self.apps.find(str(a["name"])):
                a = {**a, "name": found[0], "bundle_id": found[1]}
        if name == "click_seen":
            return await self._click_seen(str(a.get("text", "")), prefetch)
        return await getattr(self, f"_do_{name}")(a, prefetch)

    async def _click_seen(self, text: str, prefetch) -> str:
        """Click words seen on screen (OCR), the closest match to what was said."""
        import difflib
        tree = await self._settle(prefetch)
        seen = await self.actor().look(tree.app if tree else None)
        if not seen:
            raise AgentFailure("I couldn't see the screen. Allow Screen Recording in Privacy & Security")
        best = max(seen, key=lambda e: difflib.SequenceMatcher(None, e.label.lower(), text.lower()).ratio())
        if difflib.SequenceMatcher(None, best.label.lower(), text.lower()).ratio() < 0.55:
            raise AgentFailure(f"I don't see “{text}” on screen")
        x, y = eyes.point(best)
        await self._progress(f"Clicking {best.label}"[:40])
        await self.control.click(x=x, y=y, confirm=rules.is_risky_label(best.label))
        return f"Clicked {best.label}"

    async def _taught_skill_for(self) -> workflows.Workflow | None:
        skills = self.skills.all()
        if not skills or not self.decider.ready.is_set() or not hasattr(self.decider, "yes_no"):
            return None
        skills = [wf for wf in skills if _shares_a_word(self.task, wf)]   # Swiggy never runs on a Discord sentence
        if not skills:
            return None
        probs = await self.decider.yes_no({"request": self.task}, [
            prompts.decider_runs_skill(wf.name, wf.description) for wf in skills])
        best = max(range(len(skills)), key=lambda i: probs[i])
        log.info("taught skill check: %s (%.2f)", skills[best].name, probs[best])
        return skills[best] if probs[best] >= SKILL_P else None

    async def _do_adapter(self, args: dict, _prefetch) -> str:
        adapter: AppAdapter = args["adapter"]
        intent: Intent = args["intent"]
        bundle = adapter.bundle_ids[0] if adapter.bundle_ids else None
        await self._progress(intent.description.capitalize(), bundle)
        if intent.risky and not await self._confirm(f"{intent.description.capitalize()}?", None, ConfirmRisk.WRITE):
            raise AgentFailure("Okay, I left it")
        async def confirm(prompt: str, detail: str | None) -> bool:
            ok = await self._confirm(prompt, detail, ConfirmRisk.WRITE)
            self.denied = self.denied or not ok
            return ok

        ctx = Ctx(task=self.task, match=args.get("match"), gemma=self.gemma, ask=self._ask, confirm=confirm,
                  progress=lambda activity: self._progress(activity, bundle), control=self.control,
                  how=args.get("how", "rule"))
        self.spoken = intent.spoken
        try:
            with self.t.stage(f"adapter_{adapter.name}_{intent.key}"):
                return await intent.run(ctx)
        except notch.WidgetFailure as e:
            raise AgentFailure(str(e))
        except osa.OsaError as e:
            log.warning("%s %s failed: %s", adapter.name, intent.key, e)
            if e.not_allowed:
                raise AgentFailure(f"Allow Autm to control {adapter.name} in Privacy › Automation")
            raise AgentFailure(f"{adapter.name} didn't do it: {str(e)[:60]}")

    async def _sounds_like_a_request(self) -> bool:
        """Dictation guard: long voice input that isn't an instruction (e.g. you talking about Autm)."""
        if _ADDRESSED.search(self.task) or tool_select.by_rule(self.task):
            return True
        if len(self.task.split()) <= 12 or not self.decider.ready.is_set():
            return True
        p = await self.decider.check({"request": self.task}, prompts.DECIDER_IS_INSTRUCTION)
        log.info("dictation guard: P(instruction)=%.2f for %d words", p, len(self.task.split()))
        return p >= 0.5

    # MARK: skills

    async def _do_open_app(self, args: dict, _prefetch) -> str:
        bid, name = args.get("bundle_id"), args.get("name")
        if not bid:
            d = await self.decider.choose({"task": self.task}, prompts.DECIDER_WHICH_APP, self.apps.names())
            if d.confidence < policy.MAYBE:
                raise AgentFailure("I'm not sure which app you mean")
            name, bid = d.choice, self.apps.apps[d.choice]
        await self._progress(f"Opening {name.title()}", bid)
        with self.t.stage("launch"):
            await self.control.launch(bid)
        return f"Opened {name.title()}"

    async def _do_key(self, args: dict, _prefetch) -> str:
        combo = args["combo"]
        await self._progress(f"Pressing {combo}")
        with self.t.stage("key"):
            await self.control.key(combo, confirm=rules.is_risky_combo(combo))
        return f"Pressed {combo}"

    async def _do_type_text(self, args: dict, _prefetch) -> str:
        text = args.get("text") or self._quoted() or ""
        if not text:
            raise AgentFailure("Tell me what to type")
        await self._progress("Typing")
        with self.t.stage("type"):
            await self.control.type_text(text, app=await self._front_app(_prefetch))
        return f"Typed “{text[:40]}”"

    async def _do_compose_text(self, _args: dict, prefetch) -> str:
        steps = intents.parse(self.task).steps
        if any(st.verb != "type" for st in steps):
            # "write a reply saying…": the actor clicks Reply, Gemma only supplies the words
            tree = await self._settle(prefetch)
            return await self.actor().run(self.task, steps, tree)
        tree = await self._settle(prefetch)
        context = self._focused_label(tree) if tree else None
        await self._progress("Writing")
        with self.t.stage("gemma_compose"):
            text = await self.text.compose(self.task, context)
        if not text:
            raise AgentFailure("I couldn't come up with anything")
        await self._progress("Typing it in")
        with self.t.stage("type"):
            await self.control.type_text(text, app=tree.app if tree else None)
        return f"Wrote {len(text.split())} words"

    async def _do_terminal(self, _args: dict, prefetch) -> str:
        visible = await self._visible_terminal(prefetch)
        if cmd := rules.literal_command(self.task):              # "run `ls -la`": exactly what you said
            why = "as you said"
        else:
            await self._progress("Working out the command")
            with self.t.stage("gemma_command"):
                try:
                    cmd, why = await self.gemma.command(self.task)
                except ValueError:                           # Gemma's reply wasn't JSON, twice
                    raise AgentFailure("I couldn't work out a command for that")
        if not cmd:
            raise AgentFailure(why or "That's not something I can do from the terminal")
        # ending processes only when you said to: "mute the browser" once became `killall -9 Safari`
        if re.search(r"\b(?:killall|pkill|kill)\b", cmd) and not re.search(r"\b(?:kill|quit|close|stop|end|force)\b", self.task, re.I):
            raise AgentFailure("That would have closed an app, which isn't what you asked, so I didn't run it")
        check = policy.check_command(cmd)
        log.info("command %r -> %s (%s)", cmd, check.verdict, check.reason)
        if check.verdict is Verdict.BLOCK:
            raise AgentFailure(f"I won't run that: it {check.reason}")
        if check.verdict is Verdict.CONFIRM:
            if not await self._confirm("Run this command?", cmd, ConfirmRisk.TERMINAL):
                raise AgentFailure("Okay, I didn't run it")
        if visible:
            return await self._run_visibly(cmd, *visible)
        await self._progress(f"$ {cmd}"[:40])
        with self.t.stage("run"):
            result = await terminal.run(cmd)
        if result.code is None:
            # reading Desktop/Documents/Downloads the first time triggers a macOS "allow access" prompt
            # that silently blocks the command until you answer it
            if m := re.search(r"~/(Desktop|Documents|Downloads)|/Users/[^/]+/(Desktop|Documents|Downloads)", cmd):
                folder = m.group(1) or m.group(2)
                raise AgentFailure(f"macOS is asking to let Autm read {folder}. Click Allow, then ask again")
            raise AgentFailure("The command took too long, so I stopped it")
        output = guard.redact(result.output)                 # Gemma and the log never see secrets
        log.info("command exit=%s output=%r", result.code, output[:300])
        shown = f"$ {cmd}" if len(cmd) <= 48 else f"$ {cmd[:47]}…"
        if not output.strip():
            return f"{shown} (done)" if result.code == 0 else f"{shown} failed (exit {result.code})"
        lines = [ln.strip() for ln in output.strip().splitlines() if ln.strip()]
        if len(lines) <= 2 and sum(map(len, lines)) <= 70:
            return f"{shown} → {' · '.join(lines)}"            # short: exactly what it printed
        with self.t.stage("gemma_answer"):
            answer = guard.redact(await self.gemma.answer(self.task, output))
        return f"{answer} ({shown})"

    async def _visible_terminal(self, prefetch) -> tuple[str, str] | None:
        """(bundle id, name) of the terminal to type into, when the request means one you can see:
        it names a terminal app, follows "open Ghostty and …", or a terminal is in front and you said run."""
        installed = {bid: name for bid, name in TERMINAL_APPS.items() if bid in self.apps.apps.values()}
        low = self.task.lower()
        for bid, name in installed.items():
            if re.search(rf"\b(?:in|into|on|using|with)\s+(?:the\s+|a\s+|my\s+)?{re.escape(name.lower())}\b", low):
                return bid, name
        if self.context_app in installed:
            return self.context_app, installed[self.context_app]
        if re.search(r"\b(?:in|into|on)\s+(?:the\s+|a\s+|my\s+)?terminal\b", low):
            tree = await self._settle(prefetch)
            if tree is not None and tree.app in installed:
                return tree.app, installed[tree.app]
            pick = next((b for b in TERMINAL_APPS if b in installed), None)
            return (pick, installed[pick]) if pick else None
        tree = await self._settle(prefetch)
        if tree is not None and tree.app in installed and re.match(r"^(?:run|execute|type)\b", low):
            return tree.app, installed[tree.app]
        return None

    async def _run_visibly(self, cmd: str, bid: str, name: str) -> str:
        """Type the command into a terminal window you can watch, then press Return."""
        await self._progress(f"Running in {name}", bid)
        if bid == "com.apple.Terminal":
            await osa.run(f'tell application "Terminal"\nactivate\ndo script {osa.quote(cmd)}\nend tell')
            return f"Ran it in Terminal: $ {cmd}"[:120]
        await self.control.launch(bid)
        for _ in range(15):
            tree = await self._tree("frontmost")
            if tree is not None and tree.app == bid:
                break
            await asyncio.sleep(0.2)
        else:
            raise AgentFailure(f"{name} didn't come to the front, so I didn't type anything")
        await self.control.type_text(cmd, app=bid)          # refused if another app takes the front
        await self.control.key("return", app=bid)
        return f"Ran it in {name}: $ {cmd}"[:120]

    async def _do_form_fill(self, _args: dict, prefetch) -> str:
        tree = await self._settle(prefetch) or await self._tree("frontmost", required=True)
        return await self.actor().fill_form(self.task, tree)

    # MARK: big jobs as one script

    async def _do_bulk(self, _args: dict, _prefetch) -> str:
        from ..terminal import mux

        async def confirm(prompt: str, detail: str | None) -> bool:
            ok = await self._confirm(prompt, detail, ConfirmRisk.TERMINAL)
            self.denied = self.denied or not ok
            return ok
        if self._budget is not None:                          # a batch can take minutes
            self._budget.reschedule(asyncio.get_running_loop().time() + bulk.RUN_TIMEOUT + 60)
        try:
            return await bulk.run(self.task, self.gemma, mux(), confirm, lambda a: self._progress(a[:40]))
        except bulk.BulkFailure as e:
            raise AgentFailure(str(e)[:110])

    # MARK: learning

    async def _do_teach(self, args: dict, _prefetch) -> str:
        if self.teacher.recording:
            raise AgentFailure("I'm already watching; say “done” when you're finished")
        return await self.teacher.run(self.s, self.gemma, args.get("hint", ""), progress=self._progress,
                                      library=self.skills, ask=lambda q: self._ask(q))

    async def _do_look(self, _args: dict, _prefetch) -> str:
        """Eyes: screenshot the front window, read it (OCR), and let Gemma's vision answer."""
        await self._progress("Looking at your screen")
        target = "screen" if answers.WHOLE_SCREEN.search(self.task) else "window"
        with self.t.stage("look"):
            try:
                st = await self.control.screen_text(target, keep_image=True)
            except ControlError:
                st = None
            if target == "window" and (st is None or not st.path):   # the desktop: no front window to read
                st = await self.control.screen_text("screen", keep_image=True)
        if not st.path:
            raise AgentFailure("I couldn't see the screen. Allow Screen Recording in Privacy & Security")
        await self._progress("Reading it", st.app or None)
        with self.t.stage("see"):
            answer = await self.eyes.look(st.path, self.task, eyes.as_text(st))
        if not answer:
            raise AgentFailure("I looked, but couldn't make sense of it")
        self.spoken = True
        if len(answer) > 120:                          # the whole answer goes to Ask Autm; the notch gets the start
            await self.s.send("chat_reply", ChatReply(text=answer, task=False))
        return answer

    def _question(self) -> bool:
        from .chat import is_action
        if is_action(self.task, self.apps):
            return False
        return bool(answers.QUESTION.match(self.task)) or self.answerer.follows_on(self.task)

    def _has_writer(self) -> bool:
        return self.gemma is not None and hasattr(self.gemma, "tool_calls") and type(self.gemma).__name__ != "NoWriter"

    async def _do_assistant(self, args: dict, prefetch) -> str:
        """The general assistant (agent/assistant.py): the writer picks one move with the request, the
        recent conversation and the screen in view; tools run as usual (confirm cards and all)."""
        from ..models.writer import NoModel
        from ..tools.calls import checked_call

        tree = await self._settle(prefetch)
        app = self._app_name(tree.app) if tree and tree.app else None
        history = self.conversation.history()
        ctx = assistant.context(history, app, assistant.screen_text(tree))
        prefer: list[Tool] = list(args.get("prefer") or [])
        names = {t.name for t in prefer} | set(self.advice.avoid_tools)
        pool = list({t.name: t for t in DECIDER_TOOLS + list(connectors.TOOLS) if t.name not in names}.values())
        tools = prefer + await assistant.toolset(self.decider, self.task, pool)
        await self._progress("Thinking it through")
        try:
            with self.t.stage("assistant"):
                got = await checked_call(self.gemma, self.task, tools, ctx)
        except NoModel:
            skill, sub = await self._fallback_route()
            self._note_route(skill, sub)
            return await getattr(self, f"_do_{skill}")(sub, prefetch)
        log.info("assistant %r -> %s %s", self.task, got.tool.name if got.tool else None,
                 {k: (v[:60] if isinstance(v, str) else v) for k, v in got.args.items()})
        if hasattr(self, "trace"):
            self.trace["assistant"] = {"tool": got.tool.name if got.tool else None, "error": got.error}
        t = got.tool
        if t is None:
            raise AgentFailure("I'm not sure what to do with that. Can you say it another way?")
        if got.error:                               # still invalid after the retry: the tool asks for what it needs
            got.args = {}
        if t is assistant.SAY:
            self.spoken = True
            return str(got.args.get("text") or "Okay")
        if t is assistant.ON_SCREEN:
            if not self._autopilot_on():
                raise AgentFailure("That needs Autopilot. Turn it on in Settings › Skills")
            return await self._autopilot(str(got.args.get("goal") or self.task))
        if t is assistant.OPEN:
            name = str(got.args.get("name") or "")
            if m := rules.match(f"open {name}", self.apps):
                self._note_route(m.skill, m.args)
                return await getattr(self, f"_do_{m.skill}")(m.args, prefetch)
            raise AgentFailure(f"I couldn't find {name or 'that'} on this Mac")
        # policy for the quiet widgets (a question never changes them); anything that sends asks on a card anyway,
        # and "just ask them about the MOU" rightly needn't say "email" when the chat already did
        if t.domain in tool_select.QUIET_DOMAINS and (why := tool_select.allowed(t, self.task)):
            log.info("assistant pick %s refused by policy: %s", t.name, why)
            raise AgentFailure("I'm not sure what to do with that. Can you say it another way?")
        pick = tool_select.Pick(t, None, "assistant", 1.0, args=got.args)
        self._note_route("tool", {"pick": pick})
        return await self._do_tool(self._tool_args(pick), prefetch)

    async def _do_answer(self, _args: dict, _prefetch) -> str:
        """A question: looked up online when it's about right now (and Settings allow), else Gemma on this Mac."""
        from ..settings import load_prefs
        live = bool(load_prefs().get("live_answers", True))
        need = answers.live_need(self.task, last_fx=self.answerer.last_fx)
        await self._progress("Looking it up" if live and need is not None else "Thinking")
        with self.t.stage("answer"):
            said = await self.answerer.answer(self.task, self.gemma, live=live, home=answers.home_currency())
        self.trace["answer"] = {"live": live, "need": need.kind if need else None}
        self.spoken = True
        if len(said) > 120:
            await self.s.send("chat_reply", ChatReply(text=said, task=False))
        return said

    async def _do_routine(self, args: dict, _prefetch) -> str:
        """Save a spoken routine: its steps are requests, run in order like a chain when you say it."""
        trigger, said = args["trigger"], args["steps"]
        parts = [p for p in tool_select.clauses(said) if p.strip()] or \
            [p for p in re.split(r",\s*(?:and\s+)?|\s+and then\s+|\s+then\s+", said) if p.strip()]
        # "open Cursor, my terminal and Spotify": a list after one verb is one step per item
        steps: list[str] = []
        for p in parts:
            p = re.sub(r"^(?:you\s+(?:will|should|can)\s+|and\s+|then\s+)", "", p.strip(), flags=re.I)
            m = re.match(r"^(open|launch|start|close|quit)\s+(.+)$", p, re.I)
            items = re.split(r",\s*|\s+and\s+", m.group(2)) if m else []
            if m and len(items) > 1 and all(self.apps.find(i) for i in items):
                steps += [f"{m.group(1)} {i.strip()}" for i in items]
            elif steps and not tool_select.instruction(rules.clean(p) or p) and self.apps.find(p):
                steps.append(f"{steps[-1].split()[0]} {p}")      # "open Cursor, my terminal": the verb carries over
            else:
                steps.append(p)
        if not steps:
            raise AgentFailure("What should happen when you say it?")
        wf = workflows.Workflow(name=trigger, description=f"When you say “{trigger}”: {said}"[:200], triggers=[trigger],
                                steps=[workflows.WStep(kind="request", app="", say=s) for s in steps])
        self.skills.save(wf)
        return f"Saved “{trigger}”: {len(steps)} step{'s' if len(steps) != 1 else ''}. Say “{trigger}” to run it"

    async def _do_workflow(self, args: dict, _prefetch) -> str:
        wf: workflows.Workflow = args["workflow"]
        params = dict(args.get("params") or {})
        fill = lambda text: re.sub(r"\{(\w+)\}", lambda m: params.get(m.group(1), m.group(0)), text)   # noqa: E731
        if wf.steps and all(s.kind == "goal" for s in wf.steps):      # a Skill Store goal: Autopilot does it
            params = {**wf.guess(self.task), **params}                 # said differently: "… to newtown"
            for name, what in wf.params.items():
                if not params.get(name):
                    answer = await self._ask(f"{what[:1].upper()}{what[1:]}?"[:80])
                    if not answer:
                        raise AgentFailure("Okay, never mind")
                    params[name] = answer
            await self._progress(f"Running {wf.name}"[:40])
            return await self._autopilot(" Then: ".join(fill(s.say) for s in wf.steps), title=wf.name)
        if wf.steps and all(s.kind == "request" for s in wf.steps):   # a spoken routine: each step is a request
            return await self._do_chain({"parts": [fill(s.say) for s in wf.steps]}, _prefetch)
        await self._progress(f"Running {wf.name}"[:40], wf.app)
        return await workflows.run(wf, dict(args.get("params") or {}), self.actor(), self.task,
                                   control=self.control, ask=self._ask)

    async def _do_no_model(self, _args: dict, _prefetch) -> str:
        if getattr(self.decider, "label", None) == "clef":
            raise AgentFailure("Clef is still loading, so I only know exact commands. Try again in a moment")
        raise AgentFailure("I didn't understand that. Turn Clef on, or add an API key in Settings › Models")

    async def _do_ask_user(self, _args: dict, _prefetch) -> str:
        raise AgentFailure("I'm not sure what you mean. Try saying it another way")

    async def _do_quit_app(self, args: dict, prefetch) -> str:
        bid, name = args.get("bundle_id"), args.get("name")
        if not bid:
            tree = await self._settle(prefetch)
            bid = tree.app if tree else None
            name = self._app_name(bid) if bid else None
        if not bid or bid in NEVER_QUIT:
            raise AgentFailure("Which app should I close?")
        name = (name or self._app_name(bid)).title()
        if bid == "com.apple.finder":
            await osa.run('tell application id "com.apple.finder" to close every window')
            return "Closed Finder's windows"
        if await osa.run(f"application id {osa.quote(bid)} is running") != "true":
            # no window, but its helper may still run (Steam, Docker): only when you said so ("close the
            # process", "it's running in the background"), end what runs from inside the app
            if not re.search(r"\b(?:process(?:es)?|background|helper)\b", self.task, re.I):
                return f"{name} isn't open"
            pids = await _app_processes(name)
            if not pids:
                return f"{name} isn't open"
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            return f"Closed {name}'s background process" + ("es" if len(pids) > 1 else "")
        await self._progress(f"Closing {name}", bid)
        try:
            await osa.run(f"tell application id {osa.quote(bid)} to quit", timeout=15)   # the app asks to save, if it needs to
        except osa.OsaError as e:
            if "-128" not in str(e):                        # -128: the app answered "cancelled"
                raise
            # Dia (and browsers set to warn before quitting) refuse an Apple Event quit; a browser keeps
            # its tabs for next time, so ending it the way the Dock's Quit does is safe. Others may hold
            # unsaved work: leave those to you.
            if bid.lower() not in web_tools.BROWSERS:
                raise AgentFailure(f"{name} asked to confirm quitting, so I left it open")
            pid = await _pid_of(bid)                         # no System Events: that needs another permission
            if pid is None:
                raise AgentFailure(f"{name} asked to confirm quitting, so I left it open")
            os.kill(pid, signal.SIGTERM)
        return f"Closed {name}"

    async def _do_hide_app(self, args: dict, prefetch) -> str:
        bid, name = args.get("bundle_id"), args.get("name")
        if not bid:
            tree = await self._settle(prefetch)
            bid = tree.app if tree else None
        if not bid:
            raise AgentFailure("Which app should I hide?")
        await osa.run('tell application "System Events" to set visible of '
                      f"(first process whose bundle identifier is {osa.quote(bid)}) to false")
        return f"Hid {(name or self._app_name(bid)).title()}"

    async def _do_compound(self, args: dict, _prefetch) -> str:
        """"open WhatsApp and message Archie …": open the app, wait until it's in front, then do the
        rest with that app as the context (its adapter, its screen)."""
        bid, name, rest = args["bundle_id"], args["name"], args["rest"]
        await self._progress(f"Opening {name.title()}", bid)
        await self.control.launch(bid)
        tree = None
        for _ in range(15):                                   # up to ~3 s for it to come to the front
            tree = await self._tree("frontmost")
            if tree is not None and tree.app == bid:
                break
            await asyncio.sleep(0.2)
        self.task, self.context_app = rules.clean(rest) or rest, bid
        done = asyncio.get_running_loop().create_future()
        done.set_result(tree)
        skill, sub = await self._route(done)
        self._note_route(skill, sub)
        log.info("then %r -> %s", self.task, skill)
        if skill == "compound":
            raise AgentFailure("That's a lot at once. Try one step at a time")
        return await getattr(self, f"_do_{skill}")(sub, done)

    def _note_route(self, skill: str, args: dict) -> None:
        if pick := args.get("pick"):
            t = pick.tool
            self.routed = (skill, t.app.name if t.app else {"mac": "Mac", "notch": "Notch"}.get(t.domain, t.domain),
                           t.name.split(".", 1)[1])
            return
        adapter, intent = args.get("adapter"), args.get("intent")
        self.routed = (skill, getattr(adapter, "name", None), getattr(intent, "key", None))

    async def _do_ui_action(self, args: dict, prefetch) -> str:
        """Clef's clicks; a longer request they can't finish goes to Autopilot (vision + accessibility)."""
        try:
            return await self._ui_action(args, prefetch)
        except (AgentFailure, ActorFailure) as e:
            if len(self.task.split()) > 4 and self._can_autopilot(e):
                log.info("ui_action failed (%s); Autopilot takes over", e)
                return await self._autopilot(self.task)
            raise

    async def _ui_action(self, _args: dict, prefetch) -> str:
        """Clef-first: rules split the request into steps; each is matched, decided and verified."""
        tree = await self._settle(prefetch) or await self._tree("frontmost", required=True)
        steps = intents.parse(self.task).steps
        if steps and all(s.implied for s in steps):
            # no verb ("bit more", "full sound"): only act if something on screen is named exactly that,
            # never on a loose match (that clicked a random song once)
            wanted = {re.sub(r"\W+", " ", s.target).strip().lower() for s in steps}
            labels = {re.sub(r"\W+", " ", e.label).strip().lower() for e in snapshot.elements(tree)}
            if not wanted <= labels:
                raise AgentFailure(f"I'm not sure what “{self.task[:40]}” means. Try saying what to do")
        if len(steps) > policy.MAX_STEPS:
            raise AgentFailure("That needs too many steps; try one part at a time")
        try:
            if _needs_plan(self.task, steps):
                return await asyncio.wait_for(self._plan_and_act(tree), policy.MAX_SECONDS)
            try:
                return await asyncio.wait_for(self.actor().run(self.task, steps, tree), policy.MAX_SECONDS)
            except ActorFailure as e:
                # a short explicit click that isn't there stays a "couldn't find" (you were already asked
                # which one); longer or chained requests get a plan from the live screen instead
                if "couldn't find" not in str(e) or len(self.task.split()) <= 5 or not hasattr(self.gemma, "generate_json"):
                    raise
                log.info("rule steps failed (%s); planning instead", e)
                fresh = await self._tree(tree.app) or tree
                return await asyncio.wait_for(self._plan_and_act(fresh), policy.MAX_SECONDS)
        except TimeoutError:
            raise AgentFailure("That took too long, so I stopped")

    async def _plan_and_act(self, tree: Tree) -> str:
        """Gemma plans what's left from the live screen; Clef does each step; repeat until done
        (Gemma returns no steps), up to 3 rounds. Return after typing a message always asks first."""
        actor = self.actor()
        app, name = tree.app, self._app_name(tree.app).title()
        tree, els = await actor.observe(app)
        done: list[str] = []
        last_plan: list[str] = []
        for _round in range(3):
            await self._progress("Working out the steps", app)
            with self.t.stage("gemma_plan"):
                steps = await planner.plan(self.gemma, self.task, els, name, done)
            described = [st.describe() for st in steps]
            if not steps or described == last_plan:
                break
            last_plan = described
            message: str | None = None
            for st in steps:
                if st.verb == "key" and (st.combo or "") == "return" and message is not None:
                    if not await self._confirm(f"Send “{message[:50]}”?", f"in {name}", ConfirmRisk.WRITE):
                        raise AgentFailure("Okay, I didn't send it")
                try:
                    tree, els = await actor.step(self.task, st, tree, els, index=len(done))
                except ActorFailure as e:
                    if "couldn't find" not in str(e) or _round == 2:
                        raise
                    done.append(f"could not {st.describe()}")
                    break
                done.append(_past(st))
                message = st.text if st.verb == "type" and _MESSAGE_FIELD.search(f"{st.target} {name}") else (
                    message if st.verb == "key" else None)
            else:
                continue
        if not done:
            raise AgentFailure(f"I couldn't work out how to do that in {name}")
        ok = [d for d in done if not d.startswith("could not")]
        return ("Done: " + "; ".join(ok))[:120] if ok else f"I couldn't do that in {name}"

    # MARK: Autopilot (multi-step goals on screen: vision + accessibility)

    async def _do_autopilot(self, args: dict, _prefetch) -> str:
        return await self._autopilot(str(args.get("goal") or self.task))

    def _autopilot_on(self) -> bool:
        from ..settings import load_prefs
        # the screenshot model helps, but Clef (and the writer, reading the list of boxes) can drive without it
        return bool(load_prefs().get("autopilot", True)) and (self.eyes is not None or self.decider.ready.is_set())

    def _can_autopilot(self, e: Exception) -> bool:
        """Hand a failure to Autopilot only when nothing was refused and it wasn't a permission problem."""
        text = str(e)
        return (self._autopilot_on() and not self.denied and not text.startswith(("Okay", "Allow", "Stopped"))
                and "never mind" not in text)

    async def _autopilot(self, goal: str, done: list[str] | None = None, title: str | None = None) -> str:
        from ..settings import load_prefs
        prefs = load_prefs()
        if self._budget is not None:              # more time than a normal task: it works page by page
            self._budget.reschedule(asyncio.get_running_loop().time() + autopilot.MAX_SECONDS + 130)

        async def confirm(prompt: str, detail: str | None) -> bool:
            ok = await self._confirm(prompt, detail, ConfirmRisk.WRITE)
            self.denied = self.denied or not ok
            return ok

        hooks = autopilot.Hooks(
            progress=lambda activity: self._progress(activity[:40]),
            confirm=confirm,
            ask=lambda q: self._ask(q),
            steps=lambda steps: self.s.send("task_steps", steps),
            find_app=self.apps.find,
            app_name=self._app_name)
        # a website goal: Playwright reads the page as text and acts by ref; native apps and pages the
        # snapshot can't read (canvases) go on to the screenshot Autopilot below
        if done is None and prefs.get("browser_tool", True) and browser_pilot.wants(goal) and browser_tool.available():
            try:
                session = await browser_tool.shared(confirm)
                await self._progress(f"Browser: {(title or goal)[:30]}")
                return await browser_pilot.BrowserPilot(session, self.gemma, self.eyes,
                                                        progress=lambda s: self._progress(s[:40])).run(goal)
            except autopilot.Finished as f:
                raise AgentFailure(f.summary)
            except browser_pilot.NotEnough as e:
                log.info("browser pilot: %s; using the screen instead", e)
            except Exception as e:                       # Chrome missing, Playwright broken: the screen way
                log.warning("browser pilot unavailable (%s); using the screen instead", str(e)[:120])
        pilot = autopilot.Autopilot(self.control, self.eyes, self.gemma, hooks,
                                    driver=str(prefs.get("autopilot_driver", "autm")),
                                    max_actions=int(prefs.get("autopilot_steps", autopilot.MAX_ACTIONS)),
                                    decider=self.decider)
        await self._progress(f"Autopilot: {(title or goal)[:28]}")
        try:
            summary = await pilot.run(goal, done)
        except autopilot.Finished as f:
            raise AgentFailure(f.summary)
        except mcp_client.McpError as e:
            raise AgentFailure(str(e)[:120])
        finally:
            if hasattr(self, "trace"):
                self.trace["autopilot"] = {"goal": goal[:120], "driver": pilot.driver,
                                           "turns": [t.did[:100] for t in pilot.turns]}
        return summary

    # MARK: helpers

    async def _tree(self, app: str, required: bool = False) -> Tree | None:
        try:
            with self.t.stage("tree"):
                return await self.control.get_tree(app, max_depth=25, max_nodes=500)
        except ControlError:
            if required:
                raise
            return None

    async def _front_app(self, prefetch: asyncio.Task) -> str | None:
        tree = await self._settle(prefetch)
        return tree.app if tree else None

    async def _settle(self, prefetch: asyncio.Task) -> Tree | None:
        try:
            return await prefetch
        except Exception:
            return None

    async def _progress(self, activity: str, bundle_id: str | None = None) -> None:
        app = AppRef(bundle_id=bundle_id) if bundle_id and bundle_id != "frontmost" else None
        await self.s.send("task_progress", TaskProgress(activity=activity, app=app))

    async def _ask(self, question: str, suggestions: list[str] | None = None) -> str:
        """Ask the user (answered by voice or a click); empty string if they cancel or say nothing."""
        try:
            _, reply = await self.s.request("ask", Ask(question=question[:80], suggestions=suggestions), timeout=30)
        except TimeoutError:
            self.trace["asks"].append({"q": question, "a": None})
            return ""
        answer = reply.text.strip() if isinstance(reply, AskResult) else ""
        self.trace["asks"].append({"q": question, "a": answer})
        if _CANCEL_ANSWER.match(answer) and answer.lower() not in {x.lower() for x in suggestions or []}:
            log.info("ask %r answered %r: cancelled", question, answer)
            return ""                                  # "no cancel" isn't the dish to order
        return answer

    async def _confirm(self, prompt: str, detail: str | None, risk: ConfirmRisk) -> bool:
        try:
            _, reply = await self.s.request("confirm", Confirm(prompt=prompt[:80], detail=detail, risk=risk), timeout=120)
        except TimeoutError:
            self.trace["confirms"].append({"q": prompt, "approved": None})
            return False
        approved = isinstance(reply, ConfirmResult) and reply.approved
        self.trace["confirms"].append({"q": prompt, "detail": detail, "approved": approved})
        return approved

    def _app_name(self, bundle_id: str | None) -> str:
        if not bundle_id:
            return "unknown"
        for name, bid in self.apps.apps.items():
            if bid == bundle_id:
                return name
        return bundle_id.rsplit(".", 1)[-1]

    def _focused_label(self, tree: Tree) -> str | None:
        for it in prune(tree.nodes, 500):
            if it.node.focused:
                return self._label(it)
        return None

    @staticmethod
    def _label(it: Item) -> str:
        n = it.node
        role = re.sub(r"(?<!^)(?=[A-Z])", " ", n.role.removeprefix("AX")).lower()
        text = n.title or (n.value[:30] if n.value else "")
        return f'{role} "{text}"' if text else role

    def _quoted(self) -> str | None:
        m = _QUOTED.search(self.task)
        return m.group(1) if m else None
