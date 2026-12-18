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


def test_non_square_frames_turn_a_quarter_into_their_other_shape() -> None:
    f = marker(32, 8)
    assert pixel(canvas.orient_frame(f, 32, 8, 2), 32, 31, 7) == RED
    out = canvas.orient_frame(f, 32, 8, 1)  # 32x8 turned clockwise is 8x32
    assert len(out) == 8 * 32 * 3
    assert pixel(out, 8, 7, 0) == RED and pixel(out, 8, 7, 1) == GREEN
    assert pixel(canvas.orient_frame(f, 32, 8, 3), 8, 0, 31) == RED
    assert canvas.orient_frame(out, 8, 32, 3) == f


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


def test_long_device_hung_on_its_side_draws_on_a_turned_canvas() -> None:
    engine, driver, stored = make_engine(3, 2)
    assert engine.orientations() == [0, 1, 2, 3]
    run(engine.set_orientation(1))
    assert stored == {"orientation": 1}
    assert (engine.width, engine.height) == (2, 3)
    assert engine.snapshot()["width"] == 2 and len(engine.last_frame) == 2 * 3 * 3
    run(engine.send(frame(2, 3, {(0, 0): RED})))
    assert len(driver.shown[-1]) == 3 * 2 * 3
    assert pixel(driver.shown[-1], 3, 2, 0) == RED  # the room's top-left is the device's top-right
    run(engine.set_orientation(2))
    assert (engine.width, engine.height) == (3, 2)


def test_panel_that_turns_itself_leaves_quarter_turns_of_a_long_panel_to_software() -> None:
    engine, driver, _ = make_engine(64, 16, frozenset({base.CAP_ORIENTATION}))
    run(engine.set_orientation(2))
    assert driver.turned == [2] and (engine.width, engine.height) == (64, 16)
    run(engine.set_orientation(3))
    assert driver.turned == [2, 0] and (engine.width, engine.height) == (16, 64)
    run(engine.send(frame(16, 64, {(0, 0): RED})))
    assert pixel(driver.shown[-1], 64, 0, 15) == RED  # counter-clockwise: top-left goes to bottom-left


def test_a_new_canvas_size_redraws_what_was_showing() -> None:
    engine, driver, _ = make_engine(4, 2)
    redone: list[tuple[int, int]] = []

    async def redo() -> int:
        redone.append((engine.width, engine.height))
        engine.job_serial += 1
        return engine.job_serial

    engine._redo, engine.showing, engine.job_serial = redo, "picture", 7
    run(engine.set_orientation(1))
    assert redone == [(2, 4)]
    assert engine.job_serial == 7  # still the scheduler's job


def test_size_learned_reports_the_device_size_not_the_canvas() -> None:
    engine, driver, _ = make_engine(32, 32)
    engine.orientation = 1
    seen: list[tuple[int, int]] = []
    engine.on_size = lambda w, h: seen.append((w, h))
    driver.width, driver.height = 64, 16
    engine._link_changed()
    assert seen == [(64, 16)] and (engine.width, engine.height) == (16, 64)


def test_normal_sends_the_frame_unchanged() -> None:
    engine, driver, _ = make_engine()
    f = marker(20, 20)
    run(engine.send(f))
    assert driver.shown[-1] == f
