"""Driver: Tuya Wi-Fi light panels (Action "Smart panel lights", LSC Smart Connect).

The controller takes a colour per segment through the hidden "paint" data point
(DP 61, Tuya's smear format). Panels are numbered along the chain from the
controller, so a single line of panels gives one segment per panel; a branch makes
panels at the same distance share a number. The canvas is the layout grid, one
pixel per panel. One write paints every panel that gets the same colour, and each
write waits for the controller to report it back, so a frame with six different
colours takes about six round trips (roughly 0.1-0.2 s on a quiet Wi-Fi).
"""

from __future__ import annotations

import asyncio
import base64
import colorsys
import logging
import struct
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .base import CAP_SOLID, Driver, DriverError, Family
from .tuya_link import TuyaLink, TuyaLinkError

_LOGGER = logging.getLogger(__name__)

DP_POWER = "20"
DP_MODE = "21"
DP_PAINT = "61"
PAINT_DP_ID = 61

# Paint data (raw, base64 in JSON): version, dimmer mode, effect, segment count, action, HSV, selection.
PAINT_VERSION = 0
MODE_COLOUR = 1
EFFECT_NONE = 0
ACTION_BUCKET = 0  # every segment
ACTION_PAINT = 1  # the listed segments
MAX_LIST = 127  # the selection byte holds the count in 7 bits

DEFAULT_SEGMENTS = 12
DEFAULT_LAYOUT = "2 1 0 / 3 4 5"  # 3x2, controller at the top right, chain snaking back
FULL_EVERY = 30  # repaint everything now and then, in case a write was lost
V_MIN = 10  # the lowest value the controller takes; 0 means "off" for that panel

FAMILY = Family(
    id="tuya_panels",
    name="Wi-Fi light panels (Tuya)",
    manufacturer="Tuya",
    kind="panels",
    app="LSC Smart Connect / Smart Life",
    default_size=(3, 2),
    title="Light panels",
    note=(
        "Wi-Fi light panels on Tuya's local protocol, such as Action's Smart panel lights (LSC Smart Connect). "
        "Needs the device id and local key. Each panel takes its own colour, a few changes a second."
    ),
    extra={"transport": "wifi"},
)


def parse_layout(text: str | None) -> list[list[int | None]]:
    """'2 1 0 / 3 4 5' -> [[2, 1, 0], [3, 4, 5]]. '-' or '.' is an empty cell."""
    rows: list[list[int | None]] = []
    for raw in (text or DEFAULT_LAYOUT).replace("\n", "/").split("/"):
        cells = raw.replace(",", " ").split()
        if not cells:
            continue
        row: list[int | None] = []
        for cell in cells:
            if cell in ("-", ".", "x"):
                row.append(None)
                continue
            if not cell.isdigit() or not 0 <= int(cell) < 255:
                raise ValueError(f"'{cell}' is not a panel number")
            row.append(int(cell))
        rows.append(row)
    if not rows or not any(c is not None for r in rows for c in r):
        raise ValueError("the layout has no panels")
    width = max(len(r) for r in rows)
    return [r + [None] * (width - len(r)) for r in rows]


def format_layout(rows: list[list[int | None]]) -> str:
    return " / ".join(" ".join("-" if c is None else str(c) for c in r) for r in rows)


def rgb_to_hsv(r: int, g: int, b: int, brightness: int) -> tuple[int, int, int]:
    """Tuya HSV (0-360, 0-1000, 0-1000), scaled by brightness (1-100). Black stays 0 (off)."""
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    value = v * brightness / 100.0
    if value < 0.01:
        return (0, 0, 0)
    return (round(h * 360) % 360, round(s * 100) * 10, max(V_MIN, round(value * 100) * 10))


def paint_bytes(segments: int, hsv: tuple[int, int, int], indexes: list[int] | None) -> bytes:
    """One paint command: every segment (indexes None) or the listed ones."""
    head = bytes([PAINT_VERSION, MODE_COLOUR, EFFECT_NONE, segments & 0xFF])
    colour = struct.pack(">HHH", *hsv)
    if indexes is None:
        return head + bytes([ACTION_BUCKET]) + colour
    return head + bytes([ACTION_PAINT]) + colour + bytes([0x80 | len(indexes)]) + bytes(indexes)


def segments_from_paint(value: Any) -> int | None:
    """The segment count the controller reports in its paint data point."""
    try:
        raw = base64.b64decode(str(value))
    except ValueError:
        return None
    return raw[3] if len(raw) > 4 and raw[3] else None


class TuyaPanelsDriver(Driver):
    FAMILY = FAMILY
    TRANSPORT = "wifi"
    CAPS = frozenset({CAP_SOLID})
    FRAME_SECONDS = 0.7

    def __init__(self, hass: HomeAssistant, address: str, name: str, options: dict[str, Any] | None = None) -> None:
        super().__init__(hass, address, name, options)
        opts = self.options
        self.layout = parse_layout(opts.get("layout"))
        self.height = len(self.layout)
        self.width = len(self.layout[0])
        self.panels = sorted({c for row in self.layout for c in row if c is not None})
        self.segments = int(opts.get("segments") or DEFAULT_SEGMENTS)
        self.link = TuyaLink(
            hass,
            host=str(opts.get("host") or ""),
            dev_id=str(opts.get("device_id") or address.lower()),
            local_key=str(opts.get("local_key") or ""),
            version=str(opts.get("protocol") or "3.5"),
            name=name,
        )
        self.link.add_listener(self._link_changed)
        self._shown: dict[int, tuple[int, int, int]] = {}
        self._last_frame: bytes | None = None
        self._since_full = FULL_EVERY
        self._learned = False
        self.frames = 0
        self.mode: str | None = None  # "picture", "color", "off" or None

    @property
    def model(self) -> str:
        return f"Light panels, {len(self.panels)} panels ({self.width}x{self.height})"

    @property
    def hw_version(self) -> str | None:
        return f"Tuya protocol {self.link.version}"

    # ------------------------------------------------------------------ link
    @callback
    def start(self) -> None:
        self.link.start()

    async def stop(self) -> None:
        await self.link.stop()

    @property
    def available(self) -> bool:
        return self.link.available

    @property
    def connected(self) -> bool:
        return self.link.connected

    @property
    def power(self) -> bool | None:
        value = self.link.dps.get(DP_POWER)
        return None if value is None else bool(value)

    @callback
    def _link_changed(self) -> None:
        if not self.link.connected:
            self._learned = False
            self._unknown()
        self.notify()

    def facts(self) -> dict[str, Any]:
        link = self.link
        return {
            "available": link.available,
            "connected": link.connected,
            "power": self.power,
            "error": link.last_error,
            "source": f"Wi-Fi {link.host}",
            "protocol": link.version,
            "segments": self.segments,
            "panels": len(self.panels),
            "uploads": self.frames,
            "writes": link.writes,
            "echo_misses": link.echo_misses,
        }

    def diagnostics(self) -> dict[str, Any]:
        return {
            **self.link.diagnostics(),
            "layout": format_layout(self.layout),
            "segments": self.segments,
            "mode": self.mode,
        }

    def _unknown(self) -> None:
        """The panels may show something else now: the next picture repaints every panel."""
        self._shown.clear()
        self._since_full = FULL_EVERY

    async def _ready(self) -> None:
        """Connected, on, in colour mode, and the segment count known."""
        await self.link.wait_connected()
        if not self._learned:
            try:
                found = await self.link.request([PAINT_DP_ID])
            except TuyaLinkError:
                found = {}
            count = segments_from_paint(found.get(DP_PAINT))
            if count:
                self.segments = count
            elif DP_PAINT not in found:
                _LOGGER.warning("%s reports no paint data point (61); per-panel colour may not work", self.name)
            self._learned = True
        wants: dict[str, Any] = {}
        if self.link.dps.get(DP_POWER) is False:
            wants[DP_POWER] = True
        if self.link.dps.get(DP_MODE) not in (None, "colour"):
            wants[DP_MODE] = "colour"
        if wants:
            await self.link.set_dps(wants, echo=next(iter(wants)))
            self._unknown()

    async def _paint(self, hsv: tuple[int, int, int], indexes: list[int] | None) -> None:
        data = base64.b64encode(paint_bytes(self.segments, hsv, indexes)).decode()
        if not await self.link.set_dps({DP_PAINT: data}, echo=DP_PAINT):
            _LOGGER.debug("%s did not report paint back in time", self.name)

    # -------------------------------------------------------------- pictures
    def panel_colours(self, frame: bytes) -> dict[int, tuple[int, int, int]]:
        """Panel number -> Tuya HSV, averaging the cells that share a panel."""
        sums: dict[int, list[int]] = {}
        for y, row in enumerate(self.layout):
            for x, panel in enumerate(row):
                if panel is None:
                    continue
                i = (y * self.width + x) * 3
                acc = sums.setdefault(panel, [0, 0, 0, 0])
                acc[0] += frame[i]
                acc[1] += frame[i + 1]
                acc[2] += frame[i + 2]
                acc[3] += 1
        return {
            panel: rgb_to_hsv(r // n, g // n, b // n, self.brightness) for panel, (r, g, b, n) in sums.items()
        }

    async def show(self, frame: bytes, *, live: bool = False) -> None:
        if len(frame) != self.width * self.height * 3:
            raise ValueError(f"a frame for these panels is {self.width}x{self.height}")
        try:
            await self._ready()
            colours = self.panel_colours(frame)
            full = self._since_full >= FULL_EVERY
            todo = colours if full else {p: c for p, c in colours.items() if self._shown.get(p) != c}
            if todo:
                await self._send(todo, everything=full and len(set(colours.values())) == 1)
            self._shown.update(colours)
            self._since_full = 0 if full else self._since_full + 1
        except BaseException:
            # Part of the picture may have arrived: repaint everything next time.
            self._unknown()
            raise
        self._last_frame = frame
        self.mode = "picture"
        if todo:
            self.frames += 1

    async def _send(self, colours: dict[int, tuple[int, int, int]], *, everything: bool = False) -> None:
        groups: dict[tuple[int, int, int], list[int]] = {}
        for panel, hsv in colours.items():
            groups.setdefault(hsv, []).append(panel)
        if everything:
            await self._paint(next(iter(groups)), None)
            return
        # Paint the biggest group first: the picture settles faster to the eye.
        for hsv, panels in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            for start in range(0, len(panels), MAX_LIST):
                await self._paint(hsv, sorted(panels[start : start + MAX_LIST]))

    async def set_power(self, on: bool) -> None:
        await self.link.set_dps({DP_POWER: bool(on)}, echo=DP_POWER)
        if not on:
            self.mode = "off"
        self._unknown()

    async def set_brightness(self, level: int) -> None:
        """Brightness is part of every colour we send: paint the last picture again."""
        await super().set_brightness(level)
        try:
            if self.mode == "picture" and self._last_frame is not None:
                self._unknown()
                await self.show(self._last_frame)
            elif self.mode == "color" and self._color is not None:
                await self.solid(self._color)
        except TuyaLinkError as err:
            raise DriverError(str(err)) from err

    _color: tuple[int, int, int] | None = None

    async def solid(self, rgb: tuple[int, int, int]) -> None:
        await self._ready()
        hsv = rgb_to_hsv(*rgb, self.brightness)
        await self._paint(hsv, None)
        self._color = tuple(rgb)  # type: ignore[assignment]
        self._shown = {p: hsv for p in self.panels}
        self._since_full = 0
        self.mode = "color"

    async def identify(self) -> None:
        await self._ready()
        for _ in range(2):
            await self._paint((0, 0, 1000), None)
            await asyncio.sleep(0.4)
            await self._paint((0, 0, V_MIN), None)
            await asyncio.sleep(0.4)
        self._unknown()
        if self.mode == "picture" and self._last_frame is not None:
            await self.show(self._last_frame)
        elif self.mode == "color" and self._color is not None:
            await self.solid(self._color)
