"""Demo script (AUTM_DEMO=1): drives the notch over the real protocol.

Covers the M3 acceptance checks: a wink, the full task timeline, and one malformed
and one unknown-type frame that the app must survive.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

from .protocol import AppRef, BlobState, TaskFinished, TaskProgress, TaskStarted, UiState

log = logging.getLogger("autm.dev")


async def run(s) -> None:
    async def wait(seconds: float) -> None:
        await asyncio.sleep(seconds)

    await wait(1.0)
    log.info("demo: wink")
    await s.send("ui_state", UiState(agent_id="main", state=BlobState.WINK))
    await wait(2.0)

    log.info("demo: malformed + unknown frames")
    await s.ws.send("{this is not json")
    await s.ws.send(json.dumps({"v": 1, "id": "demo-unknown", "type": "mystery", "ts": time.time(), "payload": {}}))
    await wait(1.0)

    log.info("demo: task timeline")
    await s.send("task_started", TaskStarted(label="Open Safari", app=AppRef(bundle_id="com.apple.Safari"),
                                             activity="Launching Safari"))
    await wait(3.0)
    await s.send("task_progress", TaskProgress(activity="Reading the page"))
    await wait(3.0)
    await s.send("task_progress", TaskProgress(activity="Typing notes", app=AppRef(bundle_id="com.apple.TextEdit")))
    await wait(3.0)
    await s.send("task_finished", TaskFinished(ok=True, summary="Saved notes.txt"))
    await wait(5.0)

    await s.send("task_started", TaskStarted(label="Send report", app=AppRef(bundle_id="com.apple.mail"),
                                             activity="Opening a new message"))
    await wait(3.0)
    await s.send("task_finished", TaskFinished(ok=False, summary="No account is set up in Mail"))
    log.info("demo: done")
