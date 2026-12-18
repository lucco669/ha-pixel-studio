"""Driver: iPixel Color Bluetooth LED pixel panels (LED_BLE_*)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from ..canvas import encode_gif, encode_png
from . import ipixel_proto as proto
from .base import (
    CAP_BRIGHTNESS,
    CAP_GIF,
    CAP_NATIVE_CLOCK,
    CAP_ORIENTATION,
    CAP_SCOREBOARD,
    CAP_SLOTS,
    CAP_TIMER,
    Driver,
    Family,
)
from .ipixel_link import PanelLink

_LOGGER = logging.getLogger(__name__)

GIF_CACHE = 8
MAX_SLOT = 30
CLOCK_STYLES = 9

FAMILY = Family(
    id="ipixel",
    name="iPixel Color LED panel",
    manufacturer="iPixel",
    kind="matrix",
    app="iPixel Color",
    name_prefixes=("LED_BLE_",),
    service_uuids=(proto.SERVICE_UUID,),
    sizes=("16x16", "32x32", "64x64", "32x16", "64x16", "96x16", "64x20", "128x16", "128x32", "144x16", "192x16"),
    default_size=(32, 32),
    title="Pixel panel",
    note="Pixel panels, signs and glasses sold with the iPixel Color app (also Action's B.K. Light LED fun screen, 64x16). Size is read from the panel.",
)


class IPixelDriver(Driver):
    FAMILY = FAMILY
    CAPS = frozenset({CAP_BRIGHTNESS, CAP_ORIENTATION, CAP_GIF, CAP_SLOTS, CAP_NATIVE_CLOCK, CAP_SCOREBOARD, CAP_TIMER})
    FRAME_SECONDS = 0.15
    MAX_SLOT = MAX_SLOT
    CLOCK_STYLES = CLOCK_STYLES

    def __init__(self, hass: HomeAssistant, address: str, name: str, options: dict[str, Any] | None = None) -> None:
        super().__init__(hass, address, name, options)
        if self.options.get("width") and self.options.get("height"):
            self.width, self.height = int(self.options["width"]), int(self.options["height"])
        self.link = PanelLink(hass, self.address, name)
        self.link.add_listener(self._link_changed)
        self._gifs: dict[str, bytes] = {}

    @property
    def model(self) -> str:
        return f"iPixel {self.width}x{self.height}"

    @property
    def hw_version(self) -> str | None:
        return f"type {self.link.info.device_type}" if self.link.info else None

    @callback
    def _link_changed(self) -> None:
        info = self.link.info
        if info is not None and (info.width, info.height) != (self.width, self.height):
            _LOGGER.info("Panel %s is %dx%d", self.address, info.width, info.height)
            self.width, self.height = info.width, info.height
            if self.on_size:
                self.on_size(self.width, self.height)
        self.notify()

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
        return self.link.power

    @power.setter
    def power(self, value: bool | None) -> None:
        self.link.power = value

    def facts(self) -> dict[str, Any]:
        link = self.link
        return {
            "available": link.available,
            "connected": link.connected,
            "power": link.power,
            "error": link.last_error,
            "source": link.source,
            "rssi": link.rssi,
            "mtu": link.mtu,
            "uploads": link.uploads,
            "pipeline": link.pipeline,
            "answers": dict(link.answers),
            "odd": list(link.odd),
        }

    def diagnostics(self) -> dict[str, Any]:
        return self.link.diagnostics()

    # -------------------------------------------------------------- pictures
    async def show(self, frame: bytes, *, live: bool = False) -> None:
        if len(frame) > 64 * 64 * 3:  # big signs: keep the event loop free
            png = await self.hass.async_add_executor_job(encode_png, frame, self.width, self.height)
        else:
            png = encode_png(frame, self.width, self.height)
        await self.link.send_picture(png, pipelined=live)
        if self.link.power is False:
            self.link.power = True

    async def flush(self) -> None:
        await self.link.flush()

    async def reconnect(self) -> None:
        await self.link.reconnect()

    async def set_power(self, on: bool) -> None:
        await self.link.set_power(on)

    async def set_brightness(self, level: int) -> None:
        await super().set_brightness(level)
        await self.link.command(proto.brightness(self.brightness))

    async def set_orientation(self, value: int) -> None:
        await self.link.command(proto.orientation(int(value) & 3))

    async def identify(self) -> None:
        """Three white flashes of a frame, then black (the engine re-sends its picture after)."""
        n = self.width * self.height
        white, black = bytes([255]) * (n * 3), bytes(n * 3)
        for _ in range(3):
            await self.show(white)
            await asyncio.sleep(0.35)
            await self.show(black)
            await asyncio.sleep(0.35)

    async def send_gif(self, frames: list[bytes], durations: list[int], slot: int = 0) -> dict[str, Any]:
        key = hashlib.sha1(b"".join(frames) + json.dumps(durations).encode()).hexdigest()
        gif = self._gifs.get(key)
        if gif is None:
            gif = await self.hass.async_add_executor_job(encode_gif, frames, durations, self.width, self.height)
            self._gifs[key] = gif
            while len(self._gifs) > GIF_CACHE:
                self._gifs.pop(next(iter(self._gifs)))
        t0 = asyncio.get_running_loop().time()
        await self.link.send_gif(gif, slot)
        return {"bytes": len(gif), "seconds": round(asyncio.get_running_loop().time() - t0, 2), "frames": len(frames)}

    async def native(self, action: dict[str, Any]) -> None:
        t = action["type"]
        if t == "slot":
            await self.link.command(proto.show_slot(int(action["slot"])))
        elif t == "native_clock":
            await self.link.command(
                proto.clock_mode(
                    int(action.get("style", 0)),
                    show_date=bool(action.get("show_date", True)),
                    format_24=bool(action.get("format_24", True)),
                    now=dt_util.now(),
                )
            )
        elif t == "scoreboard":
            await self.link.command(proto.scoreboard(int(action.get("p1", 0)), int(action.get("p2", 0))))
        else:
            await super().native(action)
        self.link.power = True

    async def delete_slot(self, slot: int) -> None:
        await self.link.command(proto.delete_slot(slot))

    async def timer(self, action: str) -> None:
        await self.link.command(proto.timer(action))
