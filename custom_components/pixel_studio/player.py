"""Per-device playback engine: one job at a time. Frames go to the device's driver,
streamed one by one or (where the device can) baked into a GIF it loops by itself."""

from __future__ import annotations

import asyncio
import logging
import random
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .canvas import Canvas, fit_frame, frame_to_b64, orient_frame
from .const import DOMAIN, SIGNAL_STATUS
from .drivers import Driver, DriverError
from .drivers.base import CAP_GIF, CAP_ORIENTATION, CAP_SLOTS, CAP_SOLID, NATIVE_ACTIONS
from .show import Show
from .sources import (
    BAKEABLE,
    ENGINE_TYPES,
    action_source,
    bake_action,
    library,
    monotonic,
    resolve_item,
)

_LOGGER = logging.getLogger(__name__)

UPLOAD_ATTEMPTS = 3
# The page mirror gets at most this many snapshots per second.
SNAPSHOT_FPS = 4.0


class PanelEngine:
    """Drives one device. Jobs are cooperative: stop waits for the frame in flight."""

    def __init__(self, hass: HomeAssistant, driver: Driver, name: str) -> None:
        self.hass = hass
        self.driver = driver
        self.address = driver.address
        self.name = name
        # The canvas everything draws on: the picture as the room sees it. It is the
        # device's own size, or that size turned (16x128 for a 128x16 device hung on
        # its side) while a quarter turn is done in software.
        self.width, self.height = driver.width, driver.height
        # How the device hangs: quarter turns clockwise (0-3) and left-right mirror.
        # Square devices with CAP_ORIENTATION turn by themselves (others only by 180);
        # for the rest, and for the mirror, every frame is turned in software right
        # before it goes out. last_frame and the page always keep the room's view.
        self.orientation = 0
        self.mirror = False
        # Starts the last picture or job again, drawn for a new canvas size.
        self._redo: Callable[[], Awaitable[int]] | None = None
        # Called with the changed settings so the config entry can store them.
        self.on_settings: Callable[..., None] | None = None
        self.last_frame: bytes = bytes(self.width * self.height * 3)
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._listeners: set[Callable[[], None]] = set()
        self.status: dict[str, Any] = {
            "state": "idle",
            "job": None,
            "origin": None,
            "item": None,
            "frames_sent": 0,
            "last_upload_s": None,
            "avg_upload_s": None,
            "fps": None,
            "error": None,
            "updated": None,
        }
        self._last_frame_at: float | None = None
        self._period: float | None = None  # smoothed time between frames of the running job
        self._last_push = 0.0
        self._push_handle: asyncio.TimerHandle | None = None
        # Bumped on every job start, so the scheduler can tell its job from a manual one.
        self.job_serial = 0
        # What the panel shows when no job runs: "picture", "gif", "native", "off" or None (unknown).
        self.showing: str | None = None
        self.on_size: Callable[[int, int], None] | None = None
        # The status board for this device (status.StatusBoard), set up with the entry.
        self.board: Any = None
        # Told what long-running thing plays now (None: nothing to bring back), so it can
        # start again after Home Assistant restarts.
        self.on_resume: Callable[[dict[str, Any] | None], None] | None = None
        driver.add_listener(self._link_changed)

    @property
    def brightness(self) -> int:
        return self.driver.brightness

    @brightness.setter
    def brightness(self, value: int) -> None:
        self.driver.brightness = max(1, min(100, int(value)))

    def has(self, cap: str) -> bool:
        return self.driver.has(cap)

    def orientations(self) -> list[int]:
        """Quarter turns this device can take: all of them (in software where it can't)."""
        return [0, 1, 2, 3]

    def _native_turn(self, rotation: int) -> bool:
        """Whether the device turns the picture this way by itself."""
        d = self.driver
        return self.has(CAP_ORIENTATION) and (d.width == d.height or rotation in (0, 2))

    def _room_size(self, rotation: int | None = None) -> tuple[int, int]:
        rotation = self.orientation if rotation is None else rotation
        d = self.driver
        if rotation in (1, 3) and not self._native_turn(rotation):
            return d.height, d.width
        return d.width, d.height

    @callback
    def apply_size(self) -> bool:
        """Follow the device's size and the orientation; True when the canvas changed."""
        size = self._room_size()
        if size == (self.width, self.height):
            return False
        self.width, self.height = size
        self.last_frame = bytes(self.width * self.height * 3)
        return True

    def _out(self, frame: bytes) -> bytes:
        """The frame as the device must get it (see orientation / mirror)."""
        rotation = 0 if self._native_turn(self.orientation) else self.orientation
        if not self.mirror and rotation == 0:
            return frame
        return orient_frame(frame, self.width, self.height, rotation, self.mirror)

    # ------------------------------------------------------------------ status
    @callback
    def _link_changed(self) -> None:
        d = self.driver
        if self.apply_size() and self.on_size:
            self.on_size(d.width, d.height)  # the device's own size, as stored in the entry
        self._push(force=True)

    @callback
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(cb)
        return lambda: self._listeners.discard(cb)

    @callback
    def _changed(self, **values: Any) -> None:
        self.status.update(values)
        self.status["updated"] = dt_util.utcnow().isoformat()
        self._push(force=bool(values) and "frames_sent" not in values)

    @callback
    def _push(self, force: bool = False) -> None:
        """Tell entities and pages; frame-by-frame updates are throttled."""
        now = monotonic()
        if not force and now - self._last_push < 1.0 / SNAPSHOT_FPS:
            if self._push_handle is None:
                self._push_handle = self.hass.loop.call_later(1.0 / SNAPSHOT_FPS, self._push_later)
            return
        self._last_push = now
        async_dispatcher_send(self.hass, SIGNAL_STATUS.format(self.address))
        for cb in list(self._listeners):
            cb()

    @callback
    def _push_later(self) -> None:
        self._push_handle = None
        self._push(force=True)

    def snapshot(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "brightness": self.brightness,
            "orientation": self.orientation,
            "orientations": [o * 90 for o in self.orientations()],
            "mirror": self.mirror,
            "showing": self.showing,
            "status": dict(self.status),
            "frame": frame_to_b64(self.last_frame),
            "link": named_facts(self.hass, self.driver.facts()),
            "device": device_facts(self.driver),
        }

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    # --------------------------------------------------------------- transport
    async def send(self, frame: bytes, *, force: bool = False, live: bool = False) -> None:
        """Show one frame (skipped when the panel already shows exactly this).

        live: part of a fast stream; the next frame may go out before this one is confirmed.
        """
        if len(frame) != self.width * self.height * 3:
            raise ValueError("frame size does not match the panel")
        if not force and frame == self.last_frame and self.showing == "picture":
            return
        t0 = monotonic()
        out = self._out(frame)
        for attempt in range(1, UPLOAD_ATTEMPTS + 1):
            try:
                await self.driver.show(out, live=live and attempt == 1)
                break
            except DriverError as err:
                if attempt == UPLOAD_ATTEMPTS or self._stop.is_set():
                    raise
                _LOGGER.debug("Upload to %s failed (%s), retrying", self.address, err)
                await asyncio.sleep(1.0 * attempt)
        now = monotonic()
        seconds = now - t0
        fps = None
        if self._last_frame_at is not None and self.running:
            # Smoothed: a pipelined frame can return at once after a slow one.
            period = now - self._last_frame_at
            self._period = period if self._period is None else self._period * 0.9 + period * 0.1
            fps = round(1.0 / self._period, 1) if self._period > 0 else None
        self._last_frame_at = now
        avg = self.status["avg_upload_s"]
        avg = seconds if avg is None else avg * 0.8 + seconds * 0.2
        self.last_frame = frame
        self.showing = "picture"
        self._changed(
            frames_sent=self.status["frames_sent"] + 1,
            last_upload_s=round(seconds, 3),
            avg_upload_s=round(avg, 3),
            fps=fps,
            error=None,
        )

    async def send_gif(self, frames: list[bytes], durations: list[int], *, slot: int = 0) -> dict[str, Any]:
        """Upload frames as a GIF the device loops itself (slot 0 = play now, 1..N = store too)."""
        self.driver.require(CAP_GIF, "play GIFs by itself")
        self._changed(item=self.status.get("item"), last_upload_s=None)
        result = await self.driver.send_gif([self._out(f) for f in frames], durations, slot)
        self.last_frame = frames[0]
        self.showing = "gif"
        self._changed(last_upload_s=result.get("seconds"), error=None)
        return result

    # -------------------------------------------------------------------- jobs
    async def stop(self) -> None:
        task = self._task
        if task is None or task.done():
            return
        self._stop.set()
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=10)
        except (TimeoutError, asyncio.CancelledError):
            task.cancel()
        except Exception:  # noqa: BLE001 - job errors are reported in status
            pass

    async def settled(self, timeout: float) -> bool:
        """Wait for the running job to end. True when it ended without an error."""
        task = self._task
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=timeout)
        return not self.running and not self.status.get("error")

    async def show_again(self, frame: bytes) -> None:
        """Send a still picture again in full, in case the device lost it."""
        self.driver.forget_picture()
        await self.send(frame, force=True)

    async def start(
        self, job: str, work: Callable[[], Awaitable[None]], *, origin: str = "manual", item: str | None = None
    ) -> int:
        await self.stop()
        self._stop = asyncio.Event()
        self._last_frame_at = None
        self._period = None
        self.job_serial += 1
        self._changed(state="playing", job=job, origin=origin, item=item, error=None, fps=None)
        self._task = self.hass.async_create_background_task(
            self._run(work), name=f"pixel_studio {self.address} {job}"
        )
        return self.job_serial

    async def _run(self, work: Callable[[], Awaitable[None]]) -> None:
        try:
            await work()
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Pixel Studio job failed on %s: %s", self.address, err)
            self._changed(error=str(err))
        finally:
            self._changed(state="idle", job=None, fps=None)

    async def wait(self, seconds: float | None, wake: asyncio.Event | None = None) -> bool:
        """Sleep unless stopped (None = until stopped); `wake` ends the sleep early.
        Returns False when the job should end."""
        if self._stop.is_set():
            return False
        if seconds is not None and seconds <= 0:
            return True
        if wake is not None:
            if wake.is_set():
                return True
            waiters = [asyncio.ensure_future(self._stop.wait()), asyncio.ensure_future(wake.wait())]
            try:
                await asyncio.wait(waiters, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for w in waiters:
                    w.cancel()
            return not self._stop.is_set()
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except TimeoutError:
            return True
        return False

    async def run_source(self, source: AsyncIterator[Show], deadline: float | None = None) -> bool:
        """Play a source until it ends, the deadline passes or the job is stopped.
        Returns False when stopped (the caller should end the job)."""
        try:
            async for step in source:
                if self._stop.is_set():
                    return False
                if deadline is not None and monotonic() >= deadline:
                    return True
                t0 = monotonic()
                await self.send(step.frame, live=step.hold is not None and step.hold < 1.0)
                if step.hold is None:
                    # Finished: keep the picture. In a timed slot, keep it until the slot ends.
                    if deadline is None:
                        return True
                    return await self.wait(deadline - monotonic())
                wait = step.hold - (monotonic() - t0)
                if deadline is not None:
                    wait = min(wait, deadline - monotonic())
                if not await self.wait(wait, step.wake):
                    return False
            if deadline is not None:
                return await self.wait(deadline - monotonic())
            return True
        finally:
            await source.aclose()

    async def run_action(self, action: dict[str, Any], deadline: float | None, *, repeat: bool) -> bool:
        """One action inside a job (also a playlist step). False when stopped."""
        action = resolve_item(self.hass, action)
        t = action["type"]
        if t in NATIVE_ACTIONS:
            await self._native(action)
            return await self.wait(None if deadline is None else deadline - monotonic())
        if t in BAKEABLE and action.get("playback") == "native" and self.has(CAP_GIF):
            self._changed(job=f"{_job_name(action)} (uploading)")
            frames, durations = await self.hass.async_add_executor_job(
                bake_action, self.hass, action, self.width, self.height
            )
            if self._stop.is_set():
                return False
            await self.send_gif(frames, durations)
            self._changed(job=f"{_job_name(action)} (on the panel)")
            return await self.wait(None if deadline is None else deadline - monotonic())
        source = action_source(self.hass, action, self.width, self.height, repeat=repeat)
        return await self.run_source(source, deadline)

    async def _native(self, action: dict[str, Any]) -> None:
        t = action["type"]
        self.driver.require(NATIVE_ACTIONS[t], f"show its own {t.replace('_', ' ')}")
        await self.driver.native(action)
        self.showing = "native"

    # ------------------------------------------------------------ job builders
    async def play(
        self,
        action: dict[str, Any],
        *,
        duration: float | None = None,
        job: str | None = None,
        origin: str = "manual",
        name: str | None = None,
    ) -> int:
        """Start any action. duration=None plays it to its natural end."""
        t = action.get("type")
        if t == "off":
            return await self.turn_off(origin=origin)
        if t == "playlist":
            return await self.play_playlist(library(self.hass).playlist(action["id"]), origin=origin)
        if t == "item":
            item = library(self.hass).item(action["id"])
            name = name or item["name"]
            if item["action"].get("type") in ("playlist", "off"):
                return await self.play(item["action"], duration=duration, origin=origin, name=name)
        if t in ENGINE_TYPES and duration is None:
            # A panel command: nothing to keep running.
            self._redo = None
            await self.stop()
            self.job_serial += 1
            try:
                await self._native(action)
            except Exception as err:
                self._changed(state="idle", job=None, error=str(err))
                raise
            self._changed(state="idle", job=None, origin=origin, item=name or _job_name(action), error=None)
            self.forget()
            return self.job_serial
        repeat = duration is not None
        self._redo = lambda: self.play(action, duration=duration, job=job, origin=origin, name=name)

        async def work() -> None:
            deadline = None if duration is None else monotonic() + duration
            await self.run_action(action, deadline, repeat=repeat)
            # Played to its end: nothing to bring back after a restart.
            self.forget()

        serial = await self.start(job or _job_name(action), work, origin=origin, item=name)
        if duration is None and origin != "schedule" and job != "status board":
            self.remember({"action": action, "name": name, "origin": origin})
        else:
            self.forget()
        return serial

    def remember(self, record: dict[str, Any] | None) -> None:
        """What to start again after a restart (None: nothing)."""
        if self.on_resume:
            self.on_resume(record)

    def forget(self) -> None:
        self.remember(None)

    async def play_playlist(self, playlist: dict[str, Any], *, origin: str = "manual") -> int:
        self._redo = lambda: self.play_playlist(playlist, origin=origin)
        steps = list(playlist.get("steps") or [])
        if not steps:
            raise ValueError("the playlist is empty")
        loop = bool(playlist.get("loop", True))
        shuffle = bool(playlist.get("shuffle", False))
        lib = library(self.hass)

        async def work() -> None:
            while True:
                order = steps[:]
                if shuffle:
                    random.shuffle(order)
                for step in order:
                    try:
                        item = lib.item(step["item"])
                    except ValueError:
                        continue  # deleted from the library meanwhile
                    self._changed(item=f"{playlist['name']} · {item['name']}")
                    action = item["action"]
                    if action.get("type") in ("playlist", "off"):
                        continue
                    seconds = max(3.0, float(step.get("seconds", 30)))
                    try:
                        ok = await self.run_action(action, monotonic() + seconds, repeat=True)
                    except (ValueError, DriverError) as err:
                        _LOGGER.warning("Playlist %s: %s failed: %s", playlist["name"], item["name"], err)
                        self._changed(error=f"{item['name']}: {err}")
                        ok = await self.wait(2)
                    if not ok:
                        return
                if not loop:
                    return

        serial = await self.start(f"playlist {playlist['name']}", work, origin=origin, item=playlist["name"])
        if origin != "schedule" and playlist.get("id"):
            self.remember({"action": {"type": "playlist", "id": playlist["id"]}, "name": playlist["name"], "origin": origin})
        return serial

    async def store_gif(self, action: dict[str, Any], slot: int, name: str | None = None) -> dict[str, Any]:
        """Bake an action and store it in one of the panel's GIF slots (and show it)."""
        action = resolve_item(self.hass, action)
        self.driver.require(CAP_SLOTS, "store GIFs")
        if action["type"] not in BAKEABLE and action["type"] != "picture":
            raise ValueError(f"{action['type']} cannot be stored on the panel")
        await self.stop()
        self.job_serial += 1
        self._changed(state="uploading", job=f"store in slot {slot}", origin="manual", item=None, error=None)
        try:
            if action["type"] == "picture":
                from .sources import _frames_for  # noqa: PLC0415

                frames, durations = _frames_for(action, self.width, self.height), [1000]
            else:
                frames, durations = await self.hass.async_add_executor_job(
                    bake_action, self.hass, action, self.width, self.height
                )
            result = await self.send_gif(frames, durations, slot=slot)
        except Exception as err:
            self._changed(state="idle", job=None, error=str(err))
            raise
        self._changed(state="idle", job=None, item=f"slot {slot}")

        lib = self.hass.data[DOMAIN]["library"]
        await lib.remember_slot(
            self.address,
            slot,
            {
                "name": name or action.get("name") or _describe(action),
                "thumb": frame_to_b64(frames[0]),
                "w": self.width,
                "h": self.height,
                "frames": len(frames),
                "bytes": result.get("bytes"),
            },
        )
        return result

    async def delete_slot(self, slot: int) -> None:
        await self.driver.delete_slot(slot)
        await self.hass.data[DOMAIN]["library"].remember_slot(self.address, slot, None)

    async def turn_off(self, *, origin: str = "manual") -> int:
        self.forget()
        await self.stop()
        self.job_serial += 1
        await self.driver.set_power(False)
        self.showing = "off"
        self._changed(state="idle", job=None, origin=origin, item="off", error=None)
        return self.job_serial

    async def turn_on(self) -> None:
        await self.driver.set_power(True)
        if self.showing == "off":
            self.showing = None
        self._changed()
        if self.board is not None and self.board.enabled:
            # The board only paused while the device was off: show it again.
            await self.board.refresh(force=True)

    async def set_brightness(self, brightness: int) -> None:
        """Panels dim by themselves; other devices get the picture again (the driver knows)."""
        await self.driver.set_brightness(brightness)
        self._changed()

    async def set_orientation(self, value: int) -> None:
        """Quarter turns clockwise. The device turns by itself when it can, else every frame is turned.

        A quarter turn of a device that isn't square changes the canvas (128x16 becomes
        16x128): the last picture or job then starts again, drawn for the new size.
        """
        value = int(value)
        if value not in self.orientations():
            raise ValueError("orientation is 0, 90, 180 or 270 degrees")
        native = self._native_turn(value)
        if self.has(CAP_ORIENTATION):
            await self.driver.set_orientation(value if native else 0)
        changed = value != self.orientation
        was_native = self._native_turn(self.orientation)
        self.orientation = value
        if self.on_settings is not None:
            self.on_settings(orientation=value)
        if self.apply_size():
            self._push(force=True)
            await self._redraw()
            return
        self._push(force=True)
        if changed and not (native and was_native):
            await self._repaint()

    async def _redraw(self) -> None:
        """The canvas changed size: start the last picture or job again, else go dark."""
        redo, running, showing = self._redo, self.running, self.showing
        await self.stop()
        if redo is not None and (running or showing in ("picture", "color")):
            serial = self.job_serial
            try:
                await redo()
            finally:
                # The same job, redrawn: the scheduler keeps it as its own.
                self.job_serial = serial
        elif showing == "picture":
            await self.send(self.last_frame, force=True)

    async def set_mirror(self, on: bool) -> None:
        """Swap left and right in every picture, for a device seen from behind."""
        on = bool(on)
        if on == self.mirror:
            return
        self.mirror = on
        if self.on_settings is not None:
            self.on_settings(mirror=on)
        self._push(force=True)
        await self._repaint()

    async def _repaint(self) -> None:
        """Show the current picture again, turned the new way. A running job's next frame does that."""
        if not self.running and self.showing == "picture":
            await self.send(self.last_frame, force=True)

    async def timer(self, action: str) -> None:
        self.driver.require("timer", "run a stopwatch")
        await self.stop()
        await self.driver.timer(action)
        self.showing = "native"
        self._changed(item=f"stopwatch {action}")

    async def fill(self, rgb: tuple[int, int, int], *, origin: str = "manual") -> int:
        """The whole device in one colour (the light entity's colour)."""
        self.forget()
        frame = Canvas(self.width, self.height, rgb).to_bytes()
        self._redo = lambda: self.fill(rgb, origin=origin)
        await self.stop()
        self.job_serial += 1
        if self.has(CAP_SOLID):
            await self.driver.solid(rgb)
            self.last_frame = frame
            self.showing = "color"
        else:
            await self.send(frame, force=True)
        self._changed(state="idle", job=None, origin=origin, item="colour", error=None)
        return self.job_serial

    async def show_frames(
        self, frames: list[bytes], durations: list[int], w: int, h: int, *, job: str = "frames", name: str | None = None
    ) -> int:
        """Raw frames from the page or a service (fitted to the panel)."""
        fitted = [fit_frame(f, w, h, self.width, self.height) for f in frames]
        if len(fitted) == 1:
            action = {"type": "picture", "frame": frame_to_b64(fitted[0]), "w": self.width, "h": self.height}
        else:
            action = {
                "type": "animation",
                "frames": [frame_to_b64(f) for f in fitted],
                "durations": durations,
                "loops": 0,
                "w": self.width,
                "h": self.height,
            }
        return await self.play(action, job=job, name=name)

    async def speed_test(self, frames: int = 20) -> dict[str, Any]:
        """Stream busy full-screen frames back to back and report the timing."""
        from .effects import make_effect  # noqa: PLC0415

        await self.stop()
        effect = make_effect(next(iter(_test_effects())), {}, self.width, self.height, seed=3)
        durations: list[float] = []
        self._changed(state="testing", job="speed test", origin="manual", item=None)
        try:
            for n in range(frames):
                frame = effect.render(n * 0.2).to_bytes()
                t0 = monotonic()
                await self.send(frame, force=True)
                durations.append(monotonic() - t0)
        except Exception as err:
            self._changed(error=f"speed test: {err}")
            raise
        finally:
            self._changed(state="idle", job=None)
        avg = sum(durations) / len(durations)
        return {
            "frames": len(durations),
            "avg_s": round(avg, 3),
            "min_s": round(min(durations), 3),
            "max_s": round(max(durations), 3),
            "fps": round(1 / avg, 1) if avg else None,
            "via": self.driver.facts().get("source"),
            "mtu": self.driver.facts().get("mtu"),
        }

    async def identify(self) -> None:
        """Blink the device, then put back what it showed."""
        await self.stop()
        await self.driver.identify()
        if self.showing == "picture":
            await self.send(self.last_frame, force=True)


def _scanner_names(hass: HomeAssistant) -> dict[str, str]:
    try:
        from homeassistant.components import bluetooth  # noqa: PLC0415

        scanners = bluetooth.async_current_scanners(hass)
    except Exception:  # noqa: BLE001 - no Bluetooth (or tests)
        return {}
    out = {}
    for scanner in scanners:
        name = re.sub(r"\s*\([0-9A-Fa-f:]{17}\)$", "", getattr(scanner, "name", "") or "")
        if name:
            out[str(scanner.source).upper()] = name
    return out


def named_facts(hass: HomeAssistant, facts: dict[str, Any]) -> dict[str, Any]:
    """Add "via": the adapter or proxy name for the link (and for each joined screen)."""
    names: dict[str, str] | None = None

    def via(source: Any) -> str | None:
        nonlocal names
        if not source:
            return None
        if names is None:
            names = _scanner_names(hass)
        return names.get(str(source).upper(), str(source))

    members = facts.get("members")
    if members:
        members = [{**m, "via": via(m.get("source"))} for m in members]
        vias = list(dict.fromkeys(v for v in (m["via"] for m in members) if v))
        return {**facts, "members": members, "via": ", ".join(vias) or None}
    return {**facts, "via": via(facts.get("source"))}


def device_facts(driver: Driver) -> dict[str, Any]:
    """What the page needs to know about the kind of device."""
    fam = driver.FAMILY
    out = {
        "family": fam.id,
        "family_name": fam.name,
        "kind": fam.kind,
        "app": fam.app,
        "model": driver.model,
        "caps": sorted(driver.CAPS),
        "frame_seconds": driver.FRAME_SECONDS,
    }
    if hasattr(driver, "MAX_SLOT"):
        out["max_slot"] = driver.MAX_SLOT
    if hasattr(driver, "CLOCK_STYLES"):
        out["clock_styles"] = driver.CLOCK_STYLES
    if hasattr(driver, "SCENES"):
        out["scenes"] = driver.SCENES
        out["scene_names"] = {str(k): v for k, v in getattr(driver, "SCENE_NAMES", {}).items()}
    return out


def _test_effects() -> list[str]:
    from .effects import EFFECTS  # noqa: PLC0415

    preferred = [e for e in ("plasma", "rainbow", "fire") if e in EFFECTS]
    return preferred or list(EFFECTS)


def _job_name(action: dict[str, Any]) -> str:
    t = action.get("type")
    if t == "effect":
        return f"effect {action.get('effect')}"
    if t == "gallery":
        return f"picture {action.get('id')}"
    if t == "slot":
        return f"slot {action.get('slot')}"
    if t == "scene":
        return f"scene {action.get('scene')}"
    if t == "music":
        return "music mode"
    if t == "nowplaying":
        return "now playing"
    if t == "native_clock":
        return "panel clock"
    return str(t)


def _describe(action: dict[str, Any]) -> str:
    kind = action.get("type", "")
    detail = action.get("effect") or action.get("id") or action.get("text") or ""
    return f"{kind} {detail}".strip()[:60]
