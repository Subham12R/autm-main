"""Desktop control over the protocol: Swift does the clicking, Python decides what to click."""

from __future__ import annotations

from typing import Any

from .protocol import Act, ActionKind, ActResult, ErrorPayload, GetScreenshot, GetTree, ScreenshotTarget, Tree


class ControlError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class Control:
    def __init__(self, session):
        self.s = session

    async def _request(self, type_: str, payload, timeout: float):
        _, reply = await self.s.request(type_, payload, timeout=timeout)
        if isinstance(reply, ErrorPayload):
            raise ControlError(reply.code, reply.message)
        return reply

    async def get_tree(self, app: str = "frontmost", max_depth: int = 25, max_nodes: int = 600,
                       include_menus: bool = False) -> Tree:
        req = GetTree(app=app, max_depth=max_depth, max_nodes=max_nodes, include_menus=include_menus or None)
        reply = await self._request("get_tree", req, 6)
        assert isinstance(reply, Tree)
        return reply

    async def screenshot(self, target: str = "window", scale: float = 1.0) -> str:
        reply = await self._request("get_screenshot", GetScreenshot(target=ScreenshotTarget(target), scale=scale), 11)
        return reply.path

    async def act(self, action: ActionKind, requires_confirm: bool = False, **args: Any) -> None:
        reply = await self._request("act", Act(action=action, args=args, requires_confirm=requires_confirm or None), 6)
        if isinstance(reply, ActResult) and not reply.ok:
            code, _, message = (reply.error or "failed").partition(": ")
            raise ControlError(code if message else "failed", message or code)

    async def click(self, node_id: str | None = None, *, x: float | None = None, y: float | None = None,
                    button: str = "left", count: int = 1) -> None:
        if node_id:
            await self.act(ActionKind.CLICK, node_id=node_id, button=button, count=count)
        else:
            await self.act(ActionKind.CLICK, x=x, y=y, button=button, count=count)

    async def type_text(self, text: str) -> None:
        await self.act(ActionKind.TYPE, text=text)

    async def key(self, combo: str) -> None:
        await self.act(ActionKind.KEY, combo=combo)

    async def scroll(self, dy: float = 0, dx: float = 0, node_id: str | None = None) -> None:
        args = {"dx": dx, "dy": dy} | ({"node_id": node_id} if node_id else {})
        await self.act(ActionKind.SCROLL, **args)

    async def menu(self, path: str | list[str], bundle_id: str | None = None) -> None:
        args = {"path": path} | ({"bundle_id": bundle_id} if bundle_id else {})
        await self.act(ActionKind.MENU, **args)

    async def ax_action(self, node_id: str, name: str) -> None:
        await self.act(ActionKind.AX_ACTION, node_id=node_id, name=name)

    async def launch(self, bundle_id: str) -> None:
        await self.act(ActionKind.LAUNCH_APP, bundle_id=bundle_id)
