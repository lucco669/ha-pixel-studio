"""RGB drawing surface and colour helpers shared by every renderer.

A Canvas is w x h pixels of 8-bit RGB, stored row-major in a bytearray
(3 bytes per pixel). Frames travel through the engine as plain ``bytes``
(``Canvas.to_bytes()``), to the page and the library as base64 strings
(``frame_to_b64`` / ``frame_from_b64``) and to the panel as PNG or GIF.

Coordinates are pixels, (0, 0) top left. Every drawing call clips silently,
so callers can draw partly off-screen. Colours are (r, g, b) tuples 0-255.
"""

from __future__ import annotations

import base64
import colorsys
import io
import math
from collections.abc import Iterable, Sequence
from typing import Any

RGB = tuple[int, int, int]

BLACK: RGB = (0, 0, 0)
WHITE: RGB = (255, 255, 255)

NAMED: dict[str, RGB] = {
    "off": BLACK,
    "black": BLACK,
    "none": BLACK,
    "white": WHITE,
    "warm_white": (255, 196, 128),
    "grey": (110, 110, 110),
    "red": (255, 0, 0),
    "orange": (255, 100, 0),
    "amber": (255, 150, 0),
    "gold": (255, 190, 20),
    "yellow": (255, 230, 0),
    "lime": (150, 255, 0),
    "green": (0, 220, 30),
    "mint": (40, 255, 150),
    "teal": (0, 170, 140),
    "cyan": (0, 230, 255),
    "sky": (40, 150, 255),
    "blue": (20, 40, 255),
    "indigo": (80, 20, 255),
    "purple": (150, 20, 255),
    "violet": (190, 60, 255),
    "magenta": (255, 0, 200),
    "pink": (255, 70, 150),
    "rose": (255, 40, 90),
    "brown": (140, 70, 20),
}

# Special colour that renderers resolve per pixel (a moving hue).
RAINBOW = "rainbow"

# Palettes are colour stops; palette_color() blends smoothly between them.
PALETTES: dict[str, list[RGB]] = {
    "rainbow": [(255, 0, 0), (255, 140, 0), (255, 230, 0), (0, 220, 30), (0, 200, 255), (40, 40, 255), (170, 0, 255), (255, 0, 160)],
    "fire": [(0, 0, 0), (120, 0, 0), (230, 30, 0), (255, 120, 0), (255, 210, 40), (255, 255, 200)],
    "lava": [(20, 0, 0), (150, 10, 0), (255, 60, 0), (255, 160, 20), (150, 10, 0)],
    "ocean": [(0, 10, 40), (0, 50, 120), (0, 120, 200), (0, 200, 220), (180, 250, 255)],
    "aurora": [(0, 40, 20), (0, 200, 90), (40, 255, 180), (40, 120, 255), (160, 40, 255), (255, 40, 180)],
    "sunset": [(30, 0, 60), (140, 0, 120), (255, 40, 80), (255, 120, 20), (255, 210, 80)],
    "forest": [(0, 30, 0), (20, 100, 10), (60, 180, 20), (160, 220, 40), (90, 60, 10)],
    "party": [(255, 0, 200), (0, 230, 255), (255, 230, 0), (150, 255, 0), (255, 70, 150), (40, 40, 255)],
    "neon": [(255, 0, 120), (120, 0, 255), (0, 120, 255), (0, 255, 200), (255, 255, 0)],
    "pastel": [(255, 170, 200), (255, 220, 160), (200, 255, 190), (170, 220, 255), (220, 180, 255)],
    "ice": [(255, 255, 255), (160, 240, 255), (60, 170, 255), (20, 60, 200)],
    "cool": [(0, 230, 255), (40, 150, 255), (40, 40, 255), (120, 20, 255), (40, 255, 150)],
    "warm": [(255, 0, 0), (255, 100, 0), (255, 180, 0), (255, 230, 60), (255, 70, 150)],
    "christmas": [(255, 0, 0), (0, 200, 30), (255, 255, 255), (255, 170, 0)],
    "classic": [(255, 0, 0), (255, 190, 20), (255, 255, 255)],
    "golden": [(255, 220, 120), (255, 180, 40), (230, 130, 10), (170, 80, 0)],
    "polska": [(255, 255, 255), (230, 0, 40)],
    "love": [(255, 0, 40), (255, 70, 150), (255, 0, 200), (200, 0, 90)],
    "mono": [(0, 0, 0), (255, 255, 255)],
}


# ---------------------------------------------------------------- colours
def clamp8(v: float) -> int:
    return 0 if v <= 0 else 255 if v >= 255 else int(v)


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> RGB:
    """Hue 0..1 (wraps), saturation and value 0..1."""
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return (int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5))


def lerp(a: RGB, b: RGB, t: float) -> RGB:
    t = 0.0 if t <= 0 else 1.0 if t >= 1 else t
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t), int(a[2] + (b[2] - a[2]) * t))


def scale(c: RGB, f: float) -> RGB:
    return (clamp8(c[0] * f), clamp8(c[1] * f), clamp8(c[2] * f))


def add(a: RGB, b: RGB) -> RGB:
    return (min(255, a[0] + b[0]), min(255, a[1] + b[1]), min(255, a[2] + b[2]))


def gradient(stops: Sequence[RGB], t: float, *, wrap: bool = False) -> RGB:
    """Colour at t (0..1) along evenly spaced stops; wrap=True closes the loop."""
    n = len(stops)
    if n == 0:
        return WHITE
    if n == 1:
        return stops[0]
    if wrap:
        t %= 1.0
        pos = t * n
        i = int(pos) % n
        return lerp(stops[i], stops[(i + 1) % n], pos - int(pos))
    t = 0.0 if t <= 0 else 1.0 if t >= 1 else t
    pos = t * (n - 1)
    i = min(int(pos), n - 2)
    return lerp(stops[i], stops[i + 1], pos - i)


def parse_color(value: Any, default: RGB | str = WHITE) -> RGB | str:
    """A colour from a name, '#rrggbb', 'rrggbb', [r, g, b] or (r, g, b).

    Returns RAINBOW for "rainbow"/"multi"; renderers resolve it per pixel.
    Raises ValueError for anything else that is not empty.
    """
    if value is None or value == "":
        return default
    if isinstance(value, (list, tuple)) and len(value) == 3:
        try:
            return (clamp8(float(value[0])), clamp8(float(value[1])), clamp8(float(value[2])))
        except (TypeError, ValueError) as err:
            raise ValueError(f"bad colour {value!r}") from err
    if isinstance(value, str):
        v = value.strip().lower().replace(" ", "_")
        if v in ("rainbow", "multi"):
            return RAINBOW
        if v in NAMED:
            return NAMED[v]
        h = v.lstrip("#")
        if len(h) == 3 and all(c in "0123456789abcdef" for c in h):
            h = "".join(c * 2 for c in h)
        if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    raise ValueError(f"unknown colour {value!r}: use a name ({', '.join(list(NAMED)[3:])}), #rrggbb or [r, g, b]")


def solid(value: Any, default: RGB = WHITE) -> RGB:
    """Like parse_color but never RAINBOW and never raises (falls back to default)."""
    try:
        c = parse_color(value, default)
    except ValueError:
        return default
    return default if isinstance(c, str) else c


def resolve(color: RGB | str, x: int, y: int, phase: float = 0.0) -> RGB:
    """A concrete colour for pixel x,y (RAINBOW becomes a diagonal moving hue)."""
    if isinstance(color, str):
        return hsv((x + y) / 40.0 + phase)
    return color


def to_hex(c: RGB) -> str:
    return f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"


def palette_names() -> list[str]:
    return list(PALETTES)


def palette(value: Any) -> list[RGB]:
    """A palette by name, or a one-colour palette from any colour value."""
    if value in (None, "", "multi", RAINBOW):
        return PALETTES["rainbow"]
    if isinstance(value, str) and value in PALETTES:
        return PALETTES[value]
    return [solid(value)]


def palette_color(pal: Sequence[RGB], t: float, *, wrap: bool = True) -> RGB:
    return gradient(pal, t, wrap=wrap)


# ----------------------------------------------------------------- canvas
class Canvas:
    __slots__ = ("w", "h", "buf")

    def __init__(self, w: int = 32, h: int = 32, bg: RGB = BLACK) -> None:
        self.w = w
        self.h = h
        self.buf = bytearray(bytes(bg) * (w * h)) if bg != BLACK else bytearray(w * h * 3)

    # ---- conversion
    @classmethod
    def from_bytes(cls, w: int, h: int, data: bytes | bytearray) -> Canvas:
        if len(data) != w * h * 3:
            raise ValueError(f"a {w}x{h} frame needs {w * h * 3} bytes, got {len(data)}")
        c = cls.__new__(cls)
        c.w, c.h, c.buf = w, h, bytearray(data)
        return c

    @classmethod
    def from_image(cls, img: Any) -> Canvas:
        """From a PIL image of any mode (resize it first)."""
        rgb = img.convert("RGB")
        return cls.from_bytes(rgb.width, rgb.height, rgb.tobytes())

    def to_bytes(self) -> bytes:
        return bytes(self.buf)

    def to_image(self) -> Any:
        from PIL import Image  # noqa: PLC0415

        return Image.frombytes("RGB", (self.w, self.h), bytes(self.buf))

    def copy(self) -> Canvas:
        return Canvas.from_bytes(self.w, self.h, self.buf)

    # ---- pixels
    def clear(self, color: RGB = BLACK) -> Canvas:
        if color == BLACK:
            self.buf[:] = bytes(len(self.buf))
        else:
            self.buf[:] = bytes(color) * (self.w * self.h)
        return self

    def get(self, x: int, y: int) -> RGB:
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            b = self.buf
            return (b[i], b[i + 1], b[i + 2])
        return BLACK

    def set(self, x: float, y: float, c: RGB) -> None:
        xi, yi = int(x), int(y)
        if x < 0 or y < 0:  # int() rounds -0.5 to 0; keep negatives off-screen
            return
        if xi < self.w and yi < self.h:
            i = (yi * self.w + xi) * 3
            self.buf[i] = c[0]
            self.buf[i + 1] = c[1]
            self.buf[i + 2] = c[2]

    def blend(self, x: float, y: float, c: RGB, alpha: float) -> None:
        """Mix c over the pixel with opacity alpha (0..1)."""
        if alpha <= 0 or x < 0 or y < 0:
            return
        xi, yi = int(x), int(y)
        if xi < self.w and yi < self.h:
            i = (yi * self.w + xi) * 3
            b = self.buf
            if alpha >= 1:
                b[i], b[i + 1], b[i + 2] = c[0], c[1], c[2]
                return
            b[i] = int(b[i] + (c[0] - b[i]) * alpha)
            b[i + 1] = int(b[i + 1] + (c[1] - b[i + 1]) * alpha)
            b[i + 2] = int(b[i + 2] + (c[2] - b[i + 2]) * alpha)

    def add(self, x: float, y: float, c: RGB, amount: float = 1.0) -> None:
        """Add light (saturating): overlapping glows get brighter."""
        if amount <= 0 or x < 0 or y < 0:
            return
        xi, yi = int(x), int(y)
        if xi < self.w and yi < self.h:
            i = (yi * self.w + xi) * 3
            b = self.buf
            b[i] = min(255, b[i] + int(c[0] * amount))
            b[i + 1] = min(255, b[i + 1] + int(c[1] * amount))
            b[i + 2] = min(255, b[i + 2] + int(c[2] * amount))

    def plot_aa(self, x: float, y: float, c: RGB, amount: float = 1.0) -> None:
        """A sub-pixel point: its light is shared by the four nearest pixels (smooth motion)."""
        x0, y0 = math.floor(x), math.floor(y)
        fx, fy = x - x0, y - y0
        self.add(x0, y0, c, amount * (1 - fx) * (1 - fy))
        self.add(x0 + 1, y0, c, amount * fx * (1 - fy))
        self.add(x0, y0 + 1, c, amount * (1 - fx) * fy)
        self.add(x0 + 1, y0 + 1, c, amount * fx * fy)

    def fade(self, factor: float) -> Canvas:
        """Multiply every pixel by factor (0..1): trails and afterglow."""
        f = max(0.0, min(1.0, factor))
        if f >= 1:
            return self
        table = bytes(int(v * f) for v in range(256))
        self.buf[:] = self.buf.translate(table)
        return self

    def map_rows(self, fn: Any) -> None:
        """fn(x, y) -> RGB for every pixel (convenience for shader-style effects)."""
        b = self.buf
        i = 0
        for y in range(self.h):
            for x in range(self.w):
                c = fn(x, y)
                b[i], b[i + 1], b[i + 2] = c[0], c[1], c[2]
                i += 3

    # ---- shapes
    def fill_rect(self, x: int, y: int, w: int, h: int, c: RGB) -> None:
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(self.w, int(x) + int(w)), min(self.h, int(y) + int(h))
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(c) * (x1 - x0)
        for yy in range(y0, y1):
            i = (yy * self.w + x0) * 3
            self.buf[i : i + len(row)] = row

    def rect(self, x: int, y: int, w: int, h: int, c: RGB) -> None:
        self.hline(x, x + w - 1, y, c)
        self.hline(x, x + w - 1, y + h - 1, c)
        self.vline(x, y, y + h - 1, c)
        self.vline(x + w - 1, y, y + h - 1, c)

    def hline(self, x0: int, x1: int, y: int, c: RGB) -> None:
        if x1 < x0:
            x0, x1 = x1, x0
        self.fill_rect(x0, y, x1 - x0 + 1, 1, c)

    def vline(self, x: int, y0: int, y1: int, c: RGB) -> None:
        if y1 < y0:
            y0, y1 = y1, y0
        self.fill_rect(x, y0, 1, y1 - y0 + 1, c)

    def line(self, x0: float, y0: float, x1: float, y1: float, c: RGB) -> None:
        """Bresenham line between pixel centres."""
        x0, y0, x1, y1 = round(x0), round(y0), round(x1), round(y1)
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        for _ in range(dx - dy + 2):
            self.set(x0, y0, c)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def line_aa(self, x0: float, y0: float, x1: float, y1: float, c: RGB, amount: float = 1.0) -> None:
        """A soft line from sub-pixel points (hands, rays, beams)."""
        steps = max(1, int(math.hypot(x1 - x0, y1 - y0) * 2))
        for k in range(steps + 1):
            t = k / steps
            self.plot_aa(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, c, amount * 0.6)

    def circle(self, cx: float, cy: float, r: float, c: RGB) -> None:
        """Outline (midpoint circle) around a pixel centre."""
        cx, cy, r = round(cx), round(cy), max(0, round(r))
        x, y, err = r, 0, 1 - r
        while x >= y:
            for px, py in ((x, y), (y, x), (-y, x), (-x, y), (-x, -y), (-y, -x), (y, -x), (x, -y)):
                self.set(cx + px, cy + py, c)
            y += 1
            if err < 0:
                err += 2 * y + 1
            else:
                x -= 1
                err += 2 * (y - x) + 1

    def disc(self, cx: float, cy: float, r: float, c: RGB) -> None:
        """Filled circle; cx/cy may be fractional (e.g. 15.5 = the centre of a 32 px panel)."""
        r2 = r * r
        for y in range(max(0, int(cy - r - 1)), min(self.h, int(cy + r + 2))):
            for x in range(max(0, int(cx - r - 1)), min(self.w, int(cx + r + 2))):
                if (x - cx) ** 2 + (y - cy) ** 2 <= r2:
                    self.set(x, y, c)

    def glow(self, cx: float, cy: float, r: float, c: RGB, amount: float = 1.0) -> None:
        """Soft round light that fades to the edge (adds light)."""
        for y in range(max(0, int(cy - r - 1)), min(self.h, int(cy + r + 2))):
            for x in range(max(0, int(cx - r - 1)), min(self.w, int(cx + r + 2))):
                d = math.hypot(x - cx, y - cy)
                if d < r:
                    f = 1 - d / r
                    self.add(x, y, c, amount * f * f)

    # ---- bitmaps
    def sprite(self, rows: Sequence[str], colors: dict[str, RGB], x0: int, y0: int, scale: int = 1) -> None:
        """Paint a character map. '.' or ' ' is transparent; other characters look up `colors`."""
        for yy, row in enumerate(rows):
            for xx, ch in enumerate(row):
                if ch in ". ":
                    continue
                c = colors.get(ch)
                if c is None:
                    continue
                if scale == 1:
                    self.set(x0 + xx, y0 + yy, c)
                else:
                    self.fill_rect(x0 + xx * scale, y0 + yy * scale, scale, scale, c)

    def mask(self, mask: Sequence[Sequence[bool]], x0: int, y0: int, color: RGB | str, phase: float = 0.0) -> None:
        """Paint the lit cells of a boolean bitmap (text from font.text_mask)."""
        for my, row in enumerate(mask):
            y = y0 + my
            if not 0 <= y < self.h:
                continue
            for mx, lit in enumerate(row):
                if lit:
                    x = x0 + mx
                    if 0 <= x < self.w:
                        self.set(x, y, resolve(color, x, y, phase))

    def blit(self, src: Canvas, x0: int, y0: int, transparent: RGB | None = None) -> None:
        """Copy src onto this canvas at x0,y0 (pixels equal to `transparent` are skipped)."""
        for y in range(src.h):
            ty = y0 + y
            if not 0 <= ty < self.h:
                continue
            for x in range(src.w):
                tx = x0 + x
                if not 0 <= tx < self.w:
                    continue
                c = src.get(x, y)
                if transparent is not None and c == transparent:
                    continue
                self.set(tx, ty, c)

    def scrolled(self, dx: int, dy: int, wrap: bool = True) -> Canvas:
        out = Canvas(self.w, self.h)
        for y in range(self.h):
            for x in range(self.w):
                sx, sy = x - dx, y - dy
                if wrap:
                    sx %= self.w
                    sy %= self.h
                elif not (0 <= sx < self.w and 0 <= sy < self.h):
                    continue
                out.set(x, y, self.get(sx, sy))
        return out

    def resized(self, w: int, h: int) -> Canvas:
        """Nearest-neighbour resize (keeps pixel art crisp)."""
        if (w, h) == (self.w, self.h):
            return self.copy()
        from PIL import Image  # noqa: PLC0415

        return Canvas.from_image(self.to_image().resize((w, h), Image.Resampling.NEAREST))

    def lit_pixels(self) -> int:
        b = self.buf
        return sum(1 for i in range(0, len(b), 3) if b[i] or b[i + 1] or b[i + 2])


# ------------------------------------------------------------- frame codecs
def orient_frame(frame: bytes, w: int, h: int, rotation: int = 0, mirror: bool = False) -> bytes:
    """The frame as it must be sent so a device hung this way shows it right.

    mirror swaps left and right first; rotation then turns the picture by
    quarter turns clockwise (0-3). Quarter turns need a square frame.
    """
    rotation &= 3
    if len(frame) != w * h * 3:
        raise ValueError("frame size does not match")
    if not mirror and rotation == 0:
        return bytes(frame)
    if rotation in (1, 3) and w != h:
        raise ValueError("only a square picture can be turned a quarter")
    rows = [[frame[(y * w + x) * 3:(y * w + x) * 3 + 3] for x in range(w)] for y in range(h)]
    if mirror:
        rows = [row[::-1] for row in rows]
    if rotation == 2:
        rows = [row[::-1] for row in rows[::-1]]
    elif rotation == 1:  # clockwise: the left column becomes the top row
        rows = [[rows[h - 1 - x][y] for x in range(w)] for y in range(h)]
    elif rotation == 3:
        rows = [[rows[x][w - 1 - y] for x in range(w)] for y in range(h)]
    return b"".join(px for row in rows for px in row)


def frame_to_b64(frame: bytes | bytearray | Canvas) -> str:
    raw = frame.to_bytes() if isinstance(frame, Canvas) else bytes(frame)
    return base64.b64encode(raw).decode()


def frame_from_b64(data: str, w: int, h: int) -> bytes:
    try:
        raw = base64.b64decode(data.split(",", 1)[-1], validate=True)
    except (ValueError, TypeError) as err:
        raise ValueError("a frame must be base64 RGB data") from err
    if len(raw) != w * h * 3:
        raise ValueError(f"a {w}x{h} frame is {w * h * 3} bytes, got {len(raw)}")
    return raw


def fit_frame(raw: bytes, w: int, h: int, to_w: int, to_h: int) -> bytes:
    """A stored frame for another panel size (nearest neighbour, centred, aspect kept)."""
    if (w, h) == (to_w, to_h):
        return raw
    from PIL import Image  # noqa: PLC0415

    img = Image.frombytes("RGB", (w, h), raw)
    k = min(to_w / w, to_h / h)
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    img = img.resize((nw, nh), Image.Resampling.NEAREST)
    out = Image.new("RGB", (to_w, to_h))
    out.paste(img, ((to_w - nw) // 2, (to_h - nh) // 2))
    return out.tobytes()


def encode_png(raw: bytes, w: int, h: int) -> bytes:
    """A frame for the panel: full-colour PNG, or JPEG when that is clearly smaller."""
    from PIL import Image  # noqa: PLC0415

    img = Image.frombytes("RGB", (w, h), raw)
    out = io.BytesIO()
    # Never a palette PNG: the panel acks it, then shows random dots and stays broken until
    # the next GIF (tested 2026-12-18). Full-colour PNG, JPEG and GIF all display correctly.
    img.save(out, "PNG", compress_level=6)
    png = out.getvalue()
    if len(png) > 900:
        # Busy frames (photos, plasma): JPEG is often half the size, so twice the frame rate.
        jpg = io.BytesIO()
        img.save(jpg, "JPEG", quality=85, subsampling=0, optimize=True)
        if jpg.tell() < len(png) * 0.8:
            return jpg.getvalue()
    return png


def encode_gif(frames: Iterable[bytes], durations: Iterable[int], w: int, h: int) -> bytes:
    """Frames + durations (ms) as a looping GIF the panel can play by itself."""
    from PIL import Image  # noqa: PLC0415

    imgs = [Image.frombytes("RGB", (w, h), f) for f in frames]
    if not imgs:
        raise ValueError("no frames")
    ds = [max(20, int(d)) for d in durations]
    # One palette for the whole animation keeps the file small and colours steady.
    sheet = Image.new("RGB", (w, h * len(imgs)))
    for i, im in enumerate(imgs):
        sheet.paste(im, (0, h * i))
    pal = sheet.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pframes = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in imgs]
    out = io.BytesIO()
    pframes[0].save(
        out,
        "GIF",
        save_all=True,
        append_images=pframes[1:],
        duration=ds if len(ds) > 1 else ds[0],
        loop=0,
        disposal=1,
        optimize=True,
    )
    return out.getvalue()
