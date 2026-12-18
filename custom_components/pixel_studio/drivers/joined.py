"""Driver: two or more screens shown as one picture ("double fun").

Each member keeps its own driver and its own Bluetooth link. A frame for the
joined canvas is cut into one piece per member and the pieces go out at the
same time. Members sit side by side ("row", left to right) or stacked
("column", top to bottom) in the order the entry lists them.

The entry's address is the members' addresses joined by "+" (sorted, so it
stays the same when the order changes).
"""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .base import CAP_BRIGHTNESS, Driver, DriverError, Family

ROW = "row"
COLUMN = "column"
ARRANGEMENTS = (ROW, COLUMN)
MAX_MEMBERS = 4
SEPARATOR = "+"

# Shown one per member while blinking, so people can see which screen is first.
MARKS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0))

FAMILY = Family(
    id="joined",
    name="Joined screens",
    manufacturer="Pixel Studio",
    kind="matrix",
    app="iPixel Color",
    title="Joined screens",
    note="Two or more iPixel screens shown as one picture, side by side or stacked (the app's 'double fun').",
)


def joined_address(addresses: list[str]) -> str:
    return SEPARATOR.join(sorted(a.upper() for a in addresses))


def member_addresses(address: str) -> list[str]:
    return [a for a in address.upper().split(SEPARATOR) if a] if SEPARATOR in address else []


def boxes(sizes: list[tuple[int, int]], arrangement: str) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """Canvas size and each member's (x, y, w, h) on it."""
    out: list[tuple[int, int, int, int]] = []
    pos = 0
    for w, h in sizes:
        if arrangement == COLUMN:
            out.append((0, pos, w, h))
            pos += h
        else:
            out.append((pos, 0, w, h))
            pos += w
    if arrangement == COLUMN:
        return max(w for w, _ in sizes), pos, out
    return pos, max(h for _, h in sizes), out


def cut(frame: bytes, width: int, height: int, box: tuple[int, int, int, int]) -> bytes:
    """One member's piece of a canvas frame (black where the canvas is smaller)."""
    x0, y0, w, h = box
    span = max(0, min(w, width - x0))
    pad = bytes((w - span) * 3)
    rows = []
    for y in range(y0, y0 + h):
        if y < height and span:
            start = (y * width + x0) * 3
            rows.append(frame[start : start + span * 3] + pad)
        else:
            rows.append(bytes(w * 3))
    return b"".join(rows)


class JoinedDriver(Driver):
    FAMILY = FAMILY
    # Native GIFs, slots and the screens' own clocks would run on each screen apart,
    # so the joined device streams everything; orientation is done in software.
    CAPS = frozenset({CAP_BRIGHTNESS})
    TRANSPORT = "group"
    FRAME_SECONDS = 0.15

    def __init__(self, hass: HomeAssistant, address: str, name: str, options: dict[str, Any] | None = None) -> None:
        super().__init__(hass, address, name, options)
        from . import create  # noqa: PLC0415 - the registry imports this module

        self.arrangement = self.options.get("arrangement") if self.options.get("arrangement") in ARRANGEMENTS else ROW
        specs = list(self.options.get("members") or [])
        if not 2 <= len(specs) <= MAX_MEMBERS:
            raise DriverError(f"A joined device needs 2 to {MAX_MEMBERS} screens, got {len(specs)}")
        self.members: list[Driver] = []
        for i, spec in enumerate(specs):
            size = {k: spec[k] for k in ("width", "height") if spec.get(k)}
            member = create(hass, spec.get("driver") or "ipixel", spec["address"], f"{name} {i + 1}", size)
            member.add_listener(self._member_changed)
            self.members.append(member)
        self._boxes: list[tuple[int, int, int, int]] = []
        self._layout()

    def _layout(self) -> bool:
        width, height, self._boxes = boxes([(m.width, m.height) for m in self.members], self.arrangement)
        changed = (width, height) != (self.width, self.height)
        self.width, self.height = width, height
        return changed

    @callback
    def _member_changed(self) -> None:
        if self._layout() and self.on_size:
            self.on_size(self.width, self.height)
        self.notify()

    @property
    def model(self) -> str:
        first = self.members[0].model
        same = all(m.model == first for m in self.members)
        inner = f"{len(self.members)} x {first}" if same else " + ".join(m.model for m in self.members)
        return f"{inner}, {self.width}x{self.height}"

    # ------------------------------------------------------------------ link
    @callback
    def start(self) -> None:
        for m in self.members:
            m.start()

    async def stop(self) -> None:
        await asyncio.gather(*(m.stop() for m in self.members), return_exceptions=True)

    @property
    def available(self) -> bool:
        return all(m.available for m in self.members)

    @property
    def connected(self) -> bool:
        return all(m.connected for m in self.members)

    @property
    def power(self) -> bool | None:
        states = [m.power for m in self.members]
        if any(s is False for s in states):
            return False
        return True if all(s is True for s in states) else None

    def facts(self) -> dict[str, Any]:
        parts = [{"address": m.address, **m.facts()} for m in self.members]
        rssi = [p["rssi"] for p in parts if p.get("rssi") is not None]
        return {
            "available": self.available,
            "connected": self.connected,
            "power": self.power,
            "error": next((f"{p['address']}: {p['error']}" for p in parts if p.get("error")), None),
            "source": ", ".join(str(p.get("source")) for p in parts if p.get("source")) or None,
            "rssi": min(rssi) if rssi else None,
            "members": parts,
        }

    def diagnostics(self) -> dict[str, Any]:
        return {
            "arrangement": self.arrangement,
            "size": [self.width, self.height],
            "members": [{"address": m.address, **m.diagnostics()} for m in self.members],
        }

    async def _all(self, calls: list[Any]) -> None:
        """Run one call per member together; fail with the first error after all are done."""
        results = await asyncio.gather(*calls, return_exceptions=True)
        for r in results:
            if isinstance(r, BaseException):
                if isinstance(r, DriverError):
                    raise r
                raise DriverError(str(r) or type(r).__name__) from r

    # -------------------------------------------------------------- pictures
    def pieces(self, frame: bytes) -> list[bytes]:
        return [cut(frame, self.width, self.height, box) for box in self._boxes]

    async def show(self, frame: bytes, *, live: bool = False) -> None:
        await self._all([m.show(p, live=live) for m, p in zip(self.members, self.pieces(frame), strict=True)])

    async def flush(self) -> None:
        await self._all([m.flush() for m in self.members])

    async def set_power(self, on: bool) -> None:
        await self._all([m.set_power(on) for m in self.members])

    async def set_brightness(self, level: int) -> None:
        await super().set_brightness(level)
        await self._all([m.set_brightness(self.brightness) for m in self.members])

    async def identify(self) -> None:
        """Each screen lights up in its own colour (first red, then green, blue, yellow), twice."""
        frame = bytearray(self.width * self.height * 3)
        for i, (x0, y0, w, h) in enumerate(self._boxes):
            mark = bytes(MARKS[i % len(MARKS)])
            for y in range(y0, y0 + h):
                start = (y * self.width + x0) * 3
                frame[start : start + w * 3] = mark * w
        black = bytes(len(frame))
        for _ in range(2):
            await self.show(bytes(frame))
            await asyncio.sleep(1.2)
            await self.show(black)
            await asyncio.sleep(0.4)

    def member(self, address: str) -> Driver | None:
        address = address.upper()
        return next((m for m in self.members if m.address == address), None)
