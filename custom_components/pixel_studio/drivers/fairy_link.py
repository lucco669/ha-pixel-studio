"""Bluetooth link to one Hello Fairy curtain, through Home Assistant's Bluetooth.

Works with local adapters and ESPHome Bluetooth proxies. Commands are
serialised with one lock; a picture upload holds it for the whole sequence.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from . import fairy_proto as proto
from .base import DriverError, link_source

_LOGGER = logging.getLogger(__name__)

ACK_TIMEOUT = 5.0
REPLY_TIMEOUT = 5.0
STATUS_POLL_S = 120
CONNECT_ATTEMPTS = 3


class CurtainLinkError(DriverError):
    """The curtain could not be reached or refused a command."""


class CurtainLink:
    """Connection, commands and last known state of one curtain."""

    def __init__(self, hass: HomeAssistant, address: str, name: str) -> None:
        self.hass = hass
        self.address = address.upper()
        self.name = name
        self.lock = asyncio.Lock()
        self._client: BleakClientWithServiceCache | None = None
        self._ble_device: BLEDevice | None = bluetooth.async_ble_device_from_address(
            hass, self.address, connectable=True
        )
        self._ack_waiters: dict[int, asyncio.Future[None]] = {}
        self._reply_waiters: dict[int, asyncio.Future[bytes]] = {}
        self._listeners: set[Callable[[], None]] = set()
        self._unsubs: list[CALLBACK_TYPE] = []
        self._poll_task: asyncio.Task | None = None
        self._picture_ready = False
        self.info: proto.DeviceInfo | None = None
        self.state: dict[str, Any] = {}
        self.available = self._ble_device is not None
        self.rssi: int | None = None
        self.mtu: int | None = None
        self.source: str | None = None
        self.connects = 0
        self.last_error: str | None = None
        self.last_seen: str | None = None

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
        self._poll_task = self.hass.async_create_background_task(
            self._poll(), name=f"pixel_studio fairy status {self.address}"
        )

    async def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._poll_task:
            self._poll_task.cancel()
            self._poll_task = None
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
    def _advertisement(self, info: bluetooth.BluetoothServiceInfoBleak, _change) -> None:
        self._ble_device = info.device
        self.rssi = info.rssi
        self.last_seen = dt_util.utcnow().isoformat()
        if not self.available:
            self.available = True
            self._notify()

    @callback
    def _gone(self, _info) -> None:
        if self.connected:
            return  # a connected curtain stops advertising; that is fine
        self.available = False
        self._notify()

    @property
    def connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    # ------------------------------------------------------------- connection
    def _device(self) -> BLEDevice:
        device = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)
        if device is not None:
            self._ble_device = device
        if self._ble_device is None:
            raise CurtainLinkError(
                f"Curtain {self.address} is not in range of any Bluetooth adapter or proxy"
            )
        return self._ble_device

    async def _connect(self, *, cached: bool = True) -> None:
        last: Exception | None = None
        for attempt in range(1, CONNECT_ATTEMPTS + 1):
            try:
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    self._device(),
                    self.name,
                    disconnected_callback=self._disconnected,
                    use_services_cache=cached,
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
            self._picture_ready = False
            self.connects += 1
            self.source = link_source(client)
            self.mtu = await _mtu(client)
            self.last_error = None
            _LOGGER.debug("Connected to %s via %s, MTU %s", self.address, self.source, self.mtu)
            return
        self.last_error = f"connect failed: {last}"
        raise CurtainLinkError(f"Could not connect to curtain {self.address}: {last}") from last

    async def _close(self, client: BleakClientWithServiceCache) -> None:
        try:
            async with asyncio.timeout(10):
                await client.disconnect()
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug("Disconnect %s: %s", self.address, err)

    async def _disconnect(self) -> None:
        client, self._client = self._client, None
        self._picture_ready = False
        if client is not None:
            await self._close(client)

    @callback
    def _disconnected(self, client) -> None:
        if client is self._client or self._client is None:
            _LOGGER.debug("Curtain %s disconnected", self.address)
            self._client = None
            self._picture_ready = False
            for fut in [*self._ack_waiters.values(), *self._reply_waiters.values()]:
                if not fut.done():
                    fut.set_exception(CurtainLinkError("the curtain disconnected"))
            self._notify()

    async def _ensure(self) -> BleakClientWithServiceCache:
        if not self.connected:
            await self._connect()
            # Learn what the curtain shows right now (first time and after drops).
            await self._write(proto.status_request())
        assert self._client is not None
        return self._client

    async def ready_for_pictures(self) -> None:
        """Make sure this link can carry the 242-byte pixel messages. Caller holds the lock."""
        await self._ensure()
        if self._picture_ready:
            return
        if self.info is None or not self.connected:
            await self._read_info()
        if self.info and not self.info.is_20x20_curtain:
            raise CurtainLinkError(
                f"This device reports {self.info.led_count} LEDs ({self.info.columns}x{self.info.rows}, "
                f"type {self.info.diy_type}); Pixel Studio supports the 20x20 curtain only"
            )
        if self.mtu is not None and self.mtu < proto.NEEDED_MTU:
            # A cached link may report the default MTU: reconnect without the cache once.
            _LOGGER.debug("MTU %s too small on %s, reconnecting uncached", self.mtu, self.address)
            assert self._client is not None
            try:
                await self._client.clear_cache()
            except (BleakError, AttributeError) as err:
                _LOGGER.debug("clear_cache: %s", err)
            await self._disconnect()
            await asyncio.sleep(1.5)
            await self._connect(cached=False)
            if self.mtu is not None and self.mtu < proto.NEEDED_MTU:
                raise CurtainLinkError(
                    f"The Bluetooth link to {self.address} only allows {self.mtu - 3}-byte messages; "
                    f"pictures need {proto.LARGEST_MESSAGE}. Use an ESPHome Bluetooth proxy or an "
                    "adapter that negotiates a larger MTU."
                )
        self._picture_ready = True

    # -------------------------------------------------------------- messages
    @callback
    def _received(self, _char, data: bytearray) -> None:
        message = bytes(data)
        acked = proto.is_ack(message)
        if acked is not None:
            fut = self._ack_waiters.pop(acked, None)
            if fut and not fut.done():
                fut.set_result(None)
            return
        if not proto.valid(message):
            _LOGGER.debug("Ignoring %s from %s", message.hex(" "), self.address)
            return
        fut = self._reply_waiters.pop(message[1], None)
        if fut and not fut.done():
            fut.set_result(message)
        status = proto.parse_status(message)
        if status is not None:
            self.state = {**status, "updated": dt_util.utcnow().isoformat()}
            self._notify()
            return
        info = proto.parse_info(message)
        if info is not None:
            self.info = info
            self._notify()

    async def _write(self, message: bytes) -> None:
        assert self._client is not None
        try:
            await self._client.write_gatt_char(proto.WRITE_UUID, message, response=False)
        except (BleakError, TimeoutError) as err:
            self.last_error = f"write failed: {err}"
            self._picture_ready = False
            raise CurtainLinkError(f"Sending to the curtain failed: {err}") from err

    async def _write_acked(self, message: bytes) -> None:
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._ack_waiters[message[1]] = fut
        try:
            await self._write(message)
            async with asyncio.timeout(ACK_TIMEOUT):
                await fut
        except TimeoutError as err:
            self.last_error = f"no reply to command {message[1]:02x}"
            raise CurtainLinkError("The curtain did not confirm the command") from err
        finally:
            self._ack_waiters.pop(message[1], None)

    async def _ask(self, message: bytes) -> bytes:
        fut: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
        self._reply_waiters[message[1]] = fut
        try:
            await self._write(message)
            async with asyncio.timeout(REPLY_TIMEOUT):
                return await fut
        except TimeoutError as err:
            raise CurtainLinkError(f"The curtain did not answer command {message[1]:02x}") from err
        finally:
            self._reply_waiters.pop(message[1], None)

    async def _read_info(self) -> None:
        reply = await self._ask(proto.info_request())
        self.info = proto.parse_info(reply)

    # ---------------------------------------------------------- public API
    @asynccontextmanager
    async def session(self, *, pictures: bool = False) -> AsyncIterator[CurtainLink]:
        """Hold the link for a sequence of writes (``send`` inside)."""
        async with self.lock:
            if pictures:
                await self.ready_for_pictures()
            else:
                await self._ensure()
            try:
                yield self
            except CurtainLinkError:
                self._picture_ready = False
                raise

    async def send(self, message: bytes) -> None:
        """Write inside a ``session``."""
        if not self.connected:
            raise CurtainLinkError("the curtain disconnected")
        await self._write(message)

    async def ensure_on(self) -> None:
        """Inside a ``session``: switch on if the curtain is known to be off."""
        if self.state.get("power") is False:
            await self._write_acked(proto.power(True))
            self.state["power"] = True
            await asyncio.sleep(0.1)

    async def set_power(self, on: bool) -> None:
        async with self.session():
            await self._write_acked(proto.power(on))
        self.state["power"] = on
        self._notify()

    async def set_color(self, hue: float, saturation: float, brightness: float) -> None:
        async with self.session():
            await self.ensure_on()
            await self._write_acked(proto.solid_color(hue, saturation, brightness))
        self.state.update(power=True, mode=proto.MODE_COLOR, hue=round(hue), saturation=saturation, brightness=brightness)
        self.state.pop("scene", None)
        self._notify()

    async def set_scene(self, number: int, brightness: int, speed: int | None = None) -> None:
        async with self.session():
            await self.ensure_on()
            await self._write_acked(proto.scene(number, brightness))
            if speed is not None:
                await self._write(proto.scene_speed(speed))
        self.state.update(power=True, mode=proto.MODE_SCENE, scene=number, brightness=brightness)
        self._notify()

    async def set_music(self, **options: Any) -> None:
        async with self.session():
            await self.ensure_on()
            await self._write(proto.music(**options))
        self.state.update(power=True, mode=proto.MODE_MUSIC)
        self._notify()

    async def refresh(self) -> dict[str, Any]:
        async with self.session():
            reply = await self._ask(proto.status_request())
        return proto.parse_status(reply) or {}

    async def _poll(self) -> None:
        """Keep the known state fresh (the remote and the app change it too)."""
        await asyncio.sleep(5)
        while True:
            if self.available and not self.lock.locked():
                try:
                    async with self.lock:
                        await self._ensure()
                        await self._write(proto.status_request())
                except CurtainLinkError as err:
                    _LOGGER.debug("Status poll %s: %s", self.address, err)
            await asyncio.sleep(STATUS_POLL_S)

    def diagnostics(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "available": self.available,
            "connected": self.connected,
            "source": self.source,
            "mtu": self.mtu,
            "rssi": self.rssi,
            "connects": self.connects,
            "last_error": self.last_error,
            "last_seen": self.last_seen,
            "info": self.info.__dict__ if self.info else None,
            "state": self.state,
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
            except Exception as err:  # noqa: BLE001 - best effort, the size check decides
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
