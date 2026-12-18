"""The iPixel link stops overlapping frames for a panel that cannot take it.

Runs without Home Assistant or Bluetooth: a fake client records the writes.
Run with: python -m pytest tests
"""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "pixel_studio"


class FakeClient:
    is_connected = True

    def __init__(self) -> None:
        self.writes: list[bytes] = []

    async def write_gatt_char(self, _uuid, data, response=False) -> None:
        self.writes.append(bytes(data))


@pytest.fixture
def link(monkeypatch):
    def stub(name: str, **attrs) -> types.ModuleType:
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
        return module

    bluetooth = types.SimpleNamespace(async_ble_device_from_address=lambda *a, **k: None, BluetoothServiceInfoBleak=object)
    dt = types.SimpleNamespace(now=lambda: None, utcnow=lambda: None)
    stub("homeassistant", __path__=[])
    stub("homeassistant.core", HomeAssistant=object, CALLBACK_TYPE=object, callback=lambda f: f)
    stub("homeassistant.components", __path__=[], bluetooth=bluetooth)
    stub("homeassistant.util", __path__=[], dt=dt)
    stub("bleak", __path__=[])
    stub("bleak.backends", __path__=[])
    stub("bleak.backends.device", BLEDevice=object)
    stub("bleak.exc", BleakError=type("BleakError", (Exception,), {}))
    stub("bleak_retry_connector", BleakClientWithServiceCache=object, establish_connection=None)
    # Own package name: the other tests load the real one with their own stubs.
    stub("ps_link", __path__=[str(ROOT)])
    stub("ps_link.drivers", __path__=[str(ROOT / "drivers")])
    module = importlib.import_module("ps_link.drivers.ipixel_link")
    out = module.PanelLink(object(), "E0:4E:5A:2B:63:AD", "test")
    out._client = FakeClient()
    out.mtu = 517
    yield out
    for name in [n for n in sys.modules if n.startswith("ps_link")]:
        del sys.modules[name]


def ack(link, status: int) -> None:
    link._received(None, bytearray([5, 0, 2, 0, status]))


def test_frames_overlap_while_the_panel_confirms_them(link) -> None:
    async def run() -> None:
        await link.send_picture(b"one", pipelined=True)
        await asyncio.wait_for(link.send_picture(b"two", pipelined=True), 1)  # does not wait for "one"
        assert len(link._client.writes) == 2
        ack(link, 3)
        ack(link, 3)
        assert link.pipeline == 2

    asyncio.run(run())


def test_a_dropped_frame_turns_overlapping_off(link) -> None:
    async def run() -> None:
        await link.send_picture(b"one", pipelined=True)
        await link.send_picture(b"two", pipelined=True)
        ack(link, 3)
        ack(link, 0)  # "two" arrived while the panel was busy
        assert link.pipeline == 1
        await link.send_picture(b"three", pipelined=True)
        waiting = asyncio.ensure_future(link.send_picture(b"four", pipelined=True))
        await asyncio.sleep(0.02)
        assert len(link._client.writes) == 3  # "four" waits for the answer to "three"
        ack(link, 3)
        await asyncio.wait_for(waiting, 1)
        assert len(link._client.writes) == 4
        assert link.diagnostics()["answers"] == {"05000200:3": 2, "05000200:0": 1}

    asyncio.run(run())


def test_a_window_of_a_long_upload_may_answer_not_complete(link) -> None:
    async def run() -> None:
        size = 13 * 1024  # two windows
        sending = asyncio.ensure_future(link.send_picture(bytes(size)))
        for status in (0, 3):
            await asyncio.sleep(0.02)
            ack(link, status)
        await asyncio.wait_for(sending, 1)
        assert link.pipeline == 2

    asyncio.run(run())
