"""Volume / brightness: Autm's own control and notch bar first, the macOS way only as a fallback."""

from types import SimpleNamespace as NS

from autm.agent import osa
from autm.agent.apps import system
from autm.protocol import WidgetResult
from autm.tools.domains import mac


class Control:
    def __init__(self, ok):
        self.ok, self.calls = ok, []

    async def widget(self, widget, action="show", text=None, seconds=None, **kw):
        self.calls.append((widget, action, kw.get("value")))
        return WidgetResult(ok=self.ok, summary=f"{widget} done" if self.ok else "macOS controls this one")


def ctx(task, control, args=None):
    return NS(task=task, control=control, args=args or {}, group=lambda name: None)


async def test_brightness_uses_autms_own_control(monkeypatch):
    ran = []
    monkeypatch.setattr(osa, "run", lambda *a, **k: ran.append(a))
    c = Control(ok=True)
    assert await mac.brightness(ctx("dim the screen", c)) == "brightness done"
    assert c.calls == [("brightness", "set", "-19")] and ran == []
    c.calls.clear()
    await mac.brightness(ctx("set brightness to 40 percent", c, {"level": 40}))
    assert c.calls == [("brightness", "set", "40")]


async def test_brightness_falls_back_to_the_keys(monkeypatch):
    ran = []

    async def fake_run(script, *a, **k):
        ran.append(script)
        return ""
    monkeypatch.setattr(osa, "run", fake_run)
    assert await mac.brightness(ctx("make the screen brighter", Control(ok=False))) == "Brighter"
    assert ran and all("key code 144" in s for s in ran)


async def test_volume_own_control_then_fallback(monkeypatch):
    ran = []

    async def fake_run(script, *a, **k):
        ran.append(script)
        return "50"
    monkeypatch.setattr(osa, "run", fake_run)

    async def change(_ctx):
        return NS(level=30, direction=0, step=None)
    monkeypatch.setattr(system, "volume_change", change)
    c = Control(ok=True)
    assert await system.volume(ctx("volume 30", c)) == "volume done" and ran == []
    assert c.calls == [("volume", "set", "30")]
    assert await system.volume(ctx("volume 30", Control(ok=False))) == "Volume 30%"
    assert any("set volume output volume 30" in s for s in ran)
