"""Demo scripts that drive the app over the real protocol.

AUTM_DEMO=1        M3 checks: a wink, the task timeline, one malformed and one unknown frame.
AUTM_DEMO=control  M6 checks: launch TextEdit, new document, type, read the tree back, click by node.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

from .control import Control, ControlError
from .perception.tree_prune import find, prune, render
from .protocol import AppRef, BlobState, TaskFinished, TaskProgress, TaskStarted, UiState

log = logging.getLogger("autm.dev")

TEXTEDIT = "com.apple.TextEdit"
MESSAGE = "Hello from Autm"


async def run_control(s) -> None:
    """Hardcoded desktop-control script; narrated in the notch, PASS/FAIL in the log."""
    c = Control(s)

    async def step(activity: str) -> None:
        await s.send("task_progress", TaskProgress(activity=activity))

    await asyncio.sleep(1.0)
    await s.send("task_started", TaskStarted(label="Write in TextEdit", app=AppRef(bundle_id=TEXTEDIT),
                                             activity="Opening TextEdit"))
    try:
        await c.launch(TEXTEDIT)
        await asyncio.sleep(1.5)
        await step("Making a new document")
        await c.key("cmd+n")
        await asyncio.sleep(1.0)

        await step(f"Typing “{MESSAGE}”")
        await c.type_text(MESSAGE)
        await asyncio.sleep(0.5)

        await step("Reading the window")
        tree = await c.get_tree(TEXTEDIT)
        items = prune(tree.nodes, max_nodes=60)
        log.info("pruned tree, %d nodes:\n%s", len(items), render(items))
        area = find(items, role="AXTextArea")
        typed = area is not None and MESSAGE in (area.node.value or "")
        log.info("type check: %s", "PASS" if typed else f"FAIL (text area = {area.node.value if area else None!r})")

        # click by node id (falls back to a real mouse click at its center), then type again
        if area is not None:
            await step("Clicking into the text")
            await c.click(area.node.id)
            await c.key("cmd+down")                       # caret to the end, wherever the click landed
            await c.type_text(" (clicked)")
            await asyncio.sleep(0.4)
            again = find(prune((await c.get_tree(TEXTEDIT)).nodes, 60), role="AXTextArea")
            clicked = again is not None and (again.node.value or "").endswith("(clicked)")
            log.info("click check: %s", "PASS" if clicked else f"FAIL (text area = {again.node.value if again else None!r})")
        else:
            clicked = False

        ok = typed and clicked
        await s.send("task_finished", TaskFinished(ok=ok, summary="Typed and checked in TextEdit" if ok
                                                   else "Something didn't land, see the log"))
    except ControlError as e:
        log.warning("control demo stopped: %s", e)
        await s.send("task_finished", TaskFinished(ok=False, summary=e.message))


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
