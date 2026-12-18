"""Orientation and mirror: frames are turned for how the device hangs, right before they go out.

Runs without Home Assistant: the few HA modules the engine touches are stubbed,
and fake drivers record what they would have shown.
Run with: python -m pytest tests
"""

from __future__ import annotations

import asyncio
import importlib
import sys
import time
import types
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "pixel_studio"


def _stub(name: str, **attrs) -> types.ModuleType:
    module = sys.modules.get(name) or types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


def _load():
    """Import the engine without the package __init__ (which needs Home Assistant)."""
    _stub("homeassistant")
    _stub("homeassistant.core", HomeAssistant=object, callback=lambda f: f)
    _stub("homeassistant.helpers")
    _stub("homeassistant.helpers.dispatcher", async_dispatcher_send=lambda *a, **k: None)
    _stub("homeassistant.util")
    _stub("homeassistant.util.dt", utcnow=lambda: datetime.now(UTC))
    sys.modules["homeassistant.util"].dt = sys.modules["homeassistant.util.dt"]
    _stub("pixel_studio", __path__=[str(ROOT)])
    drivers = _stub("pixel_studio.drivers", __path__=[str(ROOT / "drivers")])
    base = importlib.import_module("pixel_studio.drivers.base")
    drivers.Driver, drivers.DriverError = base.Driver, base.DriverError
    # The real sources pull in templates, the recorder and every renderer.
    _stub(
        "pixel_studio.sources",
        BAKEABLE=set(),
        ENGINE_TYPES=set(),
        action_source=None,
        bake_action=None,
        library=None,
        monotonic=time.monotonic,
        resolve_item=lambda hass, action: action,
    )
    return (
        importlib.import_module("pixel_studio.canvas"),
        base,
        importlib.import_module("pixel_studio.player"),
    )


canvas, base, player = _load()
RED, GREEN, BLUE = b"\xff\x00\x00", b"\x00\xff\x00", b"\x00\x00\xff"
BLACK = b"\x00\x00\x00"


def frame(w: int, h: int, marks: dict[tuple[int, int], bytes]) -> bytes:
    """A black w x h frame with some pixels set."""
    px = [BLACK] * (w * h)
    for (x, y), c in marks.items():
        px[y * w + x] = c
    return b"".join(px)


def pixel(f: bytes, w: int, x: int, y: int) -> bytes:
    i = (y * w + x) * 3
    return f[i : i + 3]


def marker(w: int, h: int) -> bytes:
    """Red top-left corner, green one step right of it: looks different turned every way."""
    return frame(w, h, {(0, 0): RED, (1, 0): GREEN})


class FakeLoop:
    """Throttled page updates are dropped: nothing here reads them."""

    def call_later(self, delay, cb, *args):
        return types.SimpleNamespace(cancel=lambda: None)


class FakeHass:
    loop = FakeLoop()


class FakeDriver(base.Driver):
    FAMILY = base.Family(id="fake", name="Fake", manufacturer="-", kind="matrix", app="-", default_size=(20, 20))
    CAPS = frozenset()

    def __init__(self, w: int = 20, h: int = 20, caps: frozenset[str] = frozenset()) -> None:
        super().__init__(FakeHass(), "AA:BB:CC:DD:EE:FF", "fake")
        self.width, self.height = w, h
        self.CAPS = caps
        self.shown: list[bytes] = []
        self.gifs: list[list[bytes]] = []
        self.turned: list[int] = []

    def facts(self) -> dict:
        return {}

    async def show(self, frame: bytes, *, live: bool = False) -> None:
        self.shown.append(frame)

    async def send_gif(self, frames, durations, slot=0):
        self.gifs.append(list(frames))
        return {"seconds": 0.0, "bytes": 0}

    async def set_orientation(self, value: int) -> None:
        self.turned.append(value)


def make_engine(w: int = 20, h: int = 20, caps: frozenset[str] = frozenset()):
    driver = FakeDriver(w, h, caps)
    engine = player.PanelEngine(FakeHass(), driver, "test")
    stored: dict = {}
    engine.on_settings = lambda **kv: stored.update(kv)
    return engine, driver, stored


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ the transform
@pytest.mark.parametrize(
    ("rotation", "mirror", "red", "green"),
    [
        (0, False, (0, 0), (1, 0)),
        (0, True, (19, 0), (18, 0)),
        (1, False, (19, 0), (19, 1)),  # clockwise: top-left goes to top-right
        (2, False, (19, 19), (18, 19)),
        (3, False, (0, 19), (0, 18)),
        (2, True, (0, 19), (1, 19)),  # mirror + half turn = upside down
        (1, True, (19, 19), (19, 18)),
    ],
)
def test_orient_frame_moves_pixels(rotation, mirror, red, green) -> None:
    out = canvas.orient_frame(marker(20, 20), 20, 20, rotation, mirror)
    assert len(out) == 20 * 20 * 3
    assert pixel(out, 20, *red) == RED
    assert pixel(out, 20, *green) == GREEN
    assert out.count(b"\xff") == 2


def test_four_quarter_turns_are_the_same_picture() -> None:
    f = bytes(i % 251 for i in range(16 * 16 * 3))
    out = f
    for _ in range(4):
        out = canvas.orient_frame(out, 16, 16, 1)
    assert out == f
    assert canvas.orient_frame(canvas.orient_frame(f, 16, 16, 1), 16, 16, 3) == f


def test_mirror_twice_is_the_same_picture() -> None:
    f = bytes(i % 251 for i in range(6 * 3 * 3))
    assert canvas.orient_frame(canvas.orient_frame(f, 6, 3, 0, True), 6, 3, 0, True) == f


def test_non_square_takes_half_turns_only() -> None:
    f = marker(32, 8)
    out = canvas.orient_frame(f, 32, 8, 2)
    assert pixel(out, 32, 31, 7) == RED
    with pytest.raises(ValueError):
        canvas.orient_frame(f, 32, 8, 1)


# ------------------------------------------------------- the engine's send path
def test_software_mirror_on_the_curtain() -> None:
    engine, driver, stored = make_engine()
    run(engine.set_mirror(True))
    assert stored == {"mirror": True}
    run(engine.send(marker(20, 20)))
    assert pixel(driver.shown[-1], 20, 19, 0) == RED
    # The page keeps the room view.
    assert engine.last_frame == marker(20, 20)
    snap = engine.snapshot()
    assert snap["mirror"] is True
    assert snap["orientations"] == [0, 90, 180, 270]


def test_software_rotation_without_device_rotation() -> None:
    engine, driver, stored = make_engine()
    run(engine.set_orientation(2))
    assert stored == {"orientation": 2}
    assert driver.turned == []
    run(engine.send(marker(20, 20)))
    assert pixel(driver.shown[-1], 20, 19, 19) == RED


def test_device_that_rotates_itself_gets_the_command_not_turned_frames() -> None:
    engine, driver, _ = make_engine(32, 32, frozenset({base.CAP_ORIENTATION}))
    run(engine.set_orientation(1))
    assert driver.turned == [1]
    run(engine.send(marker(32, 32)))
    assert driver.shown[-1] == marker(32, 32)
    # ...but the mirror is still done in software.
    run(engine.set_mirror(True))
    assert pixel(driver.shown[-1], 32, 31, 0) == RED


def test_changing_the_setting_repaints_the_picture() -> None:
    engine, driver, _ = make_engine()
    run(engine.send(marker(20, 20)))
    run(engine.set_mirror(True))
    assert len(driver.shown) == 2
    assert pixel(driver.shown[-1], 20, 19, 0) == RED
    run(engine.set_mirror(True))  # no change, no repaint
    assert len(driver.shown) == 2


def test_gifs_are_turned_too() -> None:
    engine, driver, _ = make_engine(16, 16, frozenset({base.CAP_GIF}))
    engine.mirror = True
    frames = [marker(16, 16), frame(16, 16, {(3, 4): BLUE})]
    run(engine.send_gif(frames, [100, 100]))
    sent = driver.gifs[-1]
    assert pixel(sent[0], 16, 15, 0) == RED
    assert pixel(sent[1], 16, 12, 4) == BLUE
    assert engine.last_frame == frames[0]


def test_non_square_device_refuses_quarter_turns() -> None:
    engine, driver, stored = make_engine(3, 2)
    assert engine.orientations() == [0, 2]
    assert engine.snapshot()["orientations"] == [0, 180]
    with pytest.raises(ValueError):
        run(engine.set_orientation(1))
    assert stored == {}
    run(engine.set_orientation(2))
    run(engine.send(frame(3, 2, {(0, 0): RED})))
    assert pixel(driver.shown[-1], 3, 2, 1) == RED


def test_normal_sends_the_frame_unchanged() -> None:
    engine, driver, _ = make_engine()
    f = marker(20, 20)
    run(engine.send(f))
    assert driver.shown[-1] == f
