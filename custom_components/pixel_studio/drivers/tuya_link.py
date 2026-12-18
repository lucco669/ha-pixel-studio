"""Wi-Fi link to one Tuya device over its local protocol (TCP 6668).

One connection stays open while the entry runs: the device pushes every data
point change, a heartbeat keeps the socket alive, and a lost link reconnects with
a growing pause. Writes are serialised; a write can wait for the device to report
the data point back, which is how we pace fast picture streams.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from . import tuya_proto as proto
from .base import DriverError

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT = 6.0
HEARTBEAT_S = 10.0
# No frame at all for this long: the socket is dead even if TCP has not noticed.
SILENCE_S = 3 * HEARTBEAT_S
ECHO_TIMEOUT = 1.0
WAIT_FOR_LINK_S = 8.0
RETRY_S = (2, 5, 10, 30, 60)


class TuyaLinkError(DriverError):
    """The device could not be reached or refused a command."""


class TuyaLink:
    """Connection, writes and last known data points of one Tuya device."""

    def __init__(self, hass: HomeAssistant, host: str, dev_id: str, local_key: str, version: str, name: str) -> None:
        self.hass = hass
        self.host = host
        self.dev_id = dev_id
        self.local_key = local_key
        self.version = version
        self.name = name
        self.dps: dict[str, Any] = {}
        self.connected = False
        self.connects = 0
        self.last_error: str | None = None
        self.last_seen: str | None = None
        self.writes = 0
        self.echo_misses = 0
        self._codec: proto.Codec | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._up = asyncio.Event()
        self._wake = asyncio.Event()
        self._stopping = False
        # (data point, value it must report or None for any, future)
        self._waiters: list[tuple[str, Any, asyncio.Future[Any]]] = []
        self._listeners: set[Callable[[], None]] = set()

    # ----------------------------------------------------------------- set-up
    @callback
    def start(self) -> None:
        self._stopping = False
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_background_task(self._run(), name=f"pixel_studio tuya {self.host}")

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None
        self._close()

    @callback
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(cb)
        return lambda: self._listeners.discard(cb)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    @property
    def available(self) -> bool:
        return self.connected

    def diagnostics(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "protocol": self.version,
            "connected": self.connected,
            "connects": self.connects,
            "writes": self.writes,
            "echo_misses": self.echo_misses,
            "last_error": self.last_error,
            "last_seen": self.last_seen,
            "dps": {k: v for k, v in self.dps.items()},
        }

    # ------------------------------------------------------------ connection
    async def _run(self) -> None:
        failures = 0
        while not self._stopping:
            try:
                reader = await self._connect()
                failures = 0
                await self._read_loop(reader)
            except asyncio.CancelledError:
                raise
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, proto.ProtocolError, ValueError) as err:
                self.last_error = f"{type(err).__name__}: {err}" if str(err) else type(err).__name__
                _LOGGER.debug("%s (%s): link lost: %s", self.name, self.host, self.last_error)
            except Exception as err:  # noqa: BLE001 (a bug must not end the reconnect loop)
                self.last_error = f"{type(err).__name__}: {err}"
                _LOGGER.exception("%s (%s): unexpected error on the link", self.name, self.host)
            finally:
                was = self.connected
                self._close()
                if was:
                    self._notify()
            if self._stopping:
                break
            pause = RETRY_S[min(failures, len(RETRY_S) - 1)]
            failures += 1
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), pause)
            except asyncio.TimeoutError:
                pass

    async def _connect(self) -> asyncio.StreamReader:
        codec = proto.Codec(self.local_key, self.version)
        reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, proto.PORT), CONNECT_TIMEOUT)
        self._writer = writer
        if codec.needs_session:
            writer.write(codec.session_start())
            await writer.drain()
            reply = await asyncio.wait_for(self._read_frame(reader, codec), CONNECT_TIMEOUT)
            writer.write(codec.session_finish(reply))
            await writer.drain()
        self._codec = codec
        writer.write(codec.query(self.dev_id))
        await writer.drain()
        # The status answer proves the key; until then we are not connected.
        while True:
            frame = await asyncio.wait_for(self._read_frame(reader, codec), CONNECT_TIMEOUT)
            if self._take(frame):
                break
        self.connected = True
        self.connects += 1
        self.last_error = None
        self._up.set()
        self._notify()
        _LOGGER.debug("%s (%s): connected, protocol %s", self.name, self.host, self.version)
        return reader

    async def _read_loop(self, reader: asyncio.StreamReader) -> None:
        assert self._codec is not None
        quiet = 0.0
        while not self._stopping:
            try:
                frame = await asyncio.wait_for(self._read_frame(reader, self._codec), HEARTBEAT_S)
            except asyncio.TimeoutError:
                quiet += HEARTBEAT_S
                if quiet >= SILENCE_S:
                    raise
                await self._write(self._codec.heartbeat(self.dev_id))
                continue
            quiet = 0.0
            self._take(frame)

    @staticmethod
    async def _read_frame(reader: asyncio.StreamReader, codec: proto.Codec) -> proto.Frame:
        window = await reader.readexactly(4)
        while window not in (proto.PREFIX_55AA_BIN, proto.PREFIX_6699_BIN):
            window = window[1:] + await reader.readexactly(1)
        rest = await reader.readexactly(codec.header_length(window))
        body = await reader.readexactly(codec.body_length(window, rest))
        return codec.unpack(window + rest + body)

    def _take(self, frame: proto.Frame) -> bool:
        """Merge reported data points. True when the frame carried any."""
        self.last_seen = dt_util.utcnow().isoformat()
        dps = proto.parse_dps(frame.payload)
        if not dps:
            return False
        changed = any(self.dps.get(k) != v for k, v in dps.items())
        self.dps.update(dps)
        for key, want, fut in list(self._waiters):
            if key in dps and not fut.done() and (want is None or dps[key] == want):
                fut.set_result(dps[key])
        if changed and self.connected:
            self._notify()
        return True

    def _close(self) -> None:
        self.connected = False
        self._up.clear()
        self._codec = None
        if self._writer:
            self._writer.close()
            self._writer = None
        for _key, _want, fut in self._waiters:
            if not fut.done():
                fut.set_exception(TuyaLinkError(f"{self.name}: link closed"))

    async def _write(self, data: bytes) -> None:
        if not self._writer:
            raise TuyaLinkError(f"{self.name} is not connected")
        self._writer.write(data)
        await self._writer.drain()

    async def wait_connected(self, timeout: float = WAIT_FOR_LINK_S) -> None:
        if self.connected:
            return
        self._wake.set()  # skip the retry pause
        try:
            await asyncio.wait_for(self._up.wait(), timeout)
        except asyncio.TimeoutError as err:
            raise TuyaLinkError(
                f"{self.name} at {self.host} does not answer" + (f" ({self.last_error})" if self.last_error else "")
            ) from err

    # --------------------------------------------------------------- commands
    async def set_dps(self, dps: dict[str, Any], *, echo: str | None = None, timeout: float = ECHO_TIMEOUT) -> bool:
        """Write data points. With echo, wait until the device reports that data point back
        with the value we wrote (a late report of an earlier write does not count).

        Returns False when the echo did not come in time: the device most likely dropped it.
        """
        await self.wait_connected()
        async with self._lock:
            assert self._codec is not None
            fut: asyncio.Future[Any] | None = None
            if echo:
                fut = asyncio.get_running_loop().create_future()
                self._waiters.append((echo, dps.get(echo), fut))
            try:
                await self._write(self._codec.control(self.dev_id, dps))
                self.writes += 1
                if fut is None:
                    return True
                try:
                    await asyncio.wait_for(fut, timeout)
                except asyncio.TimeoutError:
                    self.echo_misses += 1
                    return False
                return True
            except OSError as err:
                self._wake.set()
                raise TuyaLinkError(f"{self.name}: {err}") from err
            finally:
                if fut is not None:
                    self._waiters = [w for w in self._waiters if w[2] is not fut]

    async def request(self, dp_ids: list[int], timeout: float = 2.0) -> dict[str, Any]:
        """Ask the device to report data points it keeps quiet about (e.g. 51, 61)."""
        await self.wait_connected()
        loop = asyncio.get_running_loop()
        futs = [(str(i), loop.create_future()) for i in dp_ids]
        self._waiters.extend((k, None, f) for k, f in futs)
        try:
            async with self._lock:
                assert self._codec is not None
                await self._write(self._codec.update_dps(dp_ids))
            await asyncio.wait([f for _k, f in futs], timeout=timeout)
        finally:
            self._waiters = [w for w in self._waiters if all(w[2] is not f for _k, f in futs)]
        return {k: self.dps[k] for k, _f in futs if k in self.dps}


class _Announcements(asyncio.DatagramProtocol):
    def __init__(self, found: dict[str, dict[str, Any]]) -> None:
        self.found = found

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        info = proto.parse_announcement(data)
        if info:
            info.setdefault("ip", addr[0])
            self.found[str(info["gwId"])] = info


async def discover(seconds: float = 6.0) -> dict[str, dict[str, Any]]:
    """Find Tuya devices on the LAN (UDP 6666, 6667, 7000).

    Older devices announce every few seconds; newer ones (protocol 3.5) answer a
    broadcast request on 7000. Other Tuya integrations may listen on the same ports;
    we share them where the system allows it and skip a port otherwise.
    """
    loop = asyncio.get_running_loop()
    found: dict[str, dict[str, Any]] = {}
    transports = []
    reuse = hasattr(socket, "SO_REUSEPORT")
    for port in proto.DISCOVERY_PORTS:
        try:
            transport, _ = await loop.create_datagram_endpoint(
                lambda: _Announcements(found), local_addr=("0.0.0.0", port), reuse_port=reuse or None, allow_broadcast=True
            )
        except (OSError, ValueError) as err:
            _LOGGER.debug("Tuya discovery: cannot listen on UDP %s: %s", port, err)
            continue
        transports.append(transport)
    asker = None
    try:
        asker, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol, local_addr=("0.0.0.0", 0), allow_broadcast=True
        )
    except OSError as err:
        _LOGGER.debug("Tuya discovery: cannot broadcast: %s", err)
    try:
        if transports:
            request = proto.discovery_request(_own_ip())
            end = loop.time() + seconds
            while loop.time() < end:
                if asker is not None:
                    try:
                        asker.sendto(request, ("255.255.255.255", 7000))
                    except OSError as err:
                        _LOGGER.debug("Tuya discovery broadcast failed: %s", err)
                await asyncio.sleep(min(2.0, max(0.0, end - loop.time())))
    finally:
        for transport in transports:
            transport.close()
        if asker is not None:
            asker.close()
    return found


def _own_ip() -> str:
    """The address other hosts on the LAN reach us at (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe_sock:
        try:
            probe_sock.connect(("10.255.255.255", 1))
            return str(probe_sock.getsockname()[0])
        except OSError:
            return "0.0.0.0"


async def probe(host: str, dev_id: str, local_key: str, version: str, dp_ids: list[int] | None = None) -> dict[str, Any]:
    """Open a session once, read the status (and asked-for data points), close. For the config flow."""
    codec = proto.Codec(local_key, version)
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, proto.PORT), CONNECT_TIMEOUT)
    dps: dict[str, Any] = {}
    try:
        if codec.needs_session:
            writer.write(codec.session_start())
            await writer.drain()
            reply = await asyncio.wait_for(TuyaLink._read_frame(reader, codec), CONNECT_TIMEOUT)
            writer.write(codec.session_finish(reply))
        writer.write(codec.query(dev_id))
        if dp_ids:
            writer.write(codec.update_dps(dp_ids))
        await writer.drain()
        want = {str(i) for i in dp_ids or ()}
        got_status = False
        loop = asyncio.get_running_loop()
        end = loop.time() + CONNECT_TIMEOUT
        while loop.time() < end and (not got_status or not want <= dps.keys()):
            try:
                frame = await asyncio.wait_for(TuyaLink._read_frame(reader, codec), max(0.1, end - loop.time()))
            except asyncio.TimeoutError:
                break
            found = proto.parse_dps(frame.payload)
            if found:
                got_status = True
                dps.update(found)
        if not got_status:
            raise TuyaLinkError("the device answered but sent no status")
    finally:
        writer.close()
    return dps
