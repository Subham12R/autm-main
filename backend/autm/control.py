"""Desktop control over the protocol: Swift does the clicking, Python decides what to click."""

from __future__ import annotations

from typing import Any

from .protocol import (Act, ActionKind, ActResult, ErrorPayload, GetScreenshot, GetTree, ScreenshotTarget, Tree, Widget,
                       WidgetActionKind, WidgetKind, WidgetResult, GetScreenText, ScreenText)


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

    async def screen_text(self, target: str = "window", keep_image: bool = False) -> ScreenText:
        """Eyes: OCR of the front window (or screen), placed in screen points; optionally the PNG too."""
        req = GetScreenText(target=ScreenshotTarget(target), keep_image=keep_image or None)
        reply = await self._request("get_screen_text", req, 42)     # the first read can load the recognizer
        assert isinstance(reply, ScreenText)
        return reply

    async def screenshot(self, target: str = "window", scale: float = 1.0) -> str:
        return (await self.screenshot_info(target, scale))[0]

    async def screenshot_info(self, target: str = "window", scale: float = 1.0) -> tuple[str, list[float] | None]:
        """The PNG's path and what it shows in global screen points (x, y, w, h), to map pixels back."""
        reply = await self._request("get_screenshot", GetScreenshot(target=ScreenshotTarget(target), scale=scale), 11)
        return reply.path, list(reply.frame) if reply.frame else None

    async def act(self, action: ActionKind, requires_confirm: bool = False, **args: Any) -> None:
        """One action. `requires_confirm` shows Approve/Deny in the notch first (Swift does the asking).
        If Swift's own guardrail says a step needs your OK and we didn't ask, ask now instead of failing."""
        args = {k: v for k, v in args.items() if v is not None and k != "confirmed"}   # only Swift may confirm
        # an approval can wait for you (voice or click) for up to 2 minutes
        timeout = 125 if requires_confirm else 6
        reply = await self._request("act", Act(action=action, args=args, requires_confirm=requires_confirm or None), timeout)
        if isinstance(reply, ActResult) and not reply.ok:
            code, _, message = (reply.error or "failed").partition(": ")
            code, message = (code, message) if message else ("failed", code)
            if code == "needs_confirmation" and not requires_confirm:
                return await self.act(action, requires_confirm=True, **args)
            raise ControlError(code, message)

    async def click(self, node_id: str | None = None, *, x: float | None = None, y: float | None = None,
                    button: str = "left", count: int = 1, confirm: bool = False, anchor: str | None = None) -> None:
        """`anchor="leading"`: a real click near the left edge instead of an AX press at the center."""
        if node_id:
            await self.act(ActionKind.CLICK, confirm, node_id=node_id, button=button, count=count, anchor=anchor)
        else:
            await self.act(ActionKind.CLICK, confirm, x=x, y=y, button=button, count=count)

    async def type_text(self, text: str, app: str | None = None, confirm: bool = False) -> None:
        """`app`: the bundle id the task is working in; Swift refuses to type if another app is in front."""
        await self.act(ActionKind.TYPE, confirm, text=text, app=app)

    async def key(self, combo: str, app: str | None = None, confirm: bool = False) -> None:
        await self.act(ActionKind.KEY, confirm, combo=combo, app=app)

    async def scroll(self, dy: float = 0, dx: float = 0, node_id: str | None = None,
                     x: float | None = None, y: float | None = None) -> None:
        """Over `node_id`, or the point x, y (global screen points), else wherever the pointer is."""
        args = {"dx": dx, "dy": dy} | ({"node_id": node_id} if node_id else {"x": x, "y": y} if x is not None else {})
        await self.act(ActionKind.SCROLL, **args)

    async def drag(self, node_id: str | None = None, *, x: float | None = None, y: float | None = None,
                   to_node_id: str | None = None, to_x: float | None = None, to_y: float | None = None,
                   confirm: bool = False) -> None:
        """Press on `node_id` (or x, y), move, release on `to_node_id` (or to_x, to_y): a file onto a folder,
        a slider's thumb, a window's edge. Dropping onto something risky (the Trash) asks first in Swift."""
        start = {"node_id": node_id} if node_id else {"x": x, "y": y}
        end = {"to_node_id": to_node_id} if to_node_id else {"to_x": to_x, "to_y": to_y}
        await self.act(ActionKind.DRAG, confirm, **start, **end)

    async def hover(self, node_id: str | None = None, *, x: float | None = None, y: float | None = None) -> None:
        """Move the pointer over `node_id` (or x, y) and leave it there: a hover menu, a tooltip."""
        await self.act(ActionKind.HOVER, **({"node_id": node_id} if node_id else {"x": x, "y": y}))

    async def menu(self, path: str | list[str], bundle_id: str | None = None, confirm: bool = False) -> None:
        await self.act(ActionKind.MENU, confirm, path=path, bundle_id=bundle_id)

    async def ax_action(self, node_id: str, name: str) -> None:
        await self.act(ActionKind.AX_ACTION, node_id=node_id, name=name)

    async def launch(self, bundle_id: str) -> None:
        await self.act(ActionKind.LAUNCH_APP, bundle_id=bundle_id)

    async def widget(self, widget: str, action: str = "show", text: str | None = None,
                     seconds: float | None = None, at: float | None = None, minutes: float | None = None,
                     all_day: bool | None = None, value: str | None = None) -> WidgetResult:
        """Open a notch widget (and change it); Swift answers in one line. Long timeout: the first
        calendar or reminders request waits for you to allow access."""
        req = Widget(widget=WidgetKind(widget), action=WidgetActionKind(action), text=text, seconds=seconds,
                     at=at, minutes=minutes, all_day=all_day, value=value)
        reply = await self._request("widget", req, 60)
        assert isinstance(reply, WidgetResult)
        return reply
