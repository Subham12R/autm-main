"""The agent loop (spec 8): route, then observe -> decide -> act -> verify.

Rules first (~0 ms), Laya for every decision (~20 ms), Gemma only to write words. The click and
form paths run through the Laya-first actor (autm.actor); its only path to Gemma is TextNeed.
Every task narrates itself in the notch and logs per-stage timings.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from ..actor import intent as intents
from .. import guard, prompts
from ..actor.actor import Actor, ActorFailure
from ..actor.log import DecisionLog
from ..actor.text_need import TextNeed
from ..control import Control, ControlError
from ..learn import jobs, teach
from ..learn import workflow as workflows
from ..learn.workflow import Library
from ..models.base import Timings
from ..perception.tree_prune import Item, prune
from ..protocol import (AppRef, Ask, AskResult, Confirm, ConfirmResult, ConfirmRisk, TaskFinished, TaskProgress,
                        TaskStarted, Tree)
from . import osa, policy, rules, terminal
from . import planner
from .conversation import Conversation
from ..perception import snapshot
from .apps import ADAPTERS, AppAdapter, Ctx, Intent
from .policy import Verdict

log = logging.getLogger("autm.agent")

GEMMA_SKILLS = {"compose_text", "terminal", "teach"}
TERMINAL_APPS = {"com.mitchellh.ghostty": "Ghostty", "com.googlecode.iterm2": "iTerm", "dev.warp.Warp-Stable": "Warp",
                 "com.apple.Terminal": "Terminal"}     # preference order when you just say "the terminal"
NEVER_QUIT = {"com.autm.app", "com.apple.loginwindow", "com.apple.dock", "com.apple.systemuiserver"}

# verbs that change *which kind* of thing happens: if the request says one and Laya's pick among an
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


def _verb_conflict(task: str, intent: Intent) -> str | None:
    said = set(re.findall(r"[a-z]+", task.lower())) & _CONTROL_VERBS
    offered = set(re.findall(r"[a-z]+", f"{intent.key} {intent.description}".lower()))
    missing = said - offered
    return min(missing) if said and missing == said else None   # form_fill, ui_action and workflows make no Gemma calls
SKILL_P = 0.70          # Laya yes/no needed to run a taught skill whose trigger wasn't said verbatim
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


class AgentFailure(Exception):
    """Stop the task with a message for the notch."""


class AgentLoop:
    def __init__(self, session: Any, laya: Any, gemma: Any, apps: rules.AppIndex, control: Control | None = None,
                 decisions: DecisionLog | None = None, teacher: teach.Teacher | None = None,
                 skills: Library | None = None, on_trained: Any = None, conversation: Conversation | None = None):
        self.s = session
        self.laya = laya
        self.gemma = gemma
        self.text = TextNeed(gemma)
        self.apps = apps
        self.control = control or Control(session)
        self.decisions = decisions or DecisionLog()
        self.teacher = teacher or teach.Teacher()
        self.skills = skills or Library()
        self.on_trained = on_trained
        self.task = ""
        self.t = Timings()
        self.conversation = conversation or Conversation()
        self.context_app: str | None = None      # set by "open X and …": the rest is about X
        self.routed: tuple[str, str | None, str | None] = ("", None, None)

    def actor(self) -> Actor:
        return Actor(self.control, self.laya, self.text, decisions=self.decisions, ask=self._ask,
                     confirm=lambda prompt, detail: self._confirm(prompt, detail, ConfirmRisk.DESTRUCTIVE),
                     progress=self._progress, timings=self.t, app_name=self._app_name)

    # MARK: entry

    async def run(self, text: str, source: str = "text") -> None:
        self.task = rules.clean(text) or text
        self.t = Timings()
        if follow := self.conversation.follow_up(self.task):
            log.info("follow-up %r -> %r", self.task, follow)
            self.task = follow
        await self.s.send("task_started", TaskStarted(label=text[:60], activity="Thinking"))
        prefetch = asyncio.create_task(self._tree("frontmost"))       # observe while we route
        ok, summary = False, "Something went wrong"
        try:
            if source == "voice" and not await self._sounds_like_a_request():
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
                    summary = await asyncio.wait_for(handler(args, prefetch), policy.TASK_TIMEOUT)
                except TimeoutError:
                    raise AgentFailure("That took too long, so I stopped")
            ok = True
        except asyncio.CancelledError:
            summary = "Stopped"
        except (AgentFailure, ActorFailure) as e:
            summary = str(e)
        except ControlError as e:
            summary = FRIENDLY.get(e.code, e.message)
            log.warning("control error: %s", e)
        except Exception:
            log.exception("task failed")
        finally:
            prefetch.cancel()
            skill, adapter, intent = self.routed
            if skill:
                self.conversation.record(self.task, skill, adapter, intent, ok)
            log.info("task done ok=%s %r gemma_calls=%d | %s", ok, summary, self.text.calls, self.t.summary())
        await self.s.send("task_finished", TaskFinished(ok=ok, summary=summary[:120]))

    async def _route(self, prefetch: asyncio.Task) -> tuple[str, dict]:
        if (hint := teach.is_teach(self.task)) is not None:  # "learn this" / "learn how to X"
            return "teach", {"hint": hint}
        if teach.is_train(self.task):
            return "train", {}
        if teach.is_rollback(self.task):
            return "rollback", {}
        if found := self.skills.match(self.task):           # a taught skill's trigger phrase
            return "workflow", {"workflow": found[0], "params": found[1]}
        if m := rules.match(self.task, self.apps):          # exact commands: open X, press Y, type "Z"
            return m.skill, m.args
        if found := await self._adapter_for(prefetch):       # the app's own scripting beats clicking
            adapter, intent, match = found
            return "adapter", {"adapter": adapter, "intent": intent, "match": match}
        if wf := await self._taught_skill_for():             # said differently than the trigger
            return "workflow", {"workflow": wf, "params": {}}
        if h := rules.hint(self.task):                        # strong keywords
            return h, {}
        if not self.laya.ready.is_set():
            await self._progress("Getting ready…")
        d = await self.laya.route(self.task)                  # yes/no per skill, ~20 ms
        log.info("laya route %s (%.2f) %s", d.choice, d.confidence, {k: round(v, 2) for k, v in d.probabilities.items()})
        return d.choice, {}

    # MARK: adapters (tier 1: the app's own scripting)

    async def _adapter_for(self, prefetch: asyncio.Task) -> tuple[AppAdapter, Intent, Any] | None:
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
                    return a, intent, m
        scoped = [a for a in candidates if not a.always]
        if not scoped or not self.laya.ready.is_set():
            return None
        options: dict[str, tuple[AppAdapter, Intent]] = {}
        for a in scoped:                                      # Laya picks within a small, closed set
            for intent in a.intents:
                if intent.named_only and a not in named:
                    continue
                label = intent.description if len(scoped) == 1 else f"{a.name}: {intent.description}"
                options[label] = (a, intent)
        d = await self.laya.choose({"request": self.task, "app": ", ".join(a.name for a in scoped)},
                                   prompts.LAYA_WHICH_INTENT, list(options) + ["something else"])
        log.info("adapter choice %r (%.2f)", d.choice, d.confidence)
        if d.choice in options and d.confidence >= 0.5:
            adapter, intent = options[d.choice]
            if conflict := _verb_conflict(self.task, intent):
                log.info("adapter choice rejected: the request says %r, %r doesn't", conflict, intent.description)
                return None
            return adapter, intent, None
        return None

    async def _taught_skill_for(self) -> workflows.Workflow | None:
        skills = self.skills.all()
        if not skills or not self.laya.ready.is_set() or not hasattr(self.laya, "yes_no"):
            return None
        probs = await self.laya.yes_no({"request": self.task}, [
            prompts.laya_runs_skill(wf.name, wf.description) for wf in skills])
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
        ctx = Ctx(task=self.task, match=args.get("match"), gemma=self.gemma, ask=self._ask,
                  confirm=lambda prompt, detail: self._confirm(prompt, detail, ConfirmRisk.WRITE),
                  progress=lambda activity: self._progress(activity, bundle), control=self.control)
        try:
            with self.t.stage(f"adapter_{adapter.name}_{intent.key}"):
                return await intent.run(ctx)
        except osa.OsaError as e:
            log.warning("%s %s failed: %s", adapter.name, intent.key, e)
            if e.not_allowed:
                raise AgentFailure(f"Allow Autm to control {adapter.name} in Privacy › Automation")
            raise AgentFailure(f"{adapter.name} didn't do it: {str(e)[:60]}")

    async def _sounds_like_a_request(self) -> bool:
        """Dictation guard: long voice input that isn't an instruction (e.g. you talking about Autm)."""
        if len(self.task.split()) <= 12 or not self.laya.ready.is_set():
            return True
        p = await self.laya.check({"request": self.task}, prompts.LAYA_IS_INSTRUCTION)
        log.info("dictation guard: P(instruction)=%.2f for %d words", p, len(self.task.split()))
        return p >= 0.5

    # MARK: skills

    async def _do_open_app(self, args: dict, _prefetch) -> str:
        bid, name = args.get("bundle_id"), args.get("name")
        if not bid:
            d = await self.laya.choose({"task": self.task}, prompts.LAYA_WHICH_APP, self.apps.names())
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
                cmd, why = await self.gemma.command(self.task)
        if not cmd:
            raise AgentFailure(why or "That's not something I can do from the terminal")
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

    # MARK: learning

    async def _do_teach(self, args: dict, _prefetch) -> str:
        if self.teacher.recording:
            raise AgentFailure("I'm already watching; say “done” when you're finished")
        return await self.teacher.run(self.s, self.laya, self.gemma, args.get("hint", ""), progress=self._progress,
                                      library=self.skills, on_trained=self.on_trained)

    async def _do_train(self, _args: dict, _prefetch) -> str:
        await self._progress("Practicing on your corrections")
        from ..actor.log import data_dir
        data = sorted((data_dir() / "skills").glob("*.examples.jsonl"))
        with self.t.stage("train"):
            result = await jobs.train_and_swap(self.laya, data, from_log=True)
        return jobs.summary(result)

    async def _do_rollback(self, _args: dict, _prefetch) -> str:
        name = await jobs.rollback(self.laya)
        return "Back to my original skills" if name == "base" else f"Back to {name}"

    async def _do_workflow(self, args: dict, _prefetch) -> str:
        wf: workflows.Workflow = args["workflow"]
        await self._progress(f"Running {wf.name}"[:40], wf.app)
        return await workflows.run(wf, dict(args.get("params") or {}), self.actor(), self.task,
                                   control=self.control, ask=self._ask)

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
            return f"{name} isn't open"
        await self._progress(f"Closing {name}", bid)
        await osa.run(f"tell application id {osa.quote(bid)} to quit", timeout=15)   # the app asks to save, if it needs to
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
        adapter, intent = args.get("adapter"), args.get("intent")
        self.routed = (skill, getattr(adapter, "name", None), getattr(intent, "key", None))

    async def _do_ui_action(self, _args: dict, prefetch) -> str:
        """Laya-first: rules split the request into steps; each is matched, decided and verified."""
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
        """Gemma plans what's left from the live screen; Laya does each step; repeat until done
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
            return ""
        return reply.text.strip() if isinstance(reply, AskResult) else ""

    async def _confirm(self, prompt: str, detail: str | None, risk: ConfirmRisk) -> bool:
        try:
            _, reply = await self.s.request("confirm", Confirm(prompt=prompt[:80], detail=detail, risk=risk), timeout=120)
        except TimeoutError:
            return False
        return isinstance(reply, ConfirmResult) and reply.approved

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
