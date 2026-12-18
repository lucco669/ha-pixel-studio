"""Joined screens: one canvas cut into one piece per screen.

Runs without Home Assistant: fake member drivers record what they were sent.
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


def _stub(name: str, **attrs) -> types.ModuleType:
    module = sys.modules.get(name) or types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


_stub("homeassistant")
_stub("homeassistant.core", HomeAssistant=object, callback=lambda f: f)
_stub("pixel_studio", __path__=[str(ROOT)])
drivers = _stub("pixel_studio.drivers", __path__=[str(ROOT / "drivers")])
base = importlib.import_module("pixel_studio.drivers.base")
joined = importlib.import_module("pixel_studio.drivers.joined")

CREATED: list["FakeScreen"] = []


class FakeScreen(base.Driver):
    FAMILY = base.Family(id="ipixel", name="Fake", manufacturer="-", kind="matrix", app="-", default_size=(32, 32))

    def __init__(self, hass, address, name, options=None) -> None:
        super().__init__(hass, address, name, options)
        if self.options.get("width"):
            self.width, self.height = self.options["width"], self.options["height"]
        self.shown: list[bytes] = []
        self.fail = False
        self.level: int | None = None
        self._power: bool | None = None
        CREATED.append(self)

    @property
    def available(self) -> bool:
        return True

    @property
    def connected(self) -> bool:
        return True

    @property
    def power(self) -> bool | None:
        return self._power

    def facts(self) -> dict:
        return {"connected": True, "source": f"proxy-{self.address[-2:]}", "rssi": -60}

    async def show(self, frame: bytes, *, live: bool = False) -> None:
        if self.fail:
            raise base.DriverError("gone")
        assert len(frame) == self.width * self.height * 3
        self.shown.append(frame)

    async def set_brightness(self, level: int) -> None:
        self.level = level

    async def set_power(self, on: bool) -> None:
        self._power = on


drivers.create = lambda hass, family, address, name, options=None: FakeScreen(hass, address, name, options)

A, B = "E0:4E:5A:2B:63:AD", "A7:F6:8F:D5:D3:AB"


class FakeHass:
    @staticmethod
    def async_create_background_task(coro, name=None):
        return asyncio.get_running_loop().create_task(coro, name=name)


def make(arrangement: str, sizes=((64, 16), (64, 16))) -> joined.JoinedDriver:
    CREATED.clear()
    members = [{"address": a, "driver": "ipixel", "width": w, "height": h} for a, (w, h) in zip((A, B), sizes)]
    return joined.JoinedDriver(FakeHass(), joined.joined_address([A, B]), "Joined", {"members": members, "arrangement": arrangement})


def numbered(w: int, h: int) -> bytes:
    """Every pixel different: (x, y, 0)."""
    return b"".join(bytes((x, y, 0)) for y in range(h) for x in range(w))


def test_row_is_side_by_side() -> None:
    d = make(joined.ROW)
    assert (d.width, d.height) == (128, 16)
    asyncio.run(d.show(numbered(128, 16)))
    left, right = CREATED[0].shown[0], CREATED[1].shown[0]
    assert left[:3] == bytes((0, 0, 0)) and right[:3] == bytes((64, 0, 0))
    assert left[-3:] == bytes((63, 15, 0)) and right[-3:] == bytes((127, 15, 0))


def test_column_is_stacked_in_order() -> None:
    d = make(joined.COLUMN)
    assert (d.width, d.height) == (64, 32)
    asyncio.run(d.show(numbered(64, 32)))
    top, bottom = CREATED[0].shown[0], CREATED[1].shown[0]
    assert top[:3] == bytes((0, 0, 0)) and bottom[:3] == bytes((0, 16, 0))


def test_order_is_kept_and_address_is_not() -> None:
    assert joined.joined_address([A, B]) == joined.joined_address([B, A])
    assert joined.member_addresses(joined.joined_address([A, B])) == sorted([A, B])


def test_member_size_learned_resizes_the_canvas() -> None:
    d = make(joined.ROW, sizes=((32, 32), (32, 32)))
    seen: list[tuple[int, int]] = []
    d.on_size = lambda w, h: seen.append((w, h))
    for m in CREATED:
        m.width, m.height = 64, 16
        m.notify()
    assert seen[-1] == (128, 16) and (d.width, d.height) == (128, 16)


def test_mixed_heights_pad_with_black() -> None:
    d = make(joined.ROW, sizes=((32, 32), (64, 16)))
    assert (d.width, d.height) == (96, 32)
    asyncio.run(d.show(bytes([200]) * (96 * 32 * 3)))
    assert CREATED[1].shown[0] == bytes([200]) * (64 * 16 * 3)


def test_one_screen_failing_still_feeds_the_other() -> None:
    d = make(joined.ROW)
    CREATED[0].fail = True
    asyncio.run(d.show(bytes(128 * 16 * 3)))
    assert len(CREATED[1].shown) == 1 and not d.feeds[0].healthy
    assert d.facts()["members"][0]["catching_up"]


def test_a_screen_that_is_down_never_slows_the_stream(monkeypatch) -> None:
    monkeypatch.setattr(joined, "RETRY_MAX_S", 0.05)

    async def run() -> None:
        d = make(joined.ROW)
        await d.set_brightness(40)
        CREATED[0].fail = True
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        for i in range(20):
            await d.show(bytes([i]) * (128 * 16 * 3), live=True)
        assert loop.time() - t0 < 0.5
        assert len(CREATED[1].shown) == 20 and CREATED[0].shown == []
        # Back: it gets the newest picture and the pair's brightness again.
        CREATED[0].level = None
        CREATED[0].fail = False
        await asyncio.sleep(0.2)
        assert CREATED[0].shown[-1] == bytes([19]) * (64 * 16 * 3)
        assert CREATED[0].level == 40 and d.feeds[0].healthy
        await d.stop()

    asyncio.run(run())


def test_fails_only_when_no_screen_takes_it() -> None:
    d = make(joined.ROW)
    for m in CREATED:
        m.fail = True

    async def run() -> None:
        with pytest.raises(base.DriverError):
            await d.show(bytes(128 * 16 * 3))
        await d.stop()

    asyncio.run(run())


def test_a_slow_screen_holds_the_stream_only_briefly(monkeypatch) -> None:
    monkeypatch.setattr(joined, "LIVE_GRACE_S", 0.05)

    async def run() -> None:
        d = make(joined.ROW)
        gate = asyncio.Event()
        slow = CREATED[0]
        real = slow.show

        async def stuck(frame, *, live=False):
            await gate.wait()
            await real(frame, live=live)

        slow.show = stuck
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        for i in range(1, 11):
            await d.show(bytes([i]) * (128 * 16 * 3), live=True)
        assert loop.time() - t0 < 10 * 0.05 + 0.3
        assert len(CREATED[1].shown) == 10
        gate.set()
        await asyncio.sleep(0.05)
        # It took the first frame, then jumped straight to the newest one.
        assert [f[0] for f in slow.shown] == [1, 10]
        await d.stop()

    asyncio.run(run())


def test_a_screen_that_cannot_connect_makes_the_others_reconnect(monkeypatch) -> None:
    monkeypatch.setattr(joined, "RETRY_MAX_S", 0.01)

    async def run() -> None:
        d = make(joined.ROW)
        dropped: list[str] = []
        CREATED[1].reconnect = lambda: dropped.append("B") or asyncio.sleep(0)
        type(CREATED[0]).connected = property(lambda self: not self.fail)
        CREATED[0].fail = True
        monkeypatch.setattr(joined.asyncio, "sleep", _fast_sleep)
        await d.show(bytes(128 * 16 * 3))
        for _ in range(50):
            await _real_sleep(0)
        assert dropped == ["B"]  # once: REGROUP_S keeps it from happening again soon
        await d.stop()

    try:
        asyncio.run(run())
    finally:
        type(CREATED[0]).connected = property(lambda self: True)


def test_brightness_power_and_facts_go_to_every_screen() -> None:
    d = make(joined.ROW)
    asyncio.run(d.set_brightness(30))
    assert [m.level for m in CREATED] == [30, 30]
    assert d.power is None
    asyncio.run(d.set_power(True))
    assert d.power is True
    facts = d.facts()
    assert facts["connected"] and len(facts["members"]) == 2 and "proxy-AD" in facts["source"]


def test_needs_two_to_four_screens() -> None:
    with pytest.raises(base.DriverError):
        joined.JoinedDriver(object(), A, "x", {"members": [{"address": A}]})


_real_sleep = asyncio.sleep


async def _fast_sleep(_seconds, result=None):
    await _real_sleep(0)
    return result
