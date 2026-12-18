"""Bluetooth link to one iPixel Color panel, through Home Assistant's Bluetooth stack.

Works with local adapters and ESPHome Bluetooth proxies. One lock serialises
everything; an upload holds it for all of its windows.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from typing import Any

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from . import ipixel_proto as proto
from .base import DriverError, link_source

_LOGGER = logging.getLogger(__name__)

CONNECT_ATTEMPTS = 3
REPLY_TIMEOUT = 5.0
KEEPALIVE_S = 90
CLOCK_SYNC_S = 6 * 3600  # the panel shows its link icon on a time command: keep them rare
# Bytes per second we can count on over a slow proxy, to size ack timeouts.
SLOW_BYTES_PER_S = 2500
# Live frames in flight: frame N+1 is written while the panel still confirms frame N.
# Tested 2026-12-18: clean picture, 5.5 -> 7.7 fps direct; hides the proxy's Wi-Fi round trip.
# Some screens cannot take it (Action's LED fun screen, 64x16): they answer a frame that
# arrived during the previous one with status 0 ("not complete") and flash their own
# "LED" text instead. The first such answer turns pipelining off for that panel.
PIPELINE_DEPTH = 2
STALE_S = 1.5  # a confirmation later than this belongs to an upload that was cut off


class PanelLinkError(DriverError):
    """The panel could not be reached or did not confirm a command."""


class PanelLink:
    """Connection, commands and last known facts of one panel."""

    def __init__(self, hass: HomeAssistant, address: str, name: str) -> None:
        self.hass = hass
        self.address = address.upper()
        self.name = name
        self.lock = asyncio.Lock()
        self._client: BleakClientWithServiceCache | None = None
        self._ble_device: BLEDevice | None = bluetooth.async_ble_device_from_address(
            hass, self.address, connectable=True
        )
        self._acks: deque[asyncio.Future[int]] = deque()  # oldest first
        self._info_waiter: asyncio.Future[proto.DeviceInfo] | None = None
        self._listeners: set[Callable[[], None]] = set()
        self._unsubs: list[CALLBACK_TYPE] = []
        self._keepalive_task: asyncio.Task | None = None
        self.info: proto.DeviceInfo | None = None
        self.available = self._ble_device is not None
        self.rssi: int | None = None
        self.mtu: int | None = None
        self.source: str | None = None
        self.connects = 0
        self._active_at = 0.0  # monotonic time of the last write
        self._clock_at: float | None = None  # monotonic time of the last clock sync
        self.uploads = 0
        self.pipeline = PIPELINE_DEPTH
        self._single: set[asyncio.Future[int]] = set()  # pipelined one-window frames awaiting their answer
        # What the panel answered, to tell a healthy stream from one it quietly drops.
        self.answers: dict[str, int] = {}
        self.odd: deque[str] = deque(maxlen=8)  # recent messages we do not understand
        self.last_error: str | None = None
        self.last_seen: str | None = None
        # What we last told the panel (it cannot be asked).
        self.power: bool | None = None

    # ----------------------------------------------------------------- set-up
    @callback
    def start(self) -> None:
        self._unsubs.append(
            bluetooth.async_register_callback(
                self.hass,
                self._advertisement,
                bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=True),
                bluetooth.BluetoothScanningMode.PASSIVE,
            )
        )
        self._unsubs.append(
            bluetooth.async_track_unavailable(self.hass, self._gone, self.address, connectable=True)
        )
        self._keepalive_task = self.hass.async_create_background_task(
            self._keepalive(), name=f"pixel_studio keepalive {self.address}"
        )

    async def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._keepalive_task:
            self._keepalive_task.cancel()
            self._keepalive_task = None
        async with self.lock:
            await self._disconnect()

    @callback
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(cb)
        return lambda: self._listeners.discard(cb)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    @callback
    def _advertisement(self, info: bluetooth.BluetoothServiceInfoBleak, _change: Any) -> None:
        self._ble_device = info.device
        self.rssi = info.rssi
        self.last_seen = dt_util.utcnow().isoformat()
        if not self.available:
            self.available = True
            self._notify()

    @callback
    def _gone(self, _info: Any) -> None:
        if self.connected:
            return  # a connected panel stops advertising; that is fine
        self.available = False
        self._notify()

    @property
    def connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    @property
    def chunk(self) -> int:
        """Bytes per GATT write: the whole MTU when we know it."""
        if self.mtu and self.mtu > 23:
            return min(self.mtu - 3, 509)
        return 20

    # ------------------------------------------------------------- connection
    def _device(self) -> BLEDevice:
        device = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)
        if device is not None:
            self._ble_device = device
        if self._ble_device is None:
            raise PanelLinkError(f"Panel {self.address} is not in range of any Bluetooth adapter or proxy")
        return self._ble_device

    async def _connect(self) -> None:
        last: Exception | None = None
        for attempt in range(1, CONNECT_ATTEMPTS + 1):
            try:
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    self._device(),
                    self.name,
                    disconnected_callback=self._disconnected,
                    ble_device_callback=self._device,
                    max_attempts=2,
                )
            except (BleakError, TimeoutError) as err:
                last = err
                _LOGGER.debug("Connect %s attempt %d failed: %s", self.address, attempt, err)
                await asyncio.sleep(1.5 * attempt)
                continue
            try:
                await client.start_notify(proto.NOTIFY_UUID, self._received)
            except (BleakError, TimeoutError) as err:
                last = err
                await self._close(client)
                await asyncio.sleep(1.5 * attempt)
                continue
            self._client = client
            self.connects += 1
            self._clock_at = None
            self.source = link_source(client)
            self.mtu = await _mtu(client)
            self.last_error = None
            _LOGGER.debug("Connected to %s via %s, MTU %s", self.address, self.source, self.mtu)
            self._notify()
            return
        self.last_error = f"connect failed: {last}"
        self._notify()
        raise PanelLinkError(f"Could not connect to panel {self.address}: {last}") from last

    async def _close(self, client: BleakClientWithServiceCache) -> None:
        try:
            async with asyncio.timeout(10):
                await client.disconnect()
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug("Disconnect %s: %s", self.address, err)

    async def _disconnect(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await self._close(client)

    @callback
    def _disconnected(self, client: Any) -> None:
        if client is self._client or self._client is None:
            _LOGGER.debug("Panel %s disconnected", self.address)
            self._client = None
            self._fail_acks("the panel disconnected")
            if self._info_waiter is not None and not self._info_waiter.done():
                self._info_waiter.set_exception(PanelLinkError("the panel disconnected"))
            self._notify()

    async def _ensure(self) -> None:
        if self.connected:
            return
        await self._connect()
        # Learn the size (first time) and set the panel's clock.
        try:
            await self._read_info()
        except PanelLinkError as err:
            _LOGGER.debug("No device info from %s: %s", self.address, err)

    # -------------------------------------------------------------- messages
    @callback
    def _received(self, _char: Any, data: bytearray) -> None:
        message = bytes(data)
        status = proto.is_ack(message)
        key = message[:4].hex() + (f":{status}" if status is not None else "")
        self.answers[key] = self.answers.get(key, 0) + 1
        if status is not None:
            while self._acks:
                fut = self._acks.popleft()
                single = fut in self._single
                self._single.discard(fut)
                if not fut.done():
                    fut.set_result(status)
                    if single and status != proto.ACK_COMPLETE and self.pipeline > 1:
                        _LOGGER.info(
                            "Panel %s dropped a frame sent while it was busy (status %s): no more pipelining",
                            self.address, status,
                        )
                        self.pipeline = 1
                    break
            return
        info = proto.parse_info(message)
        if info is not None:
            changed = info != self.info
            self.info = info
            if self._info_waiter is not None and not self._info_waiter.done():
                self._info_waiter.set_result(info)
            if changed:
                self._notify()
            return
        self.odd.append(f"{dt_util.utcnow().isoformat()} {message.hex(' ')}")
        _LOGGER.info("Panel %s says %s", self.address, message.hex(" "))

    async def _write(self, data: bytes) -> None:
        if self._client is None:
            raise PanelLinkError("the panel disconnected")
        self._active_at = asyncio.get_running_loop().time()
        step = self.chunk
        try:
            for pos in range(0, len(data), step):
                await self._client.write_gatt_char(proto.WRITE_UUID, data[pos : pos + step], response=False)
        except (BleakError, TimeoutError) as err:
            self.last_error = f"write failed: {err}"
            raise PanelLinkError(f"Sending to the panel failed: {err}") from err

    async def _read_info(self) -> proto.DeviceInfo:
        self._info_waiter = asyncio.get_running_loop().create_future()
        try:
            await self._write(proto.info_request(dt_util.now()))
            async with asyncio.timeout(REPLY_TIMEOUT):
                return await self._info_waiter
        except TimeoutError as err:
            raise PanelLinkError("The panel did not say what it is") from err
        finally:
            self._info_waiter = None

    def _fail_acks(self, reason: str) -> None:
        self._single.clear()
        while self._acks:
            fut = self._acks.popleft()
            if not fut.done():
                fut.set_exception(PanelLinkError(reason))
                fut.exception()  # mark retrieved: nobody may be waiting for it

    async def _await_ack(self, fut: asyncio.Future[int], size: int) -> None:
        try:
            async with asyncio.timeout(5.0 + size / SLOW_BYTES_PER_S):
                await fut
        except TimeoutError as err:
            self.last_error = "no acknowledgement for an upload"
            self._fail_acks("an earlier upload was not confirmed")
            raise PanelLinkError("The panel did not confirm the upload") from err

    async def _drain(self, keep: int = 0, *, strict: bool = False) -> None:
        """Wait until at most `keep` uploads are still unconfirmed.

        strict (a live stream's own frames): a missing confirmation is an error.
        Otherwise a confirmation that does not come within STALE_S (an upload cut off
        by a new job) is forgotten, as before pipelining: it must not block what follows.
        """
        while len(self._acks) > keep:
            if strict:
                await self._await_ack(self._acks[0], 2000)
                continue
            try:
                async with asyncio.timeout(STALE_S):
                    await self._acks[0]
            except TimeoutError:
                _LOGGER.debug("Forgetting %d unconfirmed upload(s) on %s", len(self._acks), self.address)
                self._fail_acks("forgotten")
                return
            except PanelLinkError:
                pass
            if self._acks and self._acks[0].done():
                self._single.discard(self._acks.popleft())

    async def _send_window(self, window: bytes) -> asyncio.Future[int]:
        """Write one upload window and queue its confirmation; a cut-off write is never confirmed."""
        fut: asyncio.Future[int] = asyncio.get_running_loop().create_future()
        self._acks.append(fut)
        try:
            await self._write(window)
        except BaseException:
            if fut in self._acks:
                self._acks.remove(fut)
            fut.cancel()
            raise
        return fut

    async def _upload(self, data: bytes, *, gif: bool, slot: int, wait: bool = True) -> None:
        windows = proto.upload_windows(data, gif=gif, slot=slot)
        if not wait and len(windows) == 1:
            # Pipelined live frame: at most `pipeline` in flight, do not wait for this one.
            await self._drain(self.pipeline - 1, strict=True)
            self._single.add(await self._send_window(windows[0]))
            self.uploads += 1
            return
        await self._drain()
        for window in windows:
            fut = await self._send_window(window)
            await self._await_ack(fut, len(window))
        self.uploads += 1

    # ---------------------------------------------------------- public API
    async def ensure_info(self) -> proto.DeviceInfo | None:
        async with self.lock:
            await self._ensure()
        return self.info

    async def send_picture(self, png: bytes, *, pipelined: bool = False) -> None:
        """Show one picture now (PNG or JPEG), not stored.

        pipelined: return once it is written (a live stream); its confirmation is checked
        before the next upload. Otherwise wait until the panel confirms it.
        """
        async with self.lock:
            await self._ensure()
            await self._upload(png, gif=False, slot=0, wait=not pipelined)

    async def flush(self) -> None:
        """Wait for every pipelined frame to be confirmed."""
        async with self.lock:
            if self.connected:
                await self._drain()

    async def send_gif(self, gif: bytes, slot: int = 0) -> None:
        """Play a GIF now (slot 0) or store it in a slot and play it."""
        async with self.lock:
            await self._ensure()
            await self._upload(gif, gif=True, slot=slot)

    async def reconnect(self) -> None:
        """Drop the connection; the next command connects again."""
        async with self.lock:
            await self._disconnect()
        self._notify()

    async def command(self, message: bytes) -> None:
        """A short command that the panel does not acknowledge."""
        async with self.lock:
            await self._ensure()
            await self._drain()
            await self._write(message)
            # The panel needs a moment before the next command.
            await asyncio.sleep(0.05)

    async def set_power(self, on: bool) -> None:
        await self.command(proto.power(on))
        self.power = on
        self._notify()

    async def _keepalive(self) -> None:
        """Check the link now and then (and keep the panel's clock right)."""
        await asyncio.sleep(10)
        while True:
            now = asyncio.get_running_loop().time()
            busy = self.lock.locked() or now - self._active_at < KEEPALIVE_S
            clock_due = self._clock_at is None or now - self._clock_at > CLOCK_SYNC_S
            # Frames flowing prove the link; only sync the clock now and then (it flashes the icon).
            if self.available and not busy and (clock_due or not self.connected):
                try:
                    async with self.lock:
                        await self._ensure()
                        if self._clock_at is None or now - self._clock_at > CLOCK_SYNC_S:
                            await self._write(proto.set_time(dt_util.now()))
                            self._clock_at = asyncio.get_running_loop().time()
                except PanelLinkError as err:
                    _LOGGER.debug("Keepalive %s: %s", self.address, err)
            await asyncio.sleep(KEEPALIVE_S)

    def diagnostics(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "available": self.available,
            "connected": self.connected,
            "source": self.source,
            "mtu": self.mtu,
            "rssi": self.rssi,
            "connects": self.connects,
            "uploads": self.uploads,
            "last_error": self.last_error,
            "last_seen": self.last_seen,
            "info": self.info.__dict__ if self.info else None,
            "pipeline": self.pipeline,
            "answers": dict(self.answers),
            "odd": list(self.odd),
        }




async def _mtu(client: Any) -> int | None:
    """The negotiated MTU; BlueZ only learns it after an explicit acquire."""
    target = client
    for _ in range(3):
        acquire = getattr(target, "_acquire_mtu", None)
        if callable(acquire) and getattr(target, "_mtu_size", None) is None:
            try:
                async with asyncio.timeout(5):
                    await acquire()
            except Exception as err:  # noqa: BLE001 - best effort
                _LOGGER.debug("MTU acquire: %s", err)
            break
        target = getattr(target, "_backend", None)
        if target is None:
            break
    try:
        mtu = client.mtu_size
    except (AttributeError, NotImplementedError, BleakError):
        return None
    return mtu if isinstance(mtu, int) else None
