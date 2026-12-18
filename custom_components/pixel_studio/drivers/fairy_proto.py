"""Hello Fairy curtain wire format: framing, commands and replies.

Own implementation, shared with Curtain Studio (same author, MIT).

Every message is ``AA <command> <length> <payload…> <checksum>``, where the
checksum is the low byte of the sum of all bytes before it.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

WIDTH = 20
HEIGHT = 20
PIXELS = WIDTH * HEIGHT
OFF = 254
WHITE = 255
MAX_HUE_BYTE = 180

# Native movement ids for the final D0 "show" packet (DIY type 3 curtains).
MOVEMENTS = {
    "still": 0, "up": 1, "down": 2, "left": 3, "right": 4, "blink": 5, "breathe": 6,
    "loop_up": 7, "loop_down": 8, "loop_left": 9, "loop_right": 10,
}

# Upload pacing (seconds). "safe" is the Hello Fairy app's own timing; "fast" was
# clean on a real curtain (2026-12-07); quicker ones let the curtain fall behind.
PROFILES: dict[str, dict[str, float]] = {
    "safe": {"init": 0.0165, "draw": 0.25, "packet": 0.30, "process": 1.20, "commit": 0.02, "show": 0.20},
    "fast": {"init": 0.0165, "draw": 0.12, "packet": 0.12, "process": 0.45, "commit": 0.02, "show": 0.06},
    "quick": {"init": 0.0125, "draw": 0.08, "packet": 0.08, "process": 0.30, "commit": 0.015, "show": 0.04},
}
DEFAULT_PROFILE = "fast"

START = 0xAA

SERVICE_UUID = "49535343-fe7d-4ae5-8fa9-9fafd205e455"
WRITE_UUID = "49535343-8841-43f4-a8d4-ecbe34729bb3"
NOTIFY_UUID = "49535343-1e4d-4bd9-ba61-23c647249616"

# Some curtains advertise no name, only a service UUID built from their address.
NAME_PREFIX = "Hello Fairy"
UUID_PREFIX = "49535343-"
UUID_SUFFIX = "-9fafd205e455"

CMD_INFO = 0x00
CMD_STATUS = 0x01
CMD_POWER = 0x02
CMD_LIGHT = 0x03  # solid colour, built-in scene or music
CMD_SCENE_SPEED = 0x0C
CMD_PICTURE = 0xD0
CMD_PIXELS = 0xDA

MODE_COLOR = 1
MODE_SCENE = 2
MODE_MUSIC = 3

# The largest pixel message: 1 slot byte + 79 (index, colour) triplets.
PIXELS_PER_MESSAGE = 79
LARGEST_MESSAGE = 4 + 1 + PIXELS_PER_MESSAGE * 3  # 242 bytes
NEEDED_MTU = LARGEST_MESSAGE + 3

SCENES = 106
# Names the Hello Fairy app shows for some of its built-in scenes.
SCENE_NAMES: dict[int, str] = {
    8: "Blue with Pink Sparkle",
    17: "Fireworks",
    18: "Xmas",
    20: "Halloween",
    39: "July 4th",
    40: "Red Gold",
    41: "Blue White Dissolve",
    46: "Valentine",
    47: "St. Patrick",
    48: "May Day",
    50: "Candy Cane",
    54: "Snow Day",
    56: "Blue Sparkle",
    57: "White Sparkle",
}


def frame(command: int, payload: Sequence[int] = ()) -> bytes:
    """One complete message with its checksum."""
    body = bytes([START, command & 0xFF, len(payload), *(int(b) & 0xFF for b in payload)])
    return body + bytes([sum(body) & 0xFF])


def valid(message: bytes) -> bool:
    return (
        len(message) >= 4
        and message[0] == START
        and message[2] == len(message) - 4
        and sum(message[:-1]) & 0xFF == message[-1]
    )


def _be16(value: int) -> list[int]:
    return [(value >> 8) & 0xFF, value & 0xFF]


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(round(value))))


# ------------------------------------------------------------------ commands
def info_request() -> bytes:
    return frame(CMD_INFO)


def status_request() -> bytes:
    return frame(CMD_STATUS)


def power(on: bool) -> bytes:
    return frame(CMD_POWER, [1 if on else 0])


def solid_color(hue: float, saturation: float, brightness: float) -> bytes:
    """Hue 0-359 degrees, saturation and brightness 0-100 %."""
    return frame(
        CMD_LIGHT,
        [
            MODE_COLOR,
            *_be16(_clamp(hue, 0, 359)),
            *_be16(_clamp(saturation, 0, 100) * 10),
            *_be16(_clamp(brightness, 0, 100) * 10),
        ],
    )


def scene(number: int, brightness: float) -> bytes:
    return frame(CMD_LIGHT, [MODE_SCENE, _clamp(number, 1, SCENES), *_be16(_clamp(brightness, 1, 100) * 10)])


def scene_speed(speed: int) -> bytes:
    return frame(CMD_SCENE_SPEED, [_clamp(speed, 0, 100)])


def music(
    *, mode: int, sensitivity: int, brightness: int, hue: int, saturation: int, auto_color: bool
) -> bytes:
    """React to sound with the curtain's own microphone (modes 1-4)."""
    mode = _clamp(mode, 1, 4)
    auto = 1 if auto_color or mode == 1 else 0
    return frame(
        CMD_LIGHT,
        [
            MODE_MUSIC,
            mode << 4 | auto,
            _clamp(sensitivity, 1, 100),
            *_be16(_clamp(brightness, 1, 100) * 10),
            *_be16(_clamp(hue, 0, 360)),
            *_be16(_clamp(saturation, 0, 100) * 10),
        ],
    )


# Picture upload: D0 03 clears, D0 00 opens drawing, DA messages carry the
# pixels, D0 04 closes drawing, then D0 <movement, brightness, speed, 1> shows it.
def picture_step(step: int) -> bytes:
    return frame(CMD_PICTURE, [0x00, 0x64, 0x64, step])


CLEAR = 0x03
DRAW = 0x00
COMMIT = 0x04


def picture_show(movement: str, brightness: int, speed: int) -> bytes:
    return frame(CMD_PICTURE, [MOVEMENTS[movement], _clamp(brightness, 1, 100), _clamp(speed, 0, 100), 0x01])


def device_index(position: int) -> int:
    """Row-major frame position -> the curtain's column-major LED index."""
    x, y = position % WIDTH, position // WIDTH
    return x * HEIGHT + y


def pixel_messages(pixels: dict[int, int]) -> Iterator[bytes]:
    """DA messages for {row-major position: colour byte}, in LED order."""
    ordered = sorted((device_index(pos), color) for pos, color in pixels.items())
    for start in range(0, len(ordered), PIXELS_PER_MESSAGE):
        payload = [0x01]
        for index, color in ordered[start : start + PIXELS_PER_MESSAGE]:
            payload += [*_be16(index), color]
        yield frame(CMD_PIXELS, payload)


def whole_frame(pixels: Sequence[int]) -> dict[int, int]:
    if len(pixels) != PIXELS:
        raise ValueError("a frame has 400 pixels")
    return dict(enumerate(pixels))


# ------------------------------------------------------------------- replies
def is_ack(message: bytes) -> int | None:
    """``AA <command> 00 <checksum>`` acknowledges a command; returns it."""
    if len(message) == 4 and valid(message):
        return message[1]
    return None


@dataclass
class DeviceInfo:
    firmware: str
    model: str
    led_count: int
    columns: int
    rows: int
    diy_type: int

    @property
    def is_20x20_curtain(self) -> bool:
        return (self.led_count, self.columns, self.rows, self.diy_type) == (400, 20, 20, 3)


def parse_info(message: bytes) -> DeviceInfo | None:
    if len(message) < 31 or message[1] != CMD_INFO or not valid(message):
        return None
    p = message[3:-1]
    try:
        firmware = p[:5].decode("ascii").strip("\x00 ")
        model = p[5:20].split(b"\x00", 1)[0].decode("ascii")
    except UnicodeDecodeError:
        return None
    return DeviceInfo(firmware, model, int.from_bytes(p[20:22], "big"), p[22], p[24], p[26])


def parse_status(message: bytes) -> dict | None:
    """Power, mode and the colour / scene / music settings the curtain reports."""
    if len(message) < 9 or message[1] != CMD_STATUS or not valid(message):
        return None
    p = message[3:-1]
    if p[3] not in (0, 1):
        return None
    out: dict = {"power": bool(p[3]), "mode": p[4], "timer_s": int.from_bytes(p[:3], "big")}
    if p[4] == MODE_COLOR and len(p) >= 11:
        hue, sat, val = (int.from_bytes(p[i : i + 2], "big") for i in (5, 7, 9))
        out.update(hue=hue, saturation=sat / 10, brightness=val / 10)
    elif p[4] == MODE_SCENE and len(p) >= 8:
        level = int.from_bytes(p[6:8], "big")
        out.update(scene=p[5])
        if level <= 100:
            out["brightness"] = level
        elif level <= 1000:
            out["brightness"] = level / 10
    elif p[4] == MODE_MUSIC and len(p) >= 13:
        out.update(
            music_mode=p[5] >> 4,
            auto_color=bool(p[5] & 0x0F),
            sensitivity=p[6],
            brightness=int.from_bytes(p[7:9], "big") / 10,
        )
    return out
