"""Loopback WebSocket server the Swift app connects to (spec section 9)."""

from __future__ import annotations

import asyncio
import time
import hmac
import logging
import os
from http import HTTPStatus
from typing import Any
from urllib.parse import parse_qs, urlparse

from pydantic import ValidationError
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from . import __version__, guard, settings
from .actor.log import DecisionLog
from .agent.conversation import Conversation
from .agent.answer import Answerer
from .agent.loop import AgentLoop
from .agent.queue import TaskQueue
from .agent.rules import AppIndex
from .models.base import ModelWorker
from .models.kev import KevDecider
from .models.local import LocalEyes, LocalWriter, QwenModel
from .memory import Memory
from .protocol import (
    Envelope,
    ErrorCode,
    ErrorPayload,
    HelloAck,
    Model,
    TaskQueued,
    make,
    parse,
)

log = logging.getLogger("autm.server")


class Session:
    """One connected app. `send` is fire-and-forget; `request` waits for the reply."""

    def __init__(self, ws: Any):
        self.ws = ws
        self._pending: dict[str, asyncio.Future[tuple[Envelope, Model | None]]] = {}

    async def send(self, type_: str, payload: Model | dict | None = None, reply_to: str | None = None) -> str:
        env = make(type_, payload, reply_to)
        await self.ws.send(env.model_dump_json(exclude_none=True))
        return env.id

    async def request(self, type_: str, payload: Model | dict | None = None,
                      timeout: float = 5.0) -> tuple[Envelope, Model | None]:
        env = make(type_, payload)
        fut: asyncio.Future[tuple[Envelope, Model | None]] = asyncio.get_running_loop().create_future()
        self._pending[env.id] = fut
        try:
            await self.ws.send(env.model_dump_json(exclude_none=True))
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(env.id, None)

    def resolve(self, env: Envelope, payload: Model | None) -> bool:
        fut = self._pending.get(env.reply_to or "")
        if fut is None or fut.done():
            return False
        fut.set_result((env, payload))
        return True


class Backend:
    def __init__(self, token: str, demo: str | None = None, load_models: bool = True):
        self.token = token
        self.demo = demo
        self.load_models = load_models
        self.worker = ModelWorker()                        # every MLX model: Kev, Qwen, the speech engines
        # everything thinks on this Mac: Kev decides (one prefill per decision); Qwen3.5-4B writes and
        # reads screenshots. While Kev loads (or if it can't), only the exact rules run
        self.kev = KevDecider(self.worker)
        self.qwen = QwenModel(self.worker)
        self.writer = LocalWriter(self.qwen)
        eyes_repo = os.environ.get("AUTM_EYES_MODEL")
        self.seer = LocalEyes(QwenModel(self.worker, eyes_repo) if eyes_repo else self.qwen)
        self.apps: AppIndex | None = None
        self.decisions = DecisionLog(enabled=settings.load_prefs().get("decision_log", True))
        self.conversation = Conversation()          # follow-ups ("bit more", "play it") across tasks
        self.answerer = Answerer()                  # spoken questions and their follow-ups ("and in euros?")
        self.memory = Memory() if settings.load_prefs().get("memory", True) else None
        self.session: Session | None = None
        self._heard_with: tuple[str, str | None] | None = None    # the last local engine and language used
        self._voice: str | None = None
        self.tasks = TaskQueue(self._run_task, self._notify_queued)   # one at a time, the rest wait

    @property
    def decider(self):
        return self.kev

    async def start_models(self) -> None:
        """Index the installed apps, load Kev (it stays in memory: every decision asks it), then the writer."""
        self.apps = await asyncio.to_thread(AppIndex)
        log.info("indexed %d apps", len(self.apps.apps))
        try:
            await self.kev.load()
        except Exception:
            log.exception("kev failed to load; only the exact rules run")
        try:
            await self.writer.ensure_loaded()
        except Exception:
            log.exception("the writer failed to load; it's tried again on the first request that needs it")

    def process_request(self, connection: ServerConnection, request: Any) -> Any:
        """Only `/ws?token=<token>` may upgrade; everything else gets 403."""
        url = urlparse(request.path)
        given = parse_qs(url.query).get("token", [""])[0]
        if url.path != "/ws" or not hmac.compare_digest(given, self.token):
            log.warning("rejected connection to %s", url.path)
            return connection.respond(HTTPStatus.FORBIDDEN, "forbidden\n")
        return None

    async def handler(self, ws: ServerConnection) -> None:
        session = Session(ws)
        self.session = session
        log.info("app connected")
        try:
            async for raw in ws:
                await self.dispatch(session, raw)
        except ConnectionClosed:
            pass
        finally:
            log.info("app disconnected")

    async def dispatch(self, session: Session, raw: str | bytes) -> None:
        try:
            env, payload = parse(raw)
        except ValidationError as e:
            log.warning("bad frame: %s", e.errors()[0].get("msg", e))
            await session.send("error", ErrorPayload(code=ErrorCode.INVALID_ARGS, message=str(e)[:300]))
            return

        if env.reply_to and session.resolve(env, payload):
            return

        match env.type:
            case "hello":
                log.info("hello from app: %s", payload)
                await session.send("hello_ack", HelloAck(backend_version=__version__), reply_to=env.id)
                if self.demo:
                    from . import dev
                    if self.demo.startswith("inspect:"):
                        asyncio.create_task(dev.run_inspect(session, self.demo.removeprefix("inspect:")))
                    else:
                        script = dev.run_control if self.demo == "control" else dev.run
                        asyncio.create_task(script(session))
            case "user_task":
                outcome = self.tasks.submit(payload.text, payload.source.value)
                log.info("user_task (%s, %s): %r", payload.source.value, outcome, payload.text)
            case "cancel_task":
                log.info("cancel requested (all=%s)", bool(payload.all))
                self.tasks.cancel(all=bool(payload.all))
            case "settings_action":
                try:
                    message = await settings.apply(self, payload)
                except Exception as e:
                    log.exception("settings action %s failed", payload.action)
                    message = f"That didn't work: {e}"[:120]
                info = await settings.info(self, message)
                log.info("settings %s: %s (models %s)", payload.action.value, message or "ok",
                         {m.name: m.size_bytes for m in info.models})
                await session.send("settings_info", info, reply_to=env.id)
            case "chat":
                asyncio.create_task(self._chat(session, env.id, payload))
            case "provider_config":
                self._configure(payload)
            case "test_provider":
                asyncio.create_task(self._test_provider(session, env.id, payload))
            case "transcribe":
                asyncio.create_task(self._transcribe(session, env.id, payload))
            case "synthesize":
                asyncio.create_task(self._synthesize(session, env.id, payload))
            case "polish":
                asyncio.create_task(self._polish(session, env.id, payload))
            case "confirm_result" | "ask_result":
                pass        # answer to a question whose task was already stopped
            case "voice_state":
                log.info("%s: %s", env.type, payload)
                state = payload.state.value if getattr(payload, "state", None) is not None else None
                if state == "listening" and self._voice != "listening" and self._heard_with:
                    from .voice import stt
                    stt.prewarm(*self._heard_with, worker=self.worker)   # loaded by the time you stop talking
                self._voice = state
            case "permission_status":
                log.info("%s: %s", env.type, payload)
            case "error":
                log.warning("app reported error: %s", payload)
            case _ if payload is None:
                log.info("ignoring unknown type %r", env.type)
            case _:
                log.info("unhandled %s", env.type)

    async def _run_task(self, text: str, source: str) -> None:
        if self.session is None:
            return
        await AgentLoop(self.session, self.decider, self.writer, self.apps or AppIndex(), decisions=self.decisions,
                        conversation=self.conversation, eyes=self.seer, memory=self.memory,
                        answerer=self.answerer).run(text, source=source)

    async def _chat(self, session: Session, reply_to: str, payload) -> None:
        from .agent import chat
        from .protocol import ChatReply
        try:
            r = await chat.reply(payload.text, payload.history, self.writer, self.apps,
                                 lambda text, source: self.tasks.submit(text, source),
                                 look=lambda q: self._look(session, q))
        except Exception:
            log.exception("chat failed")
            r = ChatReply(text="Something went wrong answering that", task=False)
        await session.send("chat_reply", r, reply_to=reply_to)

    # MARK: your dictionary, connectors and voices

    def _configure(self, payload) -> None:
        self.writer.terms = list(payload.terms or [])
        from .connectors.composio import CLIENT
        key = getattr(payload, "composio_key", None)
        CLIENT.configure(key)
        guard.register_secret(key)
        log.info("configured: %d dictionary terms, connectors %s", len(self.writer.terms), "on" if key else "off")

    async def _test_provider(self, session: Session, reply_to: str, payload) -> None:
        from .models.providers import Provider
        from .protocol import ProviderResult
        from .voice import stt, tts
        p = Provider.of(payload.provider)
        try:
            if payload.area == "voice":
                ok, msg, models, ms = await tts.test(p)
            else:
                ok, msg, models, ms = await stt.test(p)
        except Exception as e:
            ok, msg, models, ms = False, f"That didn't work: {type(e).__name__}", [], 0.0
        await session.send("provider_result", ProviderResult(ok=ok, message=msg, models=models[:200], ms=round(ms)),
                           reply_to=reply_to)

    async def _transcribe(self, session: Session, reply_to: str, payload) -> None:
        from .models.providers import Provider
        from .protocol import Transcript
        from .voice import stt
        t = time.perf_counter()
        try:
            prov = Provider.of(payload.provider)
            self._heard_with = (prov.kind, payload.language)
            heard = await stt.transcribe(payload.path, prov, list(payload.terms or []), payload.language,
                                         worker=self.worker)
            r = Transcript(text=heard.text, ms=round((time.perf_counter() - t) * 1000), confidence=heard.confidence,
                           engine=prov.kind, quality=heard.quality,
                           note="Didn't catch that" if heard.quality == "no_speech" else None)
        except Exception as e:
            log.warning("transcribe failed: %s", e)
            r = Transcript(text="", error=str(e)[:160])
        await session.send("transcript", r, reply_to=reply_to)

    async def _polish(self, session: Session, reply_to: str, payload) -> None:
        """Dictation, layers 3, 4, 6 and 8 (voice/pipeline.py): the words stay yours (checked), or the plain pass.
        With the screen: a spoken reply request is drafted from the visible thread by the writer, and
        otherwise names on screen fix the spelling. With a selection: an instruction rewrites it."""
        from .protocol import Transcript
        from .voice import pipeline, screen
        t = time.perf_counter()
        terms = list(payload.terms or [])
        cleanup = payload.cleanup or "smart"
        ms = lambda: round((time.perf_counter() - t) * 1000)       # noqa: E731
        try:
            on_screen = (payload.screen or "").strip()
            gist = screen.reply_request(payload.text) if (on_screen or payload.look) else None
            if pipeline.is_command(payload.text, payload.selection):
                text = await pipeline.command(self.writer, payload.text, payload.selection or "")
                r = Transcript(text=text, rewrite=True, ms=ms(), error=None if text else "the rewrite came back empty")
            elif gist is not None:
                if len(on_screen) < screen.MIN_SCREEN_CHARS and payload.look:
                    on_screen = (on_screen + "\n" + await self._read_screen(session)).strip()
                if len(on_screen) < 20:
                    r = Transcript(text="", error="I couldn't read anything on screen to reply to", ms=ms())
                else:
                    text = await screen.draft(self.writer, payload.text, gist, on_screen, payload.field,
                                              payload.app, payload.name)
                    r = Transcript(text=text, draft=True, ms=ms(), error=None if text else "the draft came back empty")
            else:
                text = payload.text
                if on_screen:
                    text = screen.fix_spelling(text, screen.screen_terms(on_screen) + terms)
                if payload.spell_only:
                    cleanup = "plain" if cleanup == "smart" else cleanup
                text = await pipeline.run(text, payload.app, terms + screen.screen_terms(on_screen)[:30], self.writer,
                                          cleanup)
                r = Transcript(text=text, ms=ms())
        except Exception as e:
            log.warning("polish failed: %s", type(e).__name__)
            r = Transcript(text=pipeline.tidy(payload.text, pipeline.style_for(payload.app)), error=str(e)[:160])
        await session.send("polished", r, reply_to=reply_to)

    async def _read_screen(self, session: Session) -> str:
        """The tree had too little text: OCR the front window and let the eyes describe the thread."""
        from .control import Control
        from .perception import eyes
        st = await Control(session).screen_text("window", keep_image=True)
        if not st.path:
            return ""
        seen = eyes.as_text(st)
        described = await self.seer.look(st.path, "Quote the visible message or email thread: who wrote what, in order.", seen)
        return described or seen

    async def _synthesize(self, session: Session, reply_to: str, payload) -> None:
        from .models.providers import Provider
        from .protocol import AudioClip
        from .voice import tts
        t = time.perf_counter()
        try:
            path = await tts.synthesize(payload.text, Provider.of(payload.provider), payload.speed or 1.0, worker=self.worker)
            r = AudioClip(path=path, ms=round((time.perf_counter() - t) * 1000))
        except Exception as e:
            log.warning("synthesize failed: %s", e)
            r = AudioClip(path="", error=str(e)[:160])
        await session.send("audio_clip", r, reply_to=reply_to)

    async def _look(self, session: Session, question: str) -> str:
        """Ask Autm, about the screen: OCR + the eyes' vision on the front window."""
        from .control import Control
        from .perception import eyes
        st = await Control(session).screen_text("window", keep_image=True)
        if not st.path:
            return "I couldn't see the screen. Allow Screen Recording for Autm in Privacy & Security"
        return await self.seer.look(st.path, question, eyes.as_text(st)) or "I looked, but couldn't make sense of it"

    async def _notify_queued(self, label: str, position: int) -> None:
        if self.session is not None:
            await self.session.send("task_queued", TaskQueued(label=label, position=position))

    async def run(self, port: int, parent_pid: int | None = None) -> None:
        # a screen's tree can be large: well over the 1 MB default
        async with serve(self.handler, "127.0.0.1", port, process_request=self.process_request,
                         max_size=64 * 1024 * 1024) as server:
            log.info("listening on 127.0.0.1:%d", port)
            if self.load_models:
                asyncio.create_task(self.start_models())
            if parent_pid:
                await watch_parent(parent_pid)   # exit when the app goes away
                server.close()
            else:
                await server.serve_forever()


async def watch_parent(pid: int, interval: float = 1.0) -> None:
    """Return once `pid` no longer exists (the app quit or crashed)."""
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            log.info("app (pid %d) is gone; shutting down", pid)
            return
        except PermissionError:
            pass
        await asyncio.sleep(interval)
