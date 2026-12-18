"""Driver: Hello Fairy 20x20 Bluetooth LED curtains.

Each LED shows a fully saturated hue, white or nothing, so RGB frames are mapped
to the nearest of those. A full picture takes about a second; frames where few
pixels change go much faster, because only the changed pixels are sent.
"""

from __future__ import annotations

import asyncio
import colorsys
import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback

from . import fairy_proto as proto
from .base import CAP_MUSIC, CAP_SCENES, CAP_SOLID, Driver, DriverError, Family
from .fairy_link import CurtainLink, CurtainLinkError

_LOGGER = logging.getLogger(__name__)

# A full picture now and then, so the curtain cannot drift from what we think it shows.
FULL_EVERY = 20

FAMILY = Family(
    id="hello_fairy",
    name="Hello Fairy curtain",
    manufacturer="Hello Fairy",
    kind="curtain",
    app="Hello Fairy",
    name_prefixes=("Hello Fairy",),
    default_size=(20, 20),
    title="Fairy curtain",
    note="The 20x20 LED curtain sold with the Hello Fairy app. Full pictures take about a second.",
)


def rgb_to_byte(r: int, g: int, b: int, *, black: float = 0.20, white_sat: float = 0.25) -> int:
    """Nearest LED colour: a hue (0-180 = hue/2), white or off."""
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if v < black:
        return proto.OFF
    if s < white_sat:
        return proto.WHITE if v >= 0.5 else proto.OFF
    return min(proto.MAX_HUE_BYTE, max(0, round((h * 360.0 % 360) / 2.0)))


def to_leds(frame: bytes) -> list[int]:
    return [rgb_to_byte(frame[i], frame[i + 1], frame[i + 2]) for i in range(0, len(frame), 3)]


class FairyDriver(Driver):
    FAMILY = FAMILY
    CAPS = frozenset({CAP_SCENES, CAP_MUSIC, CAP_SOLID})
    FRAME_SECONDS = 1.0
    SCENES = proto.SCENES
    SCENE_NAMES = proto.SCENE_NAMES

    def __init__(self, hass: HomeAssistant, address: str, name: str, options: dict[str, Any] | None = None) -> None:
        super().__init__(hass, address, name, options)
        self.width, self.height = proto.WIDTH, proto.HEIGHT
        self.profile = self.options.get("profile") if self.options.get("profile") in proto.PROFILES else proto.DEFAULT_PROFILE
        self.link = CurtainLink(hass, self.address, name)
        self.link.add_listener(self.notify)
        self._last: list[int] | None = None
        self._full_next = True
        self._clear_next = True
        self._deltas = 0
        self._last_brightness: int | None = None
        # What the curtain shows: "picture", "scene", "music", "color", "off" or None.
        self.mode: str | None = None
        self._scene: dict[str, Any] | None = None
        self._color: tuple[int, int, int] | None = None
        self.frames = 0

    @property
    def model(self) -> str:
        info = self.link.info
        return f"Hello Fairy {info.model}" if info and info.model else "Hello Fairy 20x20"

    @property
    def hw_version(self) -> str | None:
        return f"firmware {self.link.info.firmware}" if self.link.info else None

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
        return self.link.state.get("power")

    def facts(self) -> dict[str, Any]:
        link = self.link
        return {
            "available": link.available,
            "connected": link.connected,
            "power": self.power,
            "error": link.last_error,
            "source": link.source,
            "rssi": link.rssi,
            "mtu": link.mtu,
            "uploads": self.frames,
            "profile": self.profile,
        }

    def diagnostics(self) -> dict[str, Any]:
        return {**self.link.diagnostics(), "profile": self.profile, "mode": self.mode}

    def _unknown(self) -> None:
        """The curtain may show something else now: the next picture is complete and clears first."""
        self._full_next = True
        self._clear_next = True

    # -------------------------------------------------------------- pictures
    async def show(self, frame: bytes, *, live: bool = False) -> None:
        if len(frame) != proto.PIXELS * 3:
            raise ValueError("a curtain frame is 20x20")
        leds = to_leds(frame)
        delta = not (
            self._full_next
            or self._last is None
            or self._deltas >= FULL_EVERY
            or self._last_brightness != self.brightness
        )
        try:
            sent = await self._upload(leds, delta=delta, clear=self._clear_next)
        except BaseException:
            # Half a picture may have arrived: start clean next time.
            self._unknown()
            raise
        self._last = leds
        self._full_next = self._clear_next = False
        self._deltas = self._deltas + 1 if delta else 0
        self._last_brightness = self.brightness
        self.mode = "picture"
        if sent:
            self.frames += 1

    async def _upload(self, leds: list[int], *, delta: bool, clear: bool) -> bool:
        """Send a picture (or only its changed pixels). False when nothing changed."""
        if delta and self._last is not None:
            pixels = {i: leds[i] for i in range(proto.PIXELS) if leds[i] != self._last[i]}
            if not pixels:
                return False
        else:
            delta = False
            pixels = proto.whole_frame(leds)
        pace = proto.PROFILES[self.profile]
        messages = list(proto.pixel_messages(pixels))
        async with self.link.session(pictures=True):
            await self.link.ensure_on()
            if not delta and clear:
                await self.link.send(proto.picture_step(proto.CLEAR))
                await asyncio.sleep(pace["init"])
            await self.link.send(proto.picture_step(proto.DRAW))
            await asyncio.sleep(pace["draw"])
            for number, message in enumerate(messages, 1):
                await self.link.send(message)
                if number < len(messages):
                    await asyncio.sleep(pace["packet"])
            await asyncio.sleep(pace["process"])
            await self.link.send(proto.picture_step(proto.COMMIT))
            await asyncio.sleep(pace["commit"])
            await self.link.send(proto.picture_show("still", self.brightness, 50))
            await asyncio.sleep(pace["show"])
        self.link.state.update(power=True, mode=proto.MODE_SCENE, picture=True)
        self.link.state.pop("scene", None)
        return True

    async def set_power(self, on: bool) -> None:
        await self.link.set_power(on)
        if not on:
            self.mode = "off"
            self._unknown()

    async def set_brightness(self, level: int) -> None:
        """The curtain takes brightness with each picture, scene or colour: send it again."""
        await super().set_brightness(level)
        try:
            if self.mode == "picture" and self._last is not None:
                await self._upload(self._last, delta=False, clear=False)
                self._last_brightness = self.brightness
            elif self.mode == "scene" and self._scene:
                await self.link.set_scene(int(self._scene["scene"]), self.brightness, self._scene.get("speed"))
            elif self.mode == "color" and self._color:
                await self.solid(self._color)
        except CurtainLinkError as err:
            raise DriverError(str(err)) from err

    async def solid(self, rgb: tuple[int, int, int]) -> None:
        h, s, v = colorsys.rgb_to_hsv(*(c / 255.0 for c in rgb))
        await self.link.set_color(h * 360.0, s * 100.0, max(1.0, v * self.brightness))
        self._color = tuple(rgb)  # type: ignore[assignment]
        self.mode = "color"
        self._unknown()

    async def identify(self) -> None:
        for hue in (0, 120, 240):
            await self.link.set_color(hue, 100, 100)
            await asyncio.sleep(0.5)
        await self.link.set_color(0, 0, 100)
        await asyncio.sleep(0.5)
        self._unknown()

    async def native(self, action: dict[str, Any]) -> None:
        t = action["type"]
        if t == "scene":
            number = int(action.get("scene", 1))
            if not 1 <= number <= proto.SCENES:
                raise ValueError(f"scene must be 1-{proto.SCENES}")
            speed = action.get("speed")
            await self.link.set_scene(number, self.brightness, None if speed is None else int(speed))
            self._scene = {"scene": number, "speed": speed}
            self.mode = "scene"
        elif t == "music":
            await self.link.set_music(
                mode=int(action.get("mode", 1)),
                sensitivity=int(action.get("sensitivity", 60)),
                brightness=self.brightness,
                hue=int(action.get("hue", 0)),
                saturation=int(action.get("saturation", 100)),
                auto_color=bool(action.get("auto", True)),
            )
            self.mode = "music"
        else:
            await super().native(action)
            return
        self._unknown()
