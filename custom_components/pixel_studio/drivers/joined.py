"""Driver: two or more screens shown as one picture ("double fun").

Each member keeps its own driver and its own Bluetooth link. A frame for the
joined canvas is cut into one piece per member and the pieces go out at the
same time. Members sit side by side ("row", left to right) or stacked
("column", top to bottom) in the order the entry lists them.

The entry's address is the members' addresses joined by "+" (sorted, so it
stays the same when the order changes).

Every member has its own feed: the newest piece waits there and the feed sends it
when the member is free. A member that is reconnecting or failing does not hold
the others back; it keeps retrying in the background with the newest piece and
catches up when it is back.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .base import CAP_BRIGHTNESS, Driver, DriverError, Family

_LOGGER = logging.getLogger(__name__)

ROW = "row"
COLUMN = "column"
ARRANGEMENTS = (ROW, COLUMN)
MAX_MEMBERS = 4
SEPARATOR = "+"

# Shown one per member while blinking, so people can see which screen is first.
MARKS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0))

# A single picture waits this long for every member that is keeping up; once one
# member has it, the others get GRACE_S more before the picture counts as shown.
PICTURE_WAIT_S = 60.0
LIVE_WAIT_S = 3.0
GRACE_S = 2.0
LIVE_GRACE_S = 0.6
RETRY_MAX_S = 20.0
# A member that keeps failing to connect while the others are connected: seen on an
# ESPHome proxy that held two of the screens and refused the third until all links were
# dropped and made again. Every REGROUP_EVERY failures (at most every REGROUP_S) the
# others drop their links too, so they all connect afresh.
REGROUP_EVERY = 2
REGROUP_S = 120.0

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


class Feed:
    """The newest piece for one member and the task that sends it."""

    def __init__(
        self,
        hass: HomeAssistant,
        driver: Driver,
        recovered: Callable[[Driver], Any],
        stuck: Callable[[Driver], Any] | None = None,
    ) -> None:
        self.hass = hass
        self.driver = driver
        self._recovered = recovered
        self._stuck = stuck
        self.piece: bytes | None = None
        self.live = False
        self.serial = 0  # of the newest piece handed in
        self.sent = 0  # serial of the last piece the member took
        self.failures = 0  # in a row; 0 = keeping up
        self.error: str | None = None
        self.task: asyncio.Task | None = None
        self._waiters: list[tuple[int, asyncio.Future[bool]]] = []

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    @property
    def healthy(self) -> bool:
        return self.failures == 0

    def put(self, piece: bytes, live: bool) -> asyncio.Future[bool]:
        """Hand in the newest piece; the future says whether the member took it (or a newer one)."""
        self.serial += 1
        self.piece, self.live = piece, live
        fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._waiters.append((self.serial, fut))
        if not self.busy:
            self.task = self.hass.async_create_background_task(
                self._run(), name=f"pixel_studio feed {self.driver.address}"
            )
        return fut

    def _settle(self, serial: int, ok: bool) -> None:
        keep = []
        for s, fut in self._waiters:
            if s <= serial:
                if not fut.done():
                    fut.set_result(ok)
            else:
                keep.append((s, fut))
        self._waiters = keep

    async def _run(self) -> None:
        while self.piece is not None:
            piece, live, serial = self.piece, self.live, self.serial
            self.piece = None
            try:
                await self.driver.show(piece, live=live and self.failures == 0)
            except DriverError as err:
                self.failures += 1
                self.error = str(err)
                _LOGGER.debug("Joined member %s failed (%d): %s", self.driver.address, self.failures, err)
                self._settle(serial, False)
                if self.piece is None:  # nothing newer: try this one again
                    self.piece, self.live, self.serial = piece, False, serial
                self.driver.notify()
                if self._stuck is not None and self.failures % REGROUP_EVERY == 0 and not self.driver.connected:
                    try:
                        if await self._stuck(self.driver):
                            continue  # everyone dropped their links: try again at once
                    except DriverError as err:
                        _LOGGER.debug("Regroup for %s: %s", self.driver.address, err)
                await asyncio.sleep(min(RETRY_MAX_S, 1.0 * 2 ** min(self.failures - 1, 5)))
                continue
            was_failing = self.failures > 0
            self.failures, self.error, self.sent = 0, None, serial
            self._settle(serial, True)
            if was_failing:
                _LOGGER.info("Joined member %s is back", self.driver.address)
                try:
                    await self._recovered(self.driver)
                except DriverError as err:
                    _LOGGER.debug("Restoring %s: %s", self.driver.address, err)
                self.driver.notify()

    async def stop(self) -> None:
        self.piece = None
        if self.busy:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self.task = None
        self._settle(self.serial, False)


async def _gather_with_grace(futs: list[asyncio.Future[bool]], timeout: float, grace: float) -> list[bool | None]:
    """Wait for all futures, but at most `grace` after the first one succeeded (None = still going)."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    pending = set(futs)
    while pending:
        left = end - loop.time()
        if left <= 0:
            break
        _done, pending = await asyncio.wait(pending, timeout=left, return_when=asyncio.FIRST_COMPLETED)
        if any(f.done() and f.result() for f in futs):
            end = min(end, loop.time() + grace)
    return [f.result() if f.done() else None for f in futs]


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
        self.feeds = [Feed(hass, m, self._restore, self._regroup) for m in self.members]
        self._power: bool | None = None
        self._regrouped_at: float | None = None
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
        await asyncio.gather(*(f.stop() for f in self.feeds), return_exceptions=True)
        await asyncio.gather(*(m.stop() for m in self.members), return_exceptions=True)

    @property
    def available(self) -> bool:
        # One screen out of reach must not make the pair unavailable: the rest still shows.
        return any(m.available or m.connected for m in self.members)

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
        parts = [
            {
                "address": m.address,
                **m.facts(),
                **({"error": f.error} if f.error else {}),
                "catching_up": not f.healthy,
                "box": list(box),
            }
            for m, f, box in zip(self.members, self.feeds, self._boxes, strict=True)
        ]
        rssi = [p["rssi"] for p in parts if p.get("rssi") is not None]
        error = next((p for p in parts if p.get("error")), None)
        text = None
        if error is not None:
            short = error["address"].replace(":", "")[-4:]
            why = str(error["error"]).split("; ")[0]
            why = why if len(why) <= 160 else why[:157] + "..."
            others = any(p.get("connected") for p in parts if p is not error)
            text = f"Screen {short} {'is reconnecting' if error['catching_up'] else 'has a problem'}{', the others keep playing' if others else ''}: {why}"
        return {
            "available": self.available,
            "connected": self.connected,
            "power": self.power,
            "arrangement": self.arrangement,
            "error": text,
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
        """Hand each member its piece. Waits for the members that keep up, never for one that
        is failing (it retries with the newest piece by itself); fails only when none takes it."""
        waited: list[asyncio.Future[bool]] = []
        for feed, piece in zip(self.feeds, self.pieces(frame), strict=True):
            fut = feed.put(piece, live)
            # Wait for every member that keeps up, so the halves stay in step; a slow one
            # holds the stream back at most the grace time, then gets the newest piece.
            if feed.healthy:
                waited.append(fut)
        if waited:
            results = await _gather_with_grace(
                waited, LIVE_WAIT_S if live else PICTURE_WAIT_S, LIVE_GRACE_S if live else GRACE_S
            )
            if any(results) or None in results:
                return
        if any(f.healthy for f in self.feeds):
            return
        raise DriverError(next((f"{f.driver.address}: {f.error}" for f in self.feeds if f.error), "no screen took the picture"))

    async def flush(self) -> None:
        await self._some([m.flush() for m, f in zip(self.members, self.feeds, strict=True) if f.healthy])

    async def _some(self, calls: list[Any]) -> None:
        """Like _all, but fails only when every call failed (a screen that is down catches up later)."""
        if not calls:
            return
        results = await asyncio.gather(*calls, return_exceptions=True)
        errors = [r for r in results if isinstance(r, BaseException)]
        if errors and len(errors) == len(results):
            err = errors[0]
            if isinstance(err, DriverError):
                raise err
            raise DriverError(str(err) or type(err).__name__) from err

    async def _regroup(self, stuck: Driver) -> bool:
        """`stuck` cannot connect while the others are connected: they all drop their links."""
        loop = asyncio.get_running_loop()
        if self._regrouped_at is not None and loop.time() - self._regrouped_at < REGROUP_S:
            return False
        others = [m for m in self.members if m is not stuck and m.connected]
        if not others:
            return False
        self._regrouped_at = loop.time()
        _LOGGER.info("%s cannot connect; reconnecting all screens of %s", stuck.address, self.name)
        await asyncio.gather(*(m.reconnect() for m in others), return_exceptions=True)
        await asyncio.sleep(1.0)
        return True

    async def _restore(self, member: Driver) -> None:
        """A member that was away is back: give it the pair's brightness and power again."""
        await member.set_brightness(self.brightness)
        if self._power is False:
            await member.set_power(False)

    async def set_power(self, on: bool) -> None:
        self._power = on
        await self._some([m.set_power(on) for m in self.members])

    async def set_brightness(self, level: int) -> None:
        await super().set_brightness(level)
        await self._some([m.set_brightness(self.brightness) for m in self.members])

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
