import asyncio
import json

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import InvalidStatus

from autm.protocol import Hello, Permissions, make
from autm.server import Backend, Session

TOKEN = "test-token"


@pytest.fixture
async def port():
    backend = Backend(token=TOKEN)
    async with serve(backend.handler, "127.0.0.1", 0, process_request=backend.process_request) as server:
        yield server.sockets[0].getsockname()[1]


def hello_frame() -> str:
    perms = Permissions(accessibility=False, screen_recording=False, microphone=False, speech=False)
    return make("hello", Hello(app_version="test", protocol=1, permissions=perms)).model_dump_json()


async def test_hello_gets_ack(port):
    async with connect(f"ws://127.0.0.1:{port}/ws?token={TOKEN}") as ws:
        frame = hello_frame()
        await ws.send(frame)
        reply = json.loads(await asyncio.wait_for(ws.recv(), 2))
        assert reply["type"] == "hello_ack"
        assert reply["reply_to"] == json.loads(frame)["id"]


@pytest.mark.parametrize("path", ["/ws?token=wrong", "/ws", "/other?token=" + TOKEN])
async def test_bad_token_or_path_is_refused(port, path):
    with pytest.raises(InvalidStatus) as err:
        async with connect(f"ws://127.0.0.1:{port}{path}"):
            pass
    assert err.value.response.status_code == 403


async def test_garbage_gets_error_and_connection_survives(port):
    async with connect(f"ws://127.0.0.1:{port}/ws?token={TOKEN}") as ws:
        await ws.send("{definitely not json")
        reply = json.loads(await asyncio.wait_for(ws.recv(), 2))
        assert reply["type"] == "error" and reply["payload"]["code"] == "invalid_args"

        await ws.send(json.dumps({"v": 1, "id": "u", "type": "mystery", "ts": 0, "payload": {}}))
        await ws.send(hello_frame())   # still alive after both
        reply = json.loads(await asyncio.wait_for(ws.recv(), 2))
        assert reply["type"] == "hello_ack"


async def test_request_times_out_and_cleans_up():
    class FakeWS:
        async def send(self, _):
            pass

    s = Session(FakeWS())
    with pytest.raises(TimeoutError):
        await s.request("get_tree", {"app": "frontmost", "max_depth": 3, "max_nodes": 50}, timeout=0.05)
    assert s._pending == {}
