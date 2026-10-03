"""The agent loop (spec 8): route, then observe -> decide -> act -> verify.

Rules first (~0 ms), Laya for every decision (~20 ms), Gemma only to write words. Every task
narrates itself in the notch and logs per-stage timings.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from typing import Any

from ..control import Control, ControlError
from ..models.base import Timings
from ..perception.tree_prune import Item, prune
from ..protocol import (AppRef, Ask, AskResult, Confirm, ConfirmResult, ConfirmRisk, TaskFinished, TaskProgress,
                        TaskStarted, Tree)
from . import osa, policy, rules, terminal
from .apps import ADAPTERS, AppAdapter, Ctx, Intent
from .policy import StepCall, Verdict

log = logging.getLogger("autm.agent")

GEMMA_SKILLS = {"compose_text", "terminal", "form_fill"}
TEXT_ENTRY = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"}
_QUOTED = re.compile(r"[\"“‘'](.+?)[\"”’']")

FRIENDLY = {
    "permission_denied": "Allow Accessibility for Autm in System Settings first",
    "app_not_found": "I couldn't find that app",
    "node_not_found": "The window changed before I could click",
    "timeout": "The app stopped responding",
}


class AgentFailure(Exception):
    """Stop the task with a message for the notch."""


class AgentLoop:
    def __init__(self, session: Any, laya: Any, gemma: Any, apps: rules.AppIndex, control: Control | None = None):
        self.s = session
        self.laya = laya
        self.gemma = gemma
        self.apps = apps
        self.control = control or Control(session)
        self.task = ""
        self.history: list[str] = []
        self.t = Timings()

    # MARK: entry

    async def run(self, text: str, source: str = "text") -> None:
        self.task = rules.clean(text) or text
        self.t = Timings()
        await self.s.send("task_started", TaskStarted(label=text[:60], activity="Thinking"))
        prefetch = asyncio.create_task(self._tree("frontmost"))       # observe while we route
        ok, summary = False, "Something went wrong"
        try:
            if source == "voice" and not await self._sounds_like_a_request():
                raise AgentFailure("That sounded like conversation, so I left it")
            with self.t.stage("route"):
                skill, args = await self._route(prefetch)
            log.info("task %r -> %s %s", self.task, skill, {k: v for k, v in args.items() if k != "text"})
            if skill in GEMMA_SKILLS:
                if not self.gemma.loaded:
                    await self._progress("Getting my words ready…")
                self.gemma.prewarm()                                # load in parallel with the rest
            handler = getattr(self, f"_do_{skill}")
            summary = await handler(args, prefetch)
            ok = True
        except asyncio.CancelledError:
            summary = "Stopped"
        except AgentFailure as e:
            summary = str(e)
        except ControlError as e:
            summary = FRIENDLY.get(e.code, e.message)
            log.warning("control error: %s", e)
        except Exception:
            log.exception("task failed")
        finally:
            prefetch.cancel()
            log.info("task done ok=%s %r | %s", ok, summary, self.t.summary())
        await self.s.send("task_finished", TaskFinished(ok=ok, summary=summary[:120]))

    async def _route(self, prefetch: asyncio.Task) -> tuple[str, dict]:
        if m := rules.match(self.task, self.apps):          # exact commands: open X, press Y, type "Z"
            return m.skill, m.args
        if found := await self._adapter_for(prefetch):       # the app's own scripting beats clicking
            adapter, intent, match = found
            return "adapter", {"adapter": adapter, "intent": intent, "match": match}
        if h := rules.hint(self.task):                        # strong keywords
            return h, {}
        if not self.laya.ready.is_set():
            await self._progress("Getting ready…")
        d = await self.laya.route(self.task)                  # yes/no per skill, ~20 ms
        log.info("laya route %s (%.2f) %s", d.choice, d.confidence, {k: round(v, 2) for k, v in d.probabilities.items()})
        return d.choice, {}

    # MARK: adapters (tier 1: the app's own scripting)

    async def _adapter_for(self, prefetch: asyncio.Task) -> tuple[AppAdapter, Intent, Any] | None:
        named = [a for a in ADAPTERS if not a.always and a.mentioned(self.task)]
        candidates = list(named)
        if not named:
            try:
                tree = await asyncio.wait_for(asyncio.shield(prefetch), 0.15)
            except Exception:
                tree = None
            if tree is not None:
                candidates = [a for a in ADAPTERS if tree.app in a.bundle_ids]
        candidates += [a for a in ADAPTERS if a.always]
        for a in candidates:                                  # regex triggers: ~0 ms
            text = a.strip_mention(self.task.lower())
            for intent in a.intents:
                if m := intent.trigger(text):
                    return a, intent, m
        scoped = [a for a in candidates if not a.always]
        if not scoped or not self.laya.ready.is_set():
            return None
        options: dict[str, tuple[AppAdapter, Intent]] = {}
        for a in scoped:                                      # Laya picks within a small, closed set
            for intent in a.intents:
                label = intent.description if len(scoped) == 1 else f"{a.name}: {intent.description}"
                options[label] = (a, intent)
        d = await self.laya.choose({"request": self.task, "app": ", ".join(a.name for a in scoped)},
                                   "Which of these does the request ask for?", list(options) + ["something else"])
        log.info("adapter choice %r (%.2f)", d.choice, d.confidence)
        if d.choice in options and d.confidence >= 0.5:
            return (*options[d.choice], None)
        return None

    async def _do_adapter(self, args: dict, _prefetch) -> str:
        adapter: AppAdapter = args["adapter"]
        intent: Intent = args["intent"]
        bundle = adapter.bundle_ids[0] if adapter.bundle_ids else None
        await self._progress(intent.description.capitalize(), bundle)
        if intent.risky and not await self._confirm(f"{intent.description.capitalize()}?", None, ConfirmRisk.WRITE):
            raise AgentFailure("Okay, I left it")
        ctx = Ctx(task=self.task, match=args.get("match"), gemma=self.gemma, ask=self._ask,
                  confirm=lambda prompt, detail: self._confirm(prompt, detail, ConfirmRisk.WRITE),
                  progress=self._progress)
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
        p = await self.laya.check({"request": self.task},
                                  "This is an instruction for the assistant to do something on the computer.")
        log.info("dictation guard: P(instruction)=%.2f for %d words", p, len(self.task.split()))
        return p >= 0.5

    # MARK: skills

    async def _do_open_app(self, args: dict, _prefetch) -> str:
        bid, name = args.get("bundle_id"), args.get("name")
        if not bid:
            d = await self.laya.choose({"task": self.task}, "Which app does the task want to open?", self.apps.names())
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
            await self.control.key(combo)
        return f"Pressed {combo}"

    async def _do_type_text(self, args: dict, _prefetch) -> str:
        text = args.get("text") or self._quoted() or ""
        if not text:
            raise AgentFailure("Tell me what to type")
        await self._progress("Typing")
        with self.t.stage("type"):
            await self.control.type_text(text)
        return f"Typed “{text[:40]}”"

    async def _do_compose_text(self, _args: dict, prefetch) -> str:
        tree = await self._settle(prefetch)
        context = self._focused_label(tree) if tree else None
        await self._progress("Writing")
        with self.t.stage("gemma_compose"):
            text = await self.gemma.compose(self.task, context)
        if not text:
            raise AgentFailure("I couldn't come up with anything")
        await self._progress("Typing it in")
        with self.t.stage("type"):
            await self.control.type_text(text)
        return f"Wrote {len(text.split())} words"

    async def _do_terminal(self, _args: dict, _prefetch) -> str:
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
        await self._progress(f"Running {cmd[:36]}")
        with self.t.stage("run"):
            result = await terminal.run(cmd)
        if result.code is None:
            # reading Desktop/Documents/Downloads the first time triggers a macOS "allow access" prompt
            # that silently blocks the command until you answer it
            if m := re.search(r"~/(Desktop|Documents|Downloads)|/Users/[^/]+/(Desktop|Documents|Downloads)", cmd):
                folder = m.group(1) or m.group(2)
                raise AgentFailure(f"macOS is asking to let Autm read {folder}. Click Allow, then ask again")
            raise AgentFailure("The command took too long, so I stopped it")
        log.info("command exit=%s output=%r", result.code, result.output[:300])
        if not result.output.strip():
            return "Done" if result.code == 0 else f"It failed (exit {result.code})"
        with self.t.stage("gemma_answer"):
            return await self.gemma.answer(self.task, result.output)

    async def _do_form_fill(self, _args: dict, prefetch) -> str:
        tree = await self._settle(prefetch) or await self._tree("frontmost", required=True)
        items = prune(tree.nodes, 150)
        fields = {it.node.id: self._label(it) for it in items if it.node.role in TEXT_ENTRY and it.node.enabled}
        if not fields:
            raise AgentFailure("I don't see a form to fill")
        await self._progress("Reading the form")
        with self.t.stage("gemma_fill"):
            values = await self.gemma.fill(self.task, fields)
        if not values:
            raise AgentFailure("Your request doesn't say what to put in the form")
        for node_id, value in values.items():
            await self._progress(f"Filling {fields[node_id][:30]}")
            await self.control.click(node_id)
            await self.control.key("cmd+a")
            await self.control.type_text(value)
        return f"Filled {len(values)} field{'s' if len(values) != 1 else ''}"

    async def _do_ask_user(self, _args: dict, _prefetch) -> str:
        raise AgentFailure("I'm not sure what you mean. Try saying it another way")

    async def _do_ui_action(self, _args: dict, prefetch) -> str:
        tree = await self._settle(prefetch) or await self._tree("frontmost", required=True)
        start = time.monotonic()
        stalls = 0
        for step in range(policy.MAX_STEPS):
            if time.monotonic() - start > policy.MAX_SECONDS:
                raise AgentFailure("That took too long, so I stopped")
            items = [it for it in prune(tree.nodes, 120) if it.interactive and it.node.enabled]
            if not items:
                raise AgentFailure("I don't see anything I can click here")
            labels = self._unique_labels(items)
            state = self._state(tree)
            with self.t.stage(f"decide{step}"):
                d = await self.laya.step(state, labels)
            log.info("step %d: target=%s (%.2f) action=%s (%.2f) done=%.2f risky=%.2f", step,
                     labels[d.target] if d.target is not None else None, d.target_confidence,
                     d.action, d.action_confidence, d.done, d.risky)
            # trust the calibrated "is it done?" answer; a "done" action alone must be confident too
            if d.done >= policy.DONE_P or (d.action == "done" and d.action_confidence >= policy.ACT
                                           and d.done >= policy.DONE_P - 0.2):
                return "Done" if self.history else "Looks like that's already done"

            idx = d.target
            if idx is None or d.action == "stuck" or policy.step_call(d.target_confidence, d.risky) is StepCall.ESCALATE:
                await self._progress("Thinking it over")
                self.gemma.prewarm()
                with self.t.stage(f"gemma_rerank{step}"):
                    idx = await self.gemma.rerank(self.task, "; ".join(self.history) or "nothing yet", labels[:20])
                if idx is None:
                    raise AgentFailure("I'm not sure what to do next here")
            item, label = items[idx], labels[idx]

            if policy.needs_confirm(label, d.risky):
                if not await self._confirm(f"{self._verb(d.action)} {label}?", None, ConfirmRisk.DESTRUCTIVE):
                    raise AgentFailure("Okay, I left it as it was")

            await self._progress(f"{self._verb(d.action)} {label}"[:40], tree.app)
            with self.t.stage(f"act{step}"):
                await self._perform(d.action, item, label)
            self.history.append(f"{self._verb(d.action).lower()} {label}")

            before = self._signature(tree)
            await asyncio.sleep(0.15)                         # let the app react
            with self.t.stage(f"observe{step}"):
                tree = await self._tree(tree.app, required=True)
            stalls = stalls + 1 if self._signature(tree) == before else 0
            if stalls >= 2:
                raise AgentFailure("That didn't seem to do anything, so I stopped")
        raise AgentFailure("That needed too many steps, so I stopped")

    async def _perform(self, action: str, item: Item, label: str) -> None:
        node = item.node.id
        if action == "type":
            text = self._quoted()
            if not text:
                self.gemma.prewarm()
                text = await self.gemma.compose(self.task, label)
            await self.control.click(node)
            await self.control.type_text(text)
        elif action == "press a key":
            await self.control.key(rules.parse_combo(self.task) or "return")
        elif action == "scroll":
            await self.control.scroll(dy=400, node_id=node)
        else:
            await self.control.click(node)

    # MARK: helpers

    async def _tree(self, app: str, required: bool = False) -> Tree | None:
        try:
            with self.t.stage("tree"):
                return await self.control.get_tree(app, max_depth=25, max_nodes=500)
        except ControlError:
            if required:
                raise
            return None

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

    def _state(self, tree: Tree) -> dict:
        # most important first: Laya truncates the end of a long state
        return {
            "task": self.task,
            "app": self._app_name(tree.app),
            "done so far": "; ".join(self.history[-2:]) or "nothing yet",
            "focused": self._focused_label(tree) or "nothing",
        }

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

    def _unique_labels(self, items: list[Item]) -> list[str]:
        seen: dict[str, int] = {}
        out = []
        for it in items:
            base = self._label(it)
            seen[base] = seen.get(base, 0) + 1
            out.append(base if seen[base] == 1 else f"{base} ({seen[base]})")
        return out

    @staticmethod
    def _signature(tree: Tree) -> str:
        parts = [f"{it.node.role}|{it.node.title}|{it.node.value}|{it.node.focused}" for it in prune(tree.nodes, 300)]
        return hashlib.md5("\n".join(parts).encode()).hexdigest()

    def _quoted(self) -> str | None:
        m = _QUOTED.search(self.task)
        return m.group(1) if m else None

    @staticmethod
    def _verb(action: str) -> str:
        return {"type": "Typing into", "press a key": "Pressing", "scroll": "Scrolling"}.get(action, "Clicking")
