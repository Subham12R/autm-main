"""Loopback WebSocket server the Swift app connects to (spec section 9)."""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
from http import HTTPStatus
from typing import Any
from urllib.parse import parse_qs, urlparse

from pydantic import ValidationError
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from . import __version__
from .protocol import (
    Envelope,
    ErrorCode,
    ErrorPayload,
    HelloAck,
    Model,
    TaskFinished,
    TaskStarted,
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
    def __init__(self, token: str, demo: bool = False):
        self.token = token
        self.demo = demo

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
                    asyncio.create_task(dev.run(session))
            case "user_task":
                asyncio.create_task(self.user_task(session, payload))
            case "voice_state" | "permission_status":
                log.info("%s: %s", env.type, payload)
            case "error":
                log.warning("app reported error: %s", payload)
            case _ if payload is None:
                log.info("ignoring unknown type %r", env.type)
            case _:
                log.info("unhandled %s", env.type)

    async def user_task(self, session: Session, task: Any) -> None:
        # Placeholder until the agent loop lands (M7).
        log.info("user_task: %s", task)
        await session.send("task_started", TaskStarted(label=task.text[:60], activity="Planning"))
        await asyncio.sleep(1.0)
        await session.send("task_finished", TaskFinished(ok=False, summary="Agent not wired up yet"))

    async def run(self, port: int, parent_pid: int | None = None) -> None:
        async with serve(self.handler, "127.0.0.1", port, process_request=self.process_request) as server:
            log.info("listening on 127.0.0.1:%d", port)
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
