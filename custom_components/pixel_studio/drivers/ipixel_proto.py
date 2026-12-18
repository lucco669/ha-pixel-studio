"""The iPixel Color Bluetooth protocol (LED_BLE_* pixel panels).

Protocol facts from pypixelcolor by lucagoc (MIT licence),
https://github.com/lucagoc/pypixelcolor, re-implemented here.

Every command is one message written to characteristic fa02 (in chunks of at
most MTU - 3 bytes). Most messages start with their own length as a 16-bit
little-endian number. The panel answers on fa03: ``05 00 <cmd> <x> <status>``
acknowledges an upload window (status 0/1 = window taken, 3 = all done).
"""

from __future__ import annotations

import binascii
from dataclasses import dataclass
from datetime import datetime

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

# Upload windows: the panel acknowledges each window of at most 12 KiB.
WINDOW_BYTES = 12 * 1024

# Device type byte → (width, height).
SIZES: dict[int, tuple[int, int]] = {
    128: (64, 64),
    129: (32, 32),
    130: (32, 16),
    131: (64, 16),
    132: (96, 16),
    133: (64, 20),
    134: (128, 32),
    135: (144, 16),
    136: (192, 16),
    137: (48, 24),
    138: (64, 32),
    139: (96, 32),
    140: (128, 32),
    141: (96, 32),
    142: (160, 32),
    143: (192, 32),
    144: (256, 32),
    145: (320, 32),
    146: (384, 32),
    147: (448, 32),
}


@dataclass(frozen=True)
class DeviceInfo:
    device_type: int
    width: int
    height: int
    password: int
    raw: str

    @property
    def model(self) -> str:
        return f"{self.width}x{self.height} (type {self.device_type})"


# The screens advertise manufacturer data under company id 0x5254 ("RT"); its last
# byte is the same device type as in the info answer (seen on 64x16 screens: ...0083).
ADVERT_COMPANY = 0x5254


def size_from_advert(manufacturer_data: dict[int, bytes] | None) -> tuple[int, int] | None:
    data = (manufacturer_data or {}).get(ADVERT_COMPANY)
    return SIZES.get(data[-1]) if data else None


def info_request(now: datetime | None = None) -> bytes:
    """Ask for the device type; also sets the panel's clock."""
    now = now or datetime.now()
    return bytes([8, 0, 1, 0x80, now.hour, now.minute, now.second, 0])


def parse_info(data: bytes) -> DeviceInfo | None:
    if len(data) < 5 or data[2] != 1 or data[3] != 0x80:
        return None
    size = SIZES.get(data[4])
    if size is None:
        return None
    return DeviceInfo(
        device_type=data[4],
        width=size[0],
        height=size[1],
        password=data[10] if len(data) > 10 else 255,
        raw=data.hex(),
    )


ACK_COMPLETE = 3  # the whole upload arrived


def is_ack(data: bytes) -> int | None:
    """Status of an upload acknowledgement (0/1 window taken, 3 complete), else None."""
    if len(data) >= 5 and data[0] == 0x05:
        return data[4]
    return None


def set_time(now: datetime | None = None) -> bytes:
    return info_request(now)


def brightness(level: int) -> bytes:
    return bytes([5, 0, 4, 0x80, max(0, min(100, int(level)))])


def power(on: bool) -> bytes:
    return bytes([5, 0, 7, 1, 1 if on else 0])


def orientation(value: int) -> bytes:
    return bytes([5, 0, 6, 0x80, int(value) & 3])


def clear() -> bytes:
    return bytes([4, 0, 3, 0x80])


def clock_mode(style: int, *, show_date: bool = True, format_24: bool = True, now: datetime | None = None) -> bytes:
    now = now or datetime.now()
    return bytes(
        [
            11, 0, 6, 1,
            max(0, min(8, int(style))), 1 if format_24 else 0, 1 if show_date else 0,
            now.year % 100, now.month, now.day, now.weekday() + 1,
        ]
    )


def scoreboard(p1: int, p2: int) -> bytes:
    return bytes([8, 0, 10, 0x80, max(0, min(99, int(p1))), 0, max(0, min(99, int(p2))), 0])


TIMER_ACTIONS = {"stop": 0, "start": 1, "pause": 2}


def timer(action: str) -> bytes:
    return bytes([5, 0, 9, 0x80, TIMER_ACTIONS[action]])


def show_slot(slot: int) -> bytes:
    return bytes([7, 0, 8, 0x80, 1, 0, int(slot) & 0xFF])


def delete_slot(slot: int) -> bytes:
    return bytes([7, 0, 2, 1, 1, 0, int(slot) & 0xFF])


def upload_windows(data: bytes, *, gif: bool, slot: int = 0) -> list[bytes]:
    """A PNG/JPEG picture or a GIF animation as acknowledged windows.

    slot 0 shows it now without storing it; 1..N stores it in that slot (and shows it).
    """
    size = len(data).to_bytes(4, "little")
    crc = (binascii.crc32(data) & 0xFFFFFFFF).to_bytes(4, "little")
    kind, tail = (0x03, 0x02) if gif else (0x02, 0x00)
    out: list[bytes] = []
    for index, pos in enumerate(range(0, len(data), WINDOW_BYTES)):
        chunk = data[pos : pos + WINDOW_BYTES]
        body = bytes([kind, 0x00, 0x00 if index == 0 else 0x02]) + size + crc + bytes([tail, slot & 0xFF]) + chunk
        out.append((len(body) + 2).to_bytes(2, "little") + body)
    return out
