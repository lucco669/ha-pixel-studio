"""What every device driver offers the engine, the entities and the page.

A driver owns the connection to one device and turns full RGB frames (row-major,
3 bytes a pixel, at the driver's own width x height) into whatever the device
understands. Everything else (effects, text, clocks, the library, the schedule)
is shared and never knows which device it draws for.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar

from homeassistant.core import HomeAssistant, callback

# Capabilities a driver can declare. The engine and the page only offer what a device has.
CAP_BRIGHTNESS = "brightness"  # dims by itself, no re-upload needed
CAP_ORIENTATION = "orientation"  # rotates the picture by itself
CAP_GIF = "gif"  # plays an uploaded GIF by itself ("playback: native")
CAP_SLOTS = "slots"  # keeps GIFs in numbered slots
CAP_NATIVE_CLOCK = "native_clock"
CAP_SCOREBOARD = "scoreboard"
CAP_TIMER = "timer"
CAP_SCENES = "scenes"  # built-in animations
CAP_MUSIC = "music"  # reacts to sound with its own microphone
CAP_SOLID = "solid"  # a solid colour of its own (any colour, not only what pixels can show)

# Native action type -> the capability it needs.
NATIVE_ACTIONS: dict[str, str] = {
    "slot": CAP_SLOTS,
    "native_clock": CAP_NATIVE_CLOCK,
    "scoreboard": CAP_SCOREBOARD,
    "scene": CAP_SCENES,
    "music": CAP_MUSIC,
}


class DriverError(Exception):
    """The device could not be reached or did not take a command."""


class NotSupported(DriverError):
    """The device has no such feature."""


@dataclass(frozen=True)
class Family:
    """One kind of device: how to recognise it and what it is."""

    id: str
    name: str  # what people call it ("iPixel Color LED panel")
    manufacturer: str
    kind: str  # "matrix", "curtain", "strip", "light"
    app: str  # the phone app it ships with, which is how most people know it
    # Recognising it from a Bluetooth advertisement.
    name_prefixes: tuple[str, ...] = ()
    service_uuids: tuple[str, ...] = ()
    manufacturer_ids: tuple[int, ...] = ()
    note: str = ""
    # Sizes people can pick when adding one by hand ("32x32"); empty = fixed or self-reported.
    sizes: tuple[str, ...] = ()
    default_size: tuple[int, int] = (32, 32)
    title: str = "Device"  # default entry title, followed by the address tail
    extra: dict[str, Any] = field(default_factory=dict)

    def matches(self, name: str | None, uuids: list[str] | tuple[str, ...], manufacturer_ids: Any = ()) -> bool:
        name = name or ""
        if any(name.startswith(p) for p in self.name_prefixes):
            return True
        low = {u.lower() for u in uuids}
        if any(u in low for u in self.service_uuids):
            return True
        return any(m in self.manufacturer_ids for m in manufacturer_ids or ())


class Driver:
    """Base class. Subclasses set FAMILY and CAPS and implement the transport."""

    FAMILY: ClassVar[Family]
    CAPS: ClassVar[frozenset[str]] = frozenset()
    # How the device is reached: "bluetooth" (address = MAC) or "wifi" (address = device id).
    TRANSPORT: ClassVar[str] = "bluetooth"
    # Rough seconds a full frame takes, for the page ("about 1 picture a second").
    FRAME_SECONDS: ClassVar[float] = 0.2

    def __init__(self, hass: HomeAssistant, address: str, name: str, options: dict[str, Any] | None = None) -> None:
        self.hass = hass
        self.address = address.upper()
        self.name = name
        self.options = dict(options or {})
        self.width, self.height = self.FAMILY.default_size
        self.brightness = 80  # 1-100
        # Called with (w, h) when the device tells us its real size.
        self.on_size: Callable[[int, int], None] | None = None
        self._listeners: set[Callable[[], None]] = set()

    # ------------------------------------------------------------ listeners
    @callback
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(cb)
        return lambda: self._listeners.discard(cb)

    @callback
    def notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    def has(self, cap: str) -> bool:
        return cap in self.CAPS

    def require(self, cap: str, what: str) -> None:
        if cap not in self.CAPS:
            raise NotSupported(f"{self.FAMILY.name} cannot {what}")

    @property
    def model(self) -> str:
        return f"{self.FAMILY.name} {self.width}x{self.height}"

    # ------------------------------------------------------- link (override)
    @callback
    def start(self) -> None:
        raise NotImplementedError

    async def stop(self) -> None:
        raise NotImplementedError

    @property
    def available(self) -> bool:
        raise NotImplementedError

    @property
    def connected(self) -> bool:
        raise NotImplementedError

    @property
    def power(self) -> bool | None:
        """What we last know about the power (None = unknown)."""
        return None

    def facts(self) -> dict[str, Any]:
        """Link facts for the page and the sensor."""
        return {"available": self.available, "connected": self.connected, "power": self.power}

    def diagnostics(self) -> dict[str, Any]:
        return self.facts()

    # --------------------------------------------------- pictures (override)
    async def show(self, frame: bytes, *, live: bool = False) -> None:
        """Show one RGB frame of width x height. live: part of a fast stream."""
        raise NotImplementedError

    async def flush(self) -> None:
        """Wait until everything sent has been taken."""

    async def set_power(self, on: bool) -> None:
        raise NotImplementedError

    async def reconnect(self) -> None:
        """Drop the link so the next command connects afresh (no-op without a lasting link)."""

    async def set_brightness(self, level: int) -> None:
        """1-100. Drivers without CAP_BRIGHTNESS apply it with the next picture (or re-send)."""
        self.brightness = max(1, min(100, int(level)))

    @callback
    def forget_picture(self) -> None:
        """Send the next picture whole, even if the device should already show it."""

    async def keepalive(self, seconds: int) -> bool:
        """Switch off by itself unless told again within `seconds` (0 cancels).

        Lets a status board go dark when Home Assistant stops updating it, instead of
        showing old colours. False: the device has no such timer.
        """
        return False

    async def identify(self) -> None:
        """Make the device easy to spot (a short flash)."""
        raise NotSupported("this device cannot blink")

    # ------------------------------------------------ optional (capabilities)
    async def solid(self, rgb: tuple[int, int, int]) -> None:
        raise NotSupported("no solid colour mode")

    async def native(self, action: dict[str, Any]) -> None:
        """Run a native action (see NATIVE_ACTIONS)."""
        raise NotSupported(f"{self.FAMILY.name} has no {action.get('type')} of its own")

    async def send_gif(self, frames: list[bytes], durations: list[int], slot: int = 0) -> dict[str, Any]:
        raise NotSupported(f"{self.FAMILY.name} cannot play GIFs by itself")

    async def delete_slot(self, slot: int) -> None:
        raise NotSupported("no GIF slots")

    async def set_orientation(self, value: int) -> None:
        raise NotSupported("no orientation setting")

    async def timer(self, action: str) -> None:
        raise NotSupported("no stopwatch")


def link_source(client: Any) -> str | None:
    """Which adapter or proxy a bleak client is connected through."""
    scanner = getattr(client, "_connected_scanner", None) or getattr(
        getattr(client, "_backend", None), "_connected_scanner", None
    )
    return getattr(scanner, "source", None) or getattr(scanner, "name", None)
