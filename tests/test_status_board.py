"""Status board: when it paints the device again.

Runs without Home Assistant: a fake engine counts the pictures it was sent.
Run with: python -m pytest tests
"""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from pathlib import Path

import pytest

pytest.importorskip("voluptuous")
ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "pixel_studio"


def _stub(name: str, **attrs) -> types.ModuleType:
    module = sys.modules.get(name) or types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


cv = types.SimpleNamespace(string=str, boolean=bool)
_stub("homeassistant")
_stub("homeassistant.core", HomeAssistant=object, Event=object, callback=lambda f: f)
_stub("homeassistant.exceptions", TemplateError=Exception)
_stub("homeassistant.helpers", config_validation=cv)
_stub("homeassistant.helpers.event", async_track_state_change_event=lambda *a: lambda: None,
      async_track_time_interval=lambda *a: lambda: None)
_stub("homeassistant.helpers.template", Template=object)
_stub("homeassistant.util", dt=types.SimpleNamespace())
_stub("homeassistant.util.dt")
_stub("pixel_studio", __path__=[str(ROOT)])
status = importlib.import_module("pixel_studio.status")


class FakeDriver:
    connected = True

    def __init__(self) -> None:
        self.listeners: set = set()

    def add_listener(self, cb):
        self.listeners.add(cb)
        return lambda: self.listeners.discard(cb)

    async def keepalive(self, seconds: int) -> bool:
        return True

    def link(self, up: bool) -> None:
        self.connected = up
        for cb in list(self.listeners):
            cb()


class FakeEngine:
    name, width, height = "Fake", 3, 2

    def __init__(self) -> None:
        self.driver = FakeDriver()
        self.showing = None
        self.job_serial = 0
        self.paints = 0
        self.on_settings = None

    def _push(self, force: bool = False) -> None: ...

    async def show_frames(self, *args, **kwargs) -> int:
        self.paints += 1
        self.job_serial += 1
        return self.job_serial


async def _board():
    hass = types.SimpleNamespace(async_create_task=lambda coro: asyncio.ensure_future(coro))
    engine = FakeEngine()
    board = status.StatusBoard(hass, engine, {"enabled": True})
    board.start()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert engine.paints == 1
    return engine, board


async def _power_cut(engine) -> None:
    engine.driver.link(False)
    engine.driver.link(True)
    for _ in range(3):
        await asyncio.sleep(0)


def test_same_levels_paint_once():
    async def run():
        engine, board = await _board()
        await board.refresh()
        engine.driver.link(True)  # a report on a link that never went down
        await asyncio.sleep(0)
        assert engine.paints == 1

    asyncio.run(run())


def test_paints_again_after_a_power_cut():
    async def run():
        engine, _ = await _board()
        await _power_cut(engine)
        assert engine.paints == 2

    asyncio.run(run())


def test_power_cut_leaves_a_switched_off_device_dark():
    async def run():
        engine, _ = await _board()
        engine.showing = "off"
        await _power_cut(engine)
        assert engine.paints == 1

    asyncio.run(run())


def test_power_cut_does_not_take_the_device_back():
    async def run():
        engine, board = await _board()
        engine.job_serial += 1  # something else plays now
        await _power_cut(engine)
        assert engine.paints == 1 and not board.enabled

    asyncio.run(run())


def test_stopped_board_lets_go_of_the_driver():
    async def run():
        engine, board = await _board()
        board.stop()
        assert not engine.driver.listeners

    asyncio.run(run())
