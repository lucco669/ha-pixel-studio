"""Text, clocks, pictures and "now playing" drawn on RGB canvases of any size.

Everything here takes the panel size (w, h) and returns Canvas objects (or raw
frames for pictures). Layouts adapt: square panels stack lines, wide panels
(64x16, 96x16, 128x32) put blocks side by side, big panels (64x64) scale fonts.
Colours are RGB tuples or the string RAINBOW (resolved per pixel).
"""

from __future__ import annotations

import io
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .canvas import BLACK, RAINBOW, RGB, WHITE, Canvas, hsv, lerp, resolve, scale as cscale, solid
from .font import FONTS, Font, get_font, text_mask_rows, text_width, used_rows

Color = RGB | str

DEFAULT_MINUTES: RGB = (255, 200, 0)
DEFAULT_ACCENT: RGB = (0, 200, 255)


# ====================================================================== colours
def _color(value: Any, default: RGB = WHITE) -> Color:
    """RGB or RAINBOW from whatever the caller passed (tuple, list, name, hex)."""
    if value is None or value == "":
        return default
    if isinstance(value, str) and value.strip().lower() in (RAINBOW, "multi"):
        return RAINBOW
    if isinstance(value, tuple) and len(value) == 3 and all(isinstance(v, int) for v in value):
        return value
    return solid(value, default)


def _concrete(color: Color, phase: float = 0.0) -> RGB:
    """A single RGB for places that cannot vary per pixel (glows, dims)."""
    return hsv(phase) if isinstance(color, str) else color


def _dim(color: Color, f: float, phase: float = 0.0) -> RGB:
    return cscale(_concrete(color, phase), f)


# Temperature (°C) → colour, smooth: violet when freezing, cyan cool, green mild, red hot.
TEMP_STOPS: list[tuple[float, RGB]] = [
    (-15, (170, 90, 255)),
    (-5, (90, 110, 255)),
    (2, (40, 170, 255)),
    (10, (0, 225, 235)),
    (16, (40, 240, 120)),
    (21, (170, 240, 40)),
    (25, (255, 210, 0)),
    (29, (255, 120, 0)),
    (34, (255, 30, 30)),
]


def stops_color(stops: Sequence[tuple[float, RGB]], value: float) -> RGB:
    """Colour at `value` on a list of (value, colour) stops, blended between them."""
    if value <= stops[0][0]:
        return stops[0][1]
    for (v0, c0), (v1, c1) in zip(stops, stops[1:]):
        if value <= v1:
            return lerp(c0, c1, (value - v0) / (v1 - v0) if v1 > v0 else 1.0)
    return stops[-1][1]


def temperature_color(value: float) -> RGB:
    return stops_color(TEMP_STOPS, value)


# ====================================================================== text
def wrap_lines(text: str, font: Font | str, scale: int = 1, width: int = 32) -> list[str]:
    """Word-wrap text to lines no wider than `width` pixels (long words are split)."""
    f = get_font(font)
    lines: list[str] = []
    for paragraph in str(text).replace("\r", "").split("\n"):
        current = ""
        for word in paragraph.split(" "):
            if not word:
                continue
            candidate = f"{current} {word}" if current else word
            if text_width(candidate, f, scale) <= width:
                current = candidate
                continue
            if current:
                lines.append(current)
                current = ""
            while text_width(word, f, scale) > width and len(word) > 1:
                cut = len(word)
                while cut > 1 and text_width(word[:cut], f, scale) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            current = word
        lines.append(current)
    while len(lines) > 1 and not lines[-1]:
        lines.pop()
    return lines or [""]


def draw_text(
    canvas: Canvas,
    text: str,
    font: Font | str,
    x: int,
    y: int,
    color: Color,
    *,
    scale: int = 1,
    phase: float = 0.0,
) -> int:
    """Draw one line with its cell's top-left at x, y. Returns the width in pixels."""
    if not text:
        return 0
    mask = text_mask_rows(text, font, scale)
    canvas.mask(mask, x, y, color, phase)
    return len(mask[0]) if mask else 0


def draw_segments(
    canvas: Canvas,
    segs: Sequence[tuple[str, Color]],
    font: Font | str,
    x: int,
    y: int,
    *,
    scale: int = 1,
    phase: float = 0.0,
) -> int:
    """Draw consecutive pieces of one line in different colours (e.g. hours and minutes)."""
    f = get_font(font)
    x0 = x
    for i, (text, color) in enumerate(segs):
        if not text:
            continue
        draw_text(canvas, text, f, x, y, color, scale=scale, phase=phase)
        x += text_width(text, f, scale)
        if i < len(segs) - 1:
            x += f.spacing * scale
    return x - x0


def _segs_text(segs: Sequence[tuple[str, Color]]) -> str:
    return "".join(t for t, _ in segs if t)


def text_pages(
    text: str,
    w: int,
    h: int,
    *,
    font: str = "normal",
    color: Color = WHITE,
    bg: RGB = BLACK,
    scale: int = 1,
) -> list[Canvas]:
    """Centred, word-wrapped text; as many pages as it takes."""
    f = get_font(font)
    color = _color(color)
    bg = solid(bg, BLACK)
    scale = max(1, int(scale))
    lines = wrap_lines(text, f, scale, w)
    line_h = f.height * scale
    per_page = max(1, (h + scale) // (line_h + scale))
    pages: list[Canvas] = []
    for start in range(0, len(lines), per_page):
        chunk = lines[start : start + per_page]
        tops, bottoms = zip(*(used_rows(ln or " ", f) for ln in chunk))
        top = min(tops) * scale
        last_bottom = (bottoms[-1] + 1) * scale
        gap = scale
        # Air between lines when the page has room for it.
        for g in (3 * scale, 2 * scale):
            if (len(chunk) - 1) * (line_h + g) + last_bottom - top <= h - 2:
                gap = g
                break
        if len(chunk) == 1:
            gap = scale
        total = (len(chunk) - 1) * (line_h + gap) + last_bottom - top
        y = (h - total) // 2 - top
        page = Canvas(w, h, bg)
        for ln in chunk:
            tw = text_width(ln, f, scale)
            draw_text(page, ln, f, (w - tw) // 2, y, color, scale=scale)
            y += line_h + gap
        pages.append(page)
    return pages or [Canvas(w, h, bg)]


def marquee(
    text: str,
    w: int,
    h: int,
    *,
    font: str = "normal",
    color: Color = WHITE,
    bg: RGB = BLACK,
    scale: int = 1,
    step: int = 1,
) -> list[Canvas]:
    """Frames that scroll one line from just off the right edge until it has left on the left."""
    f = get_font(font)
    color = _color(color)
    bg = solid(bg, BLACK)
    scale = max(1, int(scale))
    line = " ".join(str(text).split())
    mask = text_mask_rows(line, f, scale) if line else ()
    tw = len(mask[0]) if mask and mask[0] else 0
    top, bottom = used_rows(line or " ", f)
    y = (h - (bottom - top + 1) * scale) // 2 - top * scale
    frames: list[Canvas] = []
    for offset in range(0, tw + w + 1, max(1, int(step))):
        c = Canvas(w, h, bg)
        if mask:
            # phase follows the text so rainbow letters keep their colour while moving
            c.mask(mask, w - offset, y, color, offset / 40.0)
        frames.append(c)
    return frames


# ====================================================================== layout
@dataclass
class _Line:
    """One line of a stacked layout and the fonts it may use, best first."""

    segs: list[tuple[str, Color]]
    options: list[tuple[str, int]]
    choice: int = 0
    glow: bool = False

    @property
    def text(self) -> str:
        return _segs_text(self.segs)

    def font(self) -> tuple[Font, int]:
        name, sc = self.options[self.choice]
        return FONTS[name], sc

    def size(self) -> tuple[int, int, int]:
        """(width, tight height, top offset of the first lit row)."""
        f, sc = self.font()
        text = self.text or " "
        top, bottom = used_rows(text, f)
        return text_width(self.text, f, sc), (bottom - top + 1) * sc, top * sc

    def downgrade(self) -> bool:
        if self.choice < len(self.options) - 1:
            self.choice += 1
            return True
        return False


def _options(prefs: Sequence[str], k: int, text: str) -> list[tuple[str, int]]:
    """Font choices for `text`: every preferred font at scales k..1, big ones first."""
    out: list[tuple[str, int]] = []
    for name in prefs:
        f = FONTS[name]
        if name == "big" and not f.covers(text):
            continue
        for sc in range(max(1, k), 0, -1):
            out.append((name, sc))
    out.sort(key=lambda o: -(FONTS[o[0]].cap * o[1]))
    return out or [("tiny", 1)]


@dataclass
class _Stack:
    lines: list[_Line]
    align: str = "center"
    sizes: list[tuple[int, int, int]] = field(default_factory=list)

    def measure(self) -> tuple[int, int]:
        self.sizes = [ln.size() for ln in self.lines]
        width = max((s[0] for s in self.sizes), default=0)
        height = sum(s[1] for s in self.sizes)
        return width, height

    def fit(self, max_w: int, max_h: int, min_gap: int) -> None:
        """Pick fonts so every line fits max_w and the stack fits max_h."""
        for ln in self.lines:
            while ln.size()[0] > max_w and ln.downgrade():
                pass
        while True:
            _, height = self.measure()
            if height + min_gap * (len(self.lines) - 1) <= max_h:
                return
            # Shrink the tallest line that can still shrink.
            order = sorted(range(len(self.lines)), key=lambda i: -self.sizes[i][1])
            if not any(self.lines[i].downgrade() for i in order[:1]) and not any(self.lines[i].downgrade() for i in order):
                return


def _draw_stack(c: Canvas, stack: _Stack, x0: int, y0: int, bw: int, bh: int, *, max_gap: int, phase: float = 0.0) -> None:
    """Draw a fitted stack centred in the box (x0, y0, bw, bh) with even spacing."""
    width, height = stack.measure()
    n = len(stack.lines)
    spare = bh - height
    gap = 0 if n == 1 else max(1, min(max_gap, spare // (n + 1) if spare >= 2 * (n + 1) else spare // max(1, n - 1)))
    total = height + gap * (n - 1)
    y = y0 + (bh - total) // 2
    for ln, (lw, lh, top) in zip(stack.lines, stack.sizes):
        f, sc = ln.font()
        if stack.align == "left":
            x = x0
        elif stack.align == "right":
            x = x0 + bw - lw
        else:
            x = x0 + (bw - lw) // 2
        if ln.glow:
            _glow_segments(c, ln.segs, f, x, y - top, sc, phase)
        else:
            draw_segments(c, ln.segs, f, x, y - top, scale=sc, phase=phase)
        y += lh + gap


def _stack_in(c: Canvas, lines: list[_Line], box: tuple[int, int, int, int], *, min_gap: int = 1, max_gap: int = 4, phase: float = 0.0, align: str = "center") -> None:
    x0, y0, bw, bh = box
    st = _Stack(lines, align)
    st.fit(bw, bh, min_gap)
    _draw_stack(c, st, x0, y0, bw, bh, max_gap=max_gap, phase=phase)


def _columns(c: Canvas, stacks: list[_Stack], box: tuple[int, int, int, int], *, gap: int = 3, phase: float = 0.0, max_gap: int = 3) -> None:
    """Stacks side by side (wide panels), each fitted to the full height, shrunk until all fit."""
    x0, y0, bw, bh = box
    for st in stacks:
        st.fit(bw, bh, 1)
    while True:
        widths = [st.measure()[0] for st in stacks]
        total = sum(widths) + gap * (len(stacks) - 1)
        if total <= bw:
            break
        # Shrink the widest stack's widest line.
        i = max(range(len(stacks)), key=lambda j: widths[j])
        st = stacks[i]
        sizes = st.sizes
        j = max(range(len(st.lines)), key=lambda q: sizes[q][0])
        if not st.lines[j].downgrade():
            if not any(ln.downgrade() for s in stacks for ln in s.lines):
                break
    widths = [st.measure()[0] for st in stacks]
    total = sum(widths) + gap * (len(stacks) - 1)
    # Spread spare width into the gaps (up to 3x) so blocks breathe.
    spare = bw - total
    if len(stacks) > 1 and spare > 0:
        extra = min(spare // (len(stacks) + 1), gap * 2)
        gap += extra
        total = sum(widths) + gap * (len(stacks) - 1)
    x = x0 + (bw - total) // 2
    for st, sw in zip(stacks, widths):
        _draw_stack(c, st, x, y0, sw, bh, max_gap=max_gap, phase=phase)
        x += sw + gap


def _k(w: int, h: int) -> int:
    """Font scale for big panels: 2 on 64x64, 1 on 32x32 and on 16 px high panels."""
    return max(1, min(w // 32, h // 32))


def _wide(w: int, h: int) -> bool:
    return w >= 1.8 * h


# ====================================================================== soft drawing
def _capsule(c: Canvas, x0: float, y0: float, x1: float, y1: float, r: float, color: Color, phase: float = 0.0, alpha: float = 1.0) -> None:
    """An antialiased thick line with round ends (pixel centres are integer coordinates)."""
    dx, dy = x1 - x0, y1 - y0
    ll = dx * dx + dy * dy
    xa, xb = int(math.floor(min(x0, x1) - r - 1)), int(math.ceil(max(x0, x1) + r + 1))
    ya, yb = int(math.floor(min(y0, y1) - r - 1)), int(math.ceil(max(y0, y1) + r + 1))
    for y in range(max(0, ya), min(c.h, yb + 1)):
        for x in range(max(0, xa), min(c.w, xb + 1)):
            if ll > 0:
                t = ((x - x0) * dx + (y - y0) * dy) / ll
                t = 0.0 if t < 0 else 1.0 if t > 1 else t
            else:
                t = 0.0
            d = math.hypot(x - (x0 + dx * t), y - (y0 + dy * t))
            cov = r + 0.5 - d
            if cov > 0:
                c.blend(x, y, resolve(color, x, y, phase), min(1.0, cov) * alpha)


def _soft_disc(c: Canvas, cx: float, cy: float, r: float, color: Color, phase: float = 0.0, alpha: float = 1.0) -> None:
    for y in range(max(0, int(cy - r - 1)), min(c.h, int(cy + r + 2))):
        for x in range(max(0, int(cx - r - 1)), min(c.w, int(cx + r + 2))):
            cov = r + 0.5 - math.hypot(x - cx, y - cy)
            if cov > 0:
                c.blend(x, y, resolve(color, x, y, phase), min(1.0, cov) * alpha)


def _glow_layer(c: Canvas, layer: Canvas, *, strength: float = 1.0) -> None:
    """Neon: every lit pixel of `layer` gets a soft halo on `c`, then a hot, whitish core."""
    w, h = c.w, c.h
    lb = layer.buf
    lit = [i for i in range(w * h) if lb[i * 3] or lb[i * 3 + 1] or lb[i * 3 + 2]]
    if not lit:
        return
    acc = [0.0] * (w * h * 3)
    kernel = ((1, 0, 0.34), (-1, 0, 0.34), (0, 1, 0.34), (0, -1, 0.34),
              (1, 1, 0.17), (1, -1, 0.17), (-1, 1, 0.17), (-1, -1, 0.17),
              (2, 0, 0.08), (-2, 0, 0.08), (0, 2, 0.08), (0, -2, 0.08))
    for i in lit:
        px, py = i % w, i // w
        r, g, b = lb[i * 3], lb[i * 3 + 1], lb[i * 3 + 2]
        for dx, dy, wt in kernel:
            qx, qy = px + dx, py + dy
            if 0 <= qx < w and 0 <= qy < h:
                j = (qy * w + qx) * 3
                wt *= strength
                acc[j] += r * wt
                acc[j + 1] += g * wt
                acc[j + 2] += b * wt
    cap = 0.42 * 255
    for i in range(w * h):
        j = i * 3
        if (acc[j] or acc[j + 1] or acc[j + 2]) and not (lb[j] or lb[j + 1] or lb[j + 2]):
            m = max(acc[j], acc[j + 1], acc[j + 2])
            f = cap / m if m > cap else 1.0
            c.add(i % w, i // w, (int(acc[j] * f), int(acc[j + 1] * f), int(acc[j + 2] * f)))
    for i in lit:
        j = i * 3
        c.set(i % w, i // w, lerp((lb[j], lb[j + 1], lb[j + 2]), WHITE, 0.35))


def _glow_segments(c: Canvas, segs: Sequence[tuple[str, Color]], font: Font, x: int, y: int, sc: int, phase: float) -> None:
    layer = Canvas(c.w, c.h)
    draw_segments(layer, segs, font, x, y, scale=sc, phase=phase)
    _glow_layer(c, layer)


# ====================================================================== clock data
CLOCK_STYLES = [
    "big", "small", "neon", "analog", "analog_seconds", "binary", "word",
    "date", "time_date", "countdown", "weather",
]
SECONDS_MODES = ["off", "dot", "fill"]
# Faces that keep the outer ring free for the seconds border.
BORDER_STYLES = ("big", "small", "neon", "time_date", "weather", "word")

WEEKDAYS = {
    "en": ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
    "pl": ["PON", "WTO", "ŚRO", "CZW", "PIĄ", "SOB", "NIE"],
}
WEEKDAYS_LONG = {
    "en": ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"],
    "pl": ["PONIEDZIAŁEK", "WTOREK", "ŚRODA", "CZWARTEK", "PIĄTEK", "SOBOTA", "NIEDZIELA"],
}
MONTHS = {
    "en": ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"],
    "pl": ["STY", "LUT", "MAR", "KWI", "MAJ", "CZE", "LIP", "SIE", "WRZ", "PAŹ", "LIS", "GRU"],
}
DAY_WORDS = {"en": ("DAY", "DAYS"), "pl": ("DZIEŃ", "DNI")}
NOW_WORDS = {"en": "NOW", "pl": "TERAZ"}
CAPTIONS = {"en": ("HRS:MIN", "MIN:SEC"), "pl": ("GODZ:MIN", "MIN:SEK")}


def parse_target(text: str, now: datetime) -> datetime | None:
    """'2026-12-24', '2026-12-24 18:00', '12-24' (every year), '24.12', '18:30' (every day)."""
    s = str(text or "").strip()
    if not s:
        return None
    tz = now.tzinfo
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d", "%d.%m.%Y %H:%M", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=tz)
        except ValueError:
            pass
    md = None
    if s.count("-") == 1 and ":" not in s:
        md = s.split("-")  # "12-24": month-day
    elif s.count(".") == 1 and ":" not in s:
        md = list(reversed(s.split(".")))  # "24.12": day.month
    if md is not None:
        try:
            month, day = int(md[0]), int(md[1])
            t = now.replace(month=month, day=day, hour=0, minute=0, second=0, microsecond=0)
        except ValueError:
            return None
        if t > now:
            return t
        try:
            return t.replace(year=now.year + 1)
        except ValueError:  # 29 Feb
            return t.replace(year=now.year + 1, day=28)
    try:
        hh, mm = (int(v) for v in s.split(":")[:2])
        t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        return t if t > now else t + timedelta(days=1)
    except ValueError:
        return None


def countdown_parts(now: datetime, target: datetime | None) -> tuple[str, int]:
    """('days'|'hours'|'minutes'|'done', remaining seconds)."""
    if target is None:
        return ("done", 0)
    left = int((target - now).total_seconds())
    if left <= 0:
        return ("done", 0)
    if left >= 86400:
        return ("days", left)
    if left >= 3600:
        return ("hours", left)
    return ("minutes", left)


def clock_ticks_every_second(style: str, seconds: str, now: datetime | None = None, target: datetime | None = None) -> bool:
    if style == "analog_seconds":
        return True
    if seconds in ("dot", "fill") and style in (*BORDER_STYLES, "analog", "binary"):
        return True
    if style == "countdown" and now is not None:
        return countdown_parts(now, target)[0] == "minutes"
    return False


# ====================================================================== clock pieces
def _border_points(w: int, h: int) -> list[tuple[int, int]]:
    """Edge pixels clockwise from the top centre."""
    if w < 2 or h < 2:
        return [(x, 0) for x in range(w)]
    mid = w // 2
    pts = [(x, 0) for x in range(mid, w)]
    pts += [(w - 1, y) for y in range(1, h)]
    pts += [(x, h - 1) for x in range(w - 2, -1, -1)]
    pts += [(0, y) for y in range(h - 2, 0, -1)]
    pts += [(x, 0) for x in range(0, mid)]
    return pts


def _seconds_border(c: Canvas, now: datetime, color: Color, mode: str, phase: float) -> None:
    pts = _border_points(c.w, c.h)
    n = len(pts)
    pos = (now.second + now.microsecond / 1e6) / 60.0 * n
    head = min(n - 1, int(pos))
    base = _concrete(color, phase)
    if mode == "fill":
        for i in range(head + 1):
            f = 0.3 + 0.7 * (i / max(1, head)) if head else 1.0
            x, y = pts[i]
            c.set(x, y, cscale(resolve(color, x, y, phase), f) if isinstance(color, str) else cscale(base, f))
    elif mode == "dot":
        for back, f in ((2, 0.18), (1, 0.45), (0, 1.0)):
            i = head - back
            if i >= 0:
                x, y = pts[i]
                c.set(x, y, cscale(resolve(color, x, y, phase), f))


# 7-segment style digits for the big clock: drawn at any size, crisp.
_SEGMENTS = {
    "0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc",
    "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg", "-": "g",
}


def _seg_cells(ch: str, dw: int, dh: int, t: int) -> list[tuple[int, int]]:
    segs = _SEGMENTS.get(ch, "")
    mid = (dh - t) // 2
    on: set[tuple[int, int]] = set()

    def rect(x: int, y: int, rw: int, rh: int) -> None:
        for yy in range(y, y + rh):
            for xx in range(x, x + rw):
                if 0 <= xx < dw and 0 <= yy < dh:
                    on.add((xx, yy))

    if ch == "1":
        # A centred stem with a small flag reads better than a lone right edge.
        sx = (dw - t) // 2 + max(1, t // 2)
        rect(sx, 0, t, dh)
        rect(sx - max(2, t), 0, max(2, t), t)
        on.discard((sx - max(2, t), 0))
        return sorted(on)
    if "a" in segs:
        rect(0, 0, dw, t)
    if "d" in segs:
        rect(0, dh - t, dw, t)
    if "g" in segs:
        rect(0, mid, dw, t)
    if "f" in segs:
        rect(0, 0, t, mid + t)
    if "b" in segs:
        rect(dw - t, 0, t, mid + t)
    if "e" in segs:
        rect(0, mid, t, dh - mid)
    if "c" in segs:
        rect(dw - t, mid, t, dh - mid)
    # Round the outer corners.
    for cx, cy in ((0, 0), (dw - 1, 0), (0, dh - 1), (dw - 1, dh - 1)):
        on.discard((cx, cy))
    return sorted(on)


_SEG_CACHE: dict[tuple[str, int, int, int], list[tuple[int, int]]] = {}


def _seg_digit(c: Canvas, ch: str, x: int, y: int, dw: int, dh: int, t: int, color: Color, phase: float) -> None:
    key = (ch, dw, dh, t)
    cells = _SEG_CACHE.get(key)
    if cells is None:
        cells = _SEG_CACHE[key] = _seg_cells(ch, dw, dh, t)
    for cx, cy in cells:
        px, py = x + cx, y + cy
        c.set(px, py, resolve(color, px, py, phase))


def _stroke(dw: int, dh: int) -> int:
    return max(1, round(min(dw, dh * 0.75) / 4.6))


def _big(c: Canvas, now: datetime, box: tuple[int, int, int, int], hc: Color, mc: Color, ac: Color, phase: float, *, thin: bool = False) -> None:
    x0, y0, bw, bh = box
    hh, mm = f"{now.hour:02d}", f"{now.minute:02d}"
    gap = max(1, round(min(bw, bh) / 15)) + (1 if thin else 0)
    # Two rows: HH over MM.
    dw2 = (bw - gap) // 2
    dh2 = (bh - gap) // 2
    dw2 = min(dw2, int(dh2 * 1.15))
    dh2 = min(dh2, int(dw2 * 1.7))
    # One row: HH:MM.
    colon = max(1, round(bh / 7))
    dh1 = bh
    dw1 = (bw - 2 * gap - 2 * gap - colon) // 4
    dw1 = min(dw1, int(dh1 * 0.72))
    dh1 = min(dh1, int(dw1 * 1.75))
    if dw2 * dh2 >= dw1 * dh1 * 0.9 and dw2 >= 3:
        t = max(1, min(dw2, dh2) // 12) if thin else _stroke(dw2, dh2)
        tw = 2 * dw2 + gap
        th = 2 * dh2 + gap
        x = x0 + (bw - tw) // 2
        y = y0 + (bh - th) // 2
        for row, (txt, col) in enumerate(((hh, hc), (mm, mc))):
            yy = y + row * (dh2 + gap)
            _seg_digit(c, txt[0], x, yy, dw2, dh2, t, col, phase)
            _seg_digit(c, txt[1], x + dw2 + gap, yy, dw2, dh2, t, col, phase)
        return
    dw1, dh1 = max(3, dw1), max(5, dh1)
    t = max(1, min(dw1, dh1) // 12) if thin else _stroke(dw1, dh1)
    colon = max(1, min(colon, t))
    tw = 4 * dw1 + 4 * gap + colon
    x = x0 + (bw - tw) // 2
    y = y0 + (bh - dh1) // 2
    _seg_digit(c, hh[0], x, y, dw1, dh1, t, hc, phase)
    _seg_digit(c, hh[1], x + dw1 + gap, y, dw1, dh1, t, hc, phase)
    cx = x + 2 * dw1 + 2 * gap
    mid = (dh1 - t) // 2
    for cy in (y + mid // 2 + t // 2 - colon // 2, y + dh1 - 1 - mid // 2 - t // 2 - (colon - 1) // 2):
        for yy in range(cy, cy + colon):
            for xx in range(cx, cx + colon):
                c.set(xx, yy, resolve(ac, xx, yy, phase))
    x2 = cx + colon + gap
    _seg_digit(c, mm[0], x2, y, dw1, dh1, t, mc, phase)
    _seg_digit(c, mm[1], x2 + dw1 + gap, y, dw1, dh1, t, mc, phase)


def _time_segs(now: datetime, hc: Color, mc: Color) -> list[tuple[str, Color]]:
    return [(f"{now.hour:02d}", hc), (":", hc), (f"{now.minute:02d}", mc)]


def _analog(c: Canvas, now: datetime, hc: Color, mc: Color, ac: Color, seconds: str, phase: float, second_hand: bool) -> None:
    w, h = c.w, c.h
    cx, cy = (w - 1) / 2, (h - 1) / 2
    r = min(w, h) / 2 - 0.5
    big = r >= 20
    for k in range(12):
        a = k * math.pi / 6
        sx, sy = math.sin(a), -math.cos(a)
        if k % 3 == 0:
            # Quarter marks: crisp blocks on the edge (2 px wide on even panels).
            length = 3 if big else 2
            thick = 2 if w % 2 == 0 else 1
            if k in (0, 6):
                x = int(cx - (thick - 1) / 2)
                y = 0 if k == 0 else h - length
                for yy in range(y, y + length):
                    for xx in range(x, x + thick):
                        c.set(xx, yy, resolve(ac, xx, yy, phase))
            else:
                y = int(cy - (thick - 1) / 2)
                x = w - length if k == 3 else 0
                for xx in range(x, x + length):
                    for yy in range(y, y + thick):
                        c.set(xx, yy, resolve(ac, xx, yy, phase))
        else:
            px, py = round(cx + sx * (r - 0.4)), round(cy + sy * (r - 0.4))
            col = _dim(ac, 0.75, phase)
            c.set(px, py, col)
            if big:
                _soft_disc(c, cx + sx * (r - 0.8), cy + sy * (r - 0.8), 0.8, col)
    if seconds == "fill" and not second_hand:
        frac = (now.second + now.microsecond / 1e6) / 60
        steps = max(60, int(2 * math.pi * r * 2))
        for i in range(int(steps * frac) + 1):
            a = i / steps * 2 * math.pi
            c.add(round(cx + math.sin(a) * (r - 0.0)), round(cy - math.cos(a) * (r - 0.0)), _dim(ac, 0.55, phase))
    minute = now.minute + now.second / 60
    ha = (now.hour % 12 + minute / 60) * math.pi / 6
    ma = minute * math.pi / 30
    _capsule(c, cx, cy, cx + math.sin(ha) * r * 0.52, cy - math.cos(ha) * r * 0.52, r * 0.075 + 0.25, hc, phase)
    _capsule(c, cx, cy, cx + math.sin(ma) * r * 0.82, cy - math.cos(ma) * r * 0.82, r * 0.045 + 0.2, mc, phase)
    sa = (now.second + (now.microsecond / 1e6 if second_hand else 0)) * math.pi / 30
    if second_hand:
        red = (255, 50, 40) if _concrete(ac, phase) != (255, 50, 40) else WHITE
        _capsule(c, cx - math.sin(sa) * r * 0.18, cy + math.cos(sa) * r * 0.18, cx + math.sin(sa) * r * 0.9, cy - math.cos(sa) * r * 0.9, 0.2 + r * 0.01, red, phase, 0.95)
        _soft_disc(c, cx, cy, max(0.9, r * 0.08), red, phase)
    elif seconds == "dot":
        _soft_disc(c, cx + math.sin(sa) * (r - 0.3), cy - math.cos(sa) * (r - 0.3), 0.6 if not big else 1.0, WHITE, phase)
    _soft_disc(c, cx, cy, max(0.7, r * 0.06), hc, phase)


def _binary(c: Canvas, now: datetime, hc: Color, mc: Color, ac: Color, with_seconds: bool, phase: float) -> None:
    cols = [(now.hour // 10, 2, hc), (now.hour % 10, 4, hc), (now.minute // 10, 3, mc), (now.minute % 10, 4, mc)]
    if with_seconds:
        cols += [(now.second // 10, 3, ac), (now.second % 10, 4, ac)]
    n = len(cols)
    pairs = n // 2
    best = None
    for cell in range(min(c.w, c.h), 0, -1):
        for gap in (max(1, cell // 3), 1):
            pair_gap = gap + max(1, cell // 3)
            tw = n * cell + (n - pairs) * gap + (pairs - 1) * pair_gap
            th = 4 * cell + 3 * gap
            if tw <= c.w and th <= c.h - 2:
                best = (cell, gap, pair_gap, tw, th)
                break
        if best:
            break
    if not best:
        return
    cell, gap, pair_gap, tw, th = best
    x = (c.w - tw) // 2
    y0 = (c.h - th) // 2
    for i, (value, bits, color) in enumerate(cols):
        for b in range(4):
            yy = y0 + (3 - b) * (cell + gap)
            on = b < bits and value >> b & 1
            if b >= bits:
                continue
            if on:
                for dy in range(cell):
                    for dx in range(cell):
                        if cell >= 4 and dx in (0, cell - 1) and dy in (0, cell - 1):
                            continue
                        px, py = x + dx, yy + dy
                        c.set(px, py, resolve(color, px, py, phase))
            else:
                # An unlit bit is a small dim dot: the grid stays readable without muddy blocks.
                d = 2 if cell >= 5 else 1
                o = (cell - d) // 2
                c.fill_rect(x + o, yy + o, d, d, _dim(color, 0.28, phase))
        x += cell + (gap if i % 2 == 0 else pair_gap)


_HOUR_WORDS = ["TWELVE", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN", "ELEVEN"]
_MIN_WORDS = {5: "FIVE", 10: "TEN", 15: "QUARTER", 20: "TWENTY", 25: "TWENTY FIVE", 30: "HALF"}


def time_words(now: datetime) -> list[tuple[str, str]]:
    """Time in English words, rounded down to five minutes: [(word, role)], role = m | link | h."""
    m5 = now.minute // 5 * 5
    hour = now.hour % 12
    if m5 == 0:
        return [(_HOUR_WORDS[hour], "h"), ("O'CLOCK", "link")]
    if m5 <= 30:
        words = [(w, "m") for w in _MIN_WORDS[m5].split()]
        return [*words, ("PAST", "link"), (_HOUR_WORDS[hour], "h")]
    words = [(w, "m") for w in _MIN_WORDS[60 - m5].split()]
    return [*words, ("TO", "link"), (_HOUR_WORDS[(hour + 1) % 12], "h")]


def _word(c: Canvas, now: datetime, box: tuple[int, int, int, int], hc: Color, mc: Color, ac: Color, phase: float) -> None:
    x0, y0, bw, bh = box
    words = time_words(now)
    role = {"h": hc, "m": mc, "link": ac}
    k = _k(c.w, c.h)
    dots = now.minute % 5
    # Minute dots in the corners (like a real word clock) need a 1 px frame.
    inner = (x0 + 2, y0 + 2, bw - 4, bh - 4) if dots and bw >= 20 and bh >= 14 else box
    chosen = None
    for name, sc in _options(("normal", "small", "tiny"), k, ""):
        f = FONTS[name]
        lines: list[list[tuple[str, Color]]] = [[]]
        for word, r in words:
            trial = lines[-1] + [(" ", BLACK), (word, role[r])] if lines[-1] else [(word, role[r])]
            if text_width(_segs_text(trial), f, sc) <= inner[2]:
                lines[-1] = trial
            else:
                lines.append([(word, role[r])])
        if any(text_width(_segs_text(ln), f, sc) > inner[2] for ln in lines):
            continue
        th = len(lines) * f.cap * sc + (len(lines) - 1) * max(1, sc)
        if th <= inner[3]:
            chosen = (name, sc, lines)
            break
    if chosen is None:
        return
    name, sc, lines = chosen
    st = [_Line([seg for seg in ln], [(name, sc)]) for ln in lines]
    _stack_in(c, st, inner, max_gap=3 * sc, phase=phase)
    corners = [(x0, y0), (x0 + bw - 1, y0), (x0 + bw - 1, y0 + bh - 1), (x0, y0 + bh - 1)]
    for i in range(dots):
        px, py = corners[i]
        c.set(px, py, resolve(ac, px, py, phase))


def _date_lines(now: datetime, lang: str, hc: Color, mc: Color, ac: Color, k: int) -> list[_Line]:
    wd = WEEKDAYS[lang][now.weekday()]
    mon = MONTHS[lang][now.month - 1]
    return [
        _Line([(wd, ac)], _options(("normal", "small", "tiny"), k, wd)),
        _Line([(str(now.day), hc)], _options(("big", "normal", "small"), k, str(now.day))),
        _Line([(mon, mc)], _options(("normal", "small", "tiny"), k, mon)),
    ]


def _date(c: Canvas, now: datetime, box: tuple[int, int, int, int], lang: str, hc: Color, mc: Color, ac: Color, phase: float) -> None:
    x0, y0, bw, bh = box
    k = _k(c.w, c.h)
    wd = WEEKDAYS[lang][now.weekday()]
    mon = MONTHS[lang][now.month - 1]
    if _wide(bw, bh) or bh < 24:
        stacks = [
            _Stack([_Line([(str(now.day), hc)], _options(("big", "normal", "small"), k, str(now.day)))]),
            _Stack([_Line([(wd, ac)], _options(("normal", "small", "tiny"), k, wd)), _Line([(mon, mc)], _options(("normal", "small", "tiny"), k, mon))]),
        ]
        _columns(c, stacks, box, gap=3 * k, phase=phase)
        return
    # A calendar leaf: a coloured header with the weekday, the day, the month.
    head_line = _Line([(wd, BLACK)], _options(("normal", "small", "tiny"), k, wd))
    while head_line.size()[0] > bw - 2 and head_line.downgrade():
        pass
    _, hh, _ = head_line.size()
    band = hh + 2 * max(1, k) + (1 if hh >= 7 else 0)
    band = min(band, bh // 3)
    acc = _concrete(ac, phase)
    for y in range(y0, y0 + band):
        for x in range(x0, x0 + bw):
            if (y == y0) and (x in (x0, x0 + bw - 1)):
                continue
            c.set(x, y, resolve(ac, x, y, phase) if isinstance(ac, str) else acc)
    # Dark text on a light band, light text on a dark one.
    lum = 0.3 * acc[0] + 0.59 * acc[1] + 0.11 * acc[2]
    head_line.segs = [(wd, BLACK if lum > 110 else WHITE)]
    st = _Stack([head_line])
    st.measure()
    _draw_stack(c, st, x0, y0, bw, band, max_gap=1, phase=phase)
    rest = [
        _Line([(str(now.day), hc)], _options(("big", "normal", "small"), k, str(now.day))),
        _Line([(mon, mc)], _options(("normal", "small", "tiny"), k, mon)),
    ]
    _stack_in(c, rest, (x0, y0 + band + 1, bw, bh - band - 1), min_gap=2, max_gap=4 * k, phase=phase)


def _time_date(c: Canvas, now: datetime, box: tuple[int, int, int, int], lang: str, hc: Color, mc: Color, ac: Color, phase: float) -> None:
    k = _k(c.w, c.h)
    wd = WEEKDAYS[lang][now.weekday()]
    mon = MONTHS[lang][now.month - 1]
    t = _time_segs(now, hc, mc)
    tt = _segs_text(t)
    date = f"{now.day} {mon}"
    if _wide(box[2], box[3]) or box[3] < 22:
        stacks = [
            _Stack([_Line(t, _options(("big", "normal", "small"), k, tt))]),
            _Stack([_Line([(wd, ac)], _options(("normal", "small", "tiny"), k, wd)), _Line([(date, mc)], _options(("normal", "small", "tiny"), k, date))]),
        ]
        if box[3] < 14:
            stacks[1] = _Stack([_Line([(wd, ac), (" ", ac), (str(now.day), mc)], _options(("small", "tiny"), k, wd))])
        _columns(c, stacks, box, gap=3 * k, phase=phase)
        return
    lines = [
        _Line(t, _options(("big", "normal", "small"), k, tt)),
        _Line([(wd, ac)], _options(("normal", "small", "tiny"), k, wd)),
        _Line([(date, mc)], _options(("normal", "small", "tiny"), k, date)),
    ]
    _stack_in(c, lines, box, min_gap=2, max_gap=3 * k, phase=phase)


def _small(c: Canvas, now: datetime, box: tuple[int, int, int, int], hc: Color, mc: Color, phase: float) -> None:
    k = _k(c.w, c.h)
    t = _time_segs(now, hc, mc)
    _stack_in(c, [_Line(t, _options(("normal", "small", "tiny"), k, _segs_text(t)))], box, phase=phase)


def _neon(c: Canvas, now: datetime, box: tuple[int, int, int, int], hc: Color, mc: Color, ac: Color, phase: float) -> None:
    """Thin tube digits with a halo; the layout of the big clock."""
    x0, y0, bw, bh = box
    layer = Canvas(c.w, c.h)
    _big(layer, now, (x0 + 1, y0 + 1, bw - 2, bh - 2), hc, mc, ac, phase, thin=True)
    _glow_layer(c, layer)


def _countdown(c: Canvas, now: datetime, box: tuple[int, int, int, int], target: datetime | None, label: str, lang: str, hc: Color, mc: Color, ac: Color, phase: float) -> None:
    k = _k(c.w, c.h)
    kind, left = countdown_parts(now, target)
    label = (label or "").strip().upper()
    lbl = [_Line([(label, ac)], _options(("normal", "small", "tiny"), k, label))] if label else []
    if kind == "done":
        word = label or NOW_WORDS.get(lang, "NOW")
        _stack_in(c, [_Line([(word, ac)], _options(("big", "normal", "small", "tiny"), k, word))], box, phase=phase)
        return
    if kind == "days":
        days = (target.date() - now.date()).days if target is not None else 0
        word = DAY_WORDS.get(lang, DAY_WORDS["en"])[0 if days == 1 else 1]
        num = str(days)
        main = _Line([(num, hc)], _options(("big", "normal", "small"), k, num))
        unit = _Line([(word, mc)], _options(("small", "tiny"), k, word))
    else:
        if kind == "hours":
            a, b, cap = f"{left // 3600}", f"{left % 3600 // 60:02d}", CAPTIONS.get(lang, CAPTIONS["en"])[0]
        else:
            a, b, cap = f"{left // 60}", f"{left % 60:02d}", CAPTIONS.get(lang, CAPTIONS["en"])[1]
        segs = [(a, hc), (":", hc), (b, mc)]
        main = _Line(segs, _options(("big", "normal", "small"), k, _segs_text(segs)))
        unit = _Line([(cap, mc)], _options(("small", "tiny"), k, cap))
    if _wide(box[2], box[3]) or box[3] < 22:
        stacks = [_Stack([main])]
        side = lbl + [unit]
        stacks.append(_Stack(side))
        _columns(c, stacks, box, gap=3 * k, phase=phase)
        return
    _stack_in(c, [*lbl, main, unit], box, min_gap=2, max_gap=4 * k, phase=phase)


def _weather(c: Canvas, now: datetime, box: tuple[int, int, int, int], weather: dict[str, Any] | None, hc: Color, mc: Color, ac: Color, phase: float) -> None:
    from .icons import WEATHER_ICONS, draw_icon, icon_size  # noqa: PLC0415

    x0, y0, bw, bh = box
    k = _k(c.w, c.h)
    weather = weather or {}
    icon = WEATHER_ICONS.get(str(weather.get("condition") or ""))
    temp = weather.get("temperature")
    try:
        value = float(temp) if temp not in (None, "") else None
    except (TypeError, ValueError):
        value = None
    if value is not None:
        ttext = f"{round(value)}°"
        if ttext == "-0°":
            ttext = "0°"
        tcol: Color = temperature_color(value) if weather.get("auto_color", True) else ac
    else:
        ttext, tcol = "--°", _dim(ac, 0.7, phase)
    t = _time_segs(now, hc, mc)
    tt = _segs_text(t)
    big_icon = bh >= 26 or (_wide(bw, bh) and bh >= 13)
    isz = icon_size(icon, True) if icon and big_icon else (icon_size(icon) if icon else 0)
    iscale = max(1, k) if icon else 1
    if _wide(bw, bh) or bh < 22:
        # icon | temperature | time
        temp_st = _Stack([_Line([(ttext, tcol)], _options(("big", "normal", "small"), k, ttext))])
        time_st = _Stack([_Line(t, _options(("big", "normal", "small"), k, tt))])
        temp_st.fit(bw, bh, 1)
        time_st.fit(bw, bh, 1)
        icon_w = isz * iscale if icon else 0
        while True:
            tw_ = temp_st.measure()[0]
            mw_ = time_st.measure()[0]
            total = icon_w + (2 if icon else 0) + tw_ + 4 * k + mw_
            if total <= bw:
                break
            if not time_st.lines[0].downgrade() and not temp_st.lines[0].downgrade():
                if icon_w and isz == 12:
                    isz = 7
                    icon_w = 7 * iscale
                    continue
                break
        gap = max(3, min(8, (bw - total) // 3 + 4 * k))
        total = icon_w + (2 if icon else 0) + tw_ + gap + mw_
        x = x0 + (bw - total) // 2
        if icon:
            draw_icon(c, icon, x, y0 + (bh - icon_w) // 2, scale=iscale, big=isz == 12)
            x += icon_w + 2
        _draw_stack(c, temp_st, x, y0, tw_, bh, max_gap=1, phase=phase)
        x += tw_ + gap
        _draw_stack(c, time_st, x, y0, mw_, bh, max_gap=1, phase=phase)
        return
    # Square: the time on top, then the icon and the temperature side by side.
    time_line = _Line(t, _options(("normal", "small", "tiny"), k, tt))
    st = _Stack([time_line])
    st.fit(bw, bh, 1)
    _, th = st.measure()
    temp_line = _Line([(ttext, tcol)], _options(("big", "normal", "small"), k, ttext))
    icon_w = isz * iscale if icon else 0
    room = bw - icon_w - (k if icon else 0)
    while temp_line.size()[0] > room and temp_line.downgrade():
        pass
    if temp_line.size()[0] > room and icon and isz == 12:
        isz, icon_w = 7, 7 * iscale
        room = bw - icon_w - 2 * k
        temp_line.choice = 0
        while temp_line.size()[0] > room and temp_line.downgrade():
            pass
    tw_, tth, ttop = temp_line.size()
    row_h = max(icon_w, tth)
    spare = bh - th - row_h
    gap_top = max(1, spare // 3)
    y_time = y0 + gap_top
    _draw_stack(c, st, x0, y_time, bw, th, max_gap=1, phase=phase)
    y_row = y_time + th + max(2, spare - 2 * gap_top)
    y_row = min(y_row, y0 + bh - row_h)
    sep = (2 * k if room - tw_ >= 2 * k else k) if icon else 0
    total = icon_w + sep + tw_
    x = x0 + (bw - total) // 2
    if icon:
        draw_icon(c, icon, x, y_row + (row_h - icon_w) // 2, scale=iscale, big=isz == 12)
        x += icon_w + sep
    tf, tsc = temp_line.font()
    draw_segments(c, temp_line.segs, tf, x, y_row + (row_h - tth) // 2 - ttop, scale=tsc, phase=phase)


def _tiny_stack(c: Canvas, now: datetime, style: str, target: datetime | None, lang: str, hc: Color, mc: Color, ac: Color, phase: float) -> None:
    """Date or countdown on a small square panel: two stacked lines, no extras."""
    if style == "date":
        mon = MONTHS[lang][now.month - 1]
        lines = [_Line([(str(now.day), hc)], _options(("big", "normal", "small"), 1, str(now.day))),
                 _Line([(mon, mc)], _options(("small", "tiny"), 1, mon))]
    else:
        kind, left = countdown_parts(now, target)
        if kind == "days" and target is not None:
            num, unit = str((target.date() - now.date()).days), "D"
        elif kind == "hours":
            num, unit = str(left // 3600), "H"
        elif kind == "minutes":
            num, unit = str(max(1, left // 60)), "MIN"
        else:
            num, unit = NOW_WORDS.get(lang, "NOW"), ""
        lines = [_Line([(num, hc)], _options(("big", "normal", "small", "tiny"), 1, num))]
        if unit:
            lines.append(_Line([(unit, mc)], _options(("small", "tiny"), 1, unit)))
    _stack_in(c, lines, (0, 0, c.w, c.h), max_gap=2, phase=phase)


def clock_frame(
    now: datetime,
    w: int = 32,
    h: int = 32,
    *,
    style: str = "big",
    hours_color: Color = WHITE,
    minutes_color: Color = DEFAULT_MINUTES,
    accent_color: Color = DEFAULT_ACCENT,
    bg: RGB = BLACK,
    seconds: str = "off",
    lang: str = "en",
    label: str = "",
    target: datetime | None = None,
    weather: dict[str, Any] | None = None,
) -> Canvas:
    """Any clock face for the moment `now` on a w x h panel."""
    lang = lang if lang in WEEKDAYS else "en"
    if style not in CLOCK_STYLES:
        style = "big"
    seconds = seconds if seconds in SECONDS_MODES else "off"
    hc = _color(hours_color, WHITE)
    mc = _color(minutes_color, DEFAULT_MINUTES)
    ac = _color(accent_color, DEFAULT_ACCENT)
    c = Canvas(w, h, solid(bg, BLACK))
    phase = (now.minute * 60 + now.second) / 3600.0
    border = seconds in ("dot", "fill") and style in BORDER_STYLES and w >= 12 and h >= 8
    inset = 2 if border else (1 if min(w, h) >= 16 else 0)
    if style == "big" and not border:
        inset = 1 if min(w, h) >= 24 else 0
    box = (inset, inset, w - 2 * inset, h - 2 * inset)
    small_square = not _wide(w, h) and min(w, h) < 24
    if small_square and style in ("time_date", "word", "weather"):
        style = "big"  # nothing else is readable on a 16x16 panel
    if small_square and style in ("date", "countdown"):
        _tiny_stack(c, now, style, target, lang, hc, mc, ac, phase)
    elif style in ("analog", "analog_seconds") and _wide(w, h) and w >= 2 * h:
        dial = Canvas(h, h, solid(bg, BLACK))
        _analog(dial, now, hc, mc, ac, seconds, phase, style == "analog_seconds")
        k = _k(w, h)
        wd = WEEKDAYS[lang][now.weekday()]
        t = _time_segs(now, hc, mc)
        side = _Stack([_Line(t, _options(("big", "normal", "small"), k, _segs_text(t)))])
        if h >= 20:
            sub = f"{wd} {now.day}"
            side.lines.append(_Line([(sub, ac)], _options(("normal", "small", "tiny"), k, sub)))
        side.fit(w - h - 4, h - 2, 2)
        sw, _ = side.measure()
        gap = max(3, min(8, (w - h - sw) // 3))
        x = (w - (h + gap + sw)) // 2
        c.blit(dial, x, 0)
        _draw_stack(c, side, x + h + gap, 1, sw, h - 2, max_gap=3 * k, phase=phase)
    elif style == "big":
        _big(c, now, box, hc, mc, ac, phase)
    elif style == "small":
        _small(c, now, box, hc, mc, phase)
    elif style == "neon":
        _neon(c, now, box, hc, mc, ac, phase)
    elif style in ("analog", "analog_seconds"):
        _analog(c, now, hc, mc, ac, seconds, phase, style == "analog_seconds")
    elif style == "binary":
        _binary(c, now, hc, mc, ac, seconds in ("dot", "fill"), phase)
    elif style == "word":
        _word(c, now, box, hc, mc, ac, phase)
    elif style == "date":
        _date(c, now, (0, 0, w, h) if h >= 24 and not _wide(w, h) else box, lang, hc, mc, ac, phase)
    elif style == "time_date":
        _time_date(c, now, box, lang, hc, mc, ac, phase)
    elif style == "countdown":
        _countdown(c, now, box, target, label, lang, hc, mc, ac, phase)
    elif style == "weather":
        _weather(c, now, box, weather, hc, mc, ac, phase)
    if border:
        _seconds_border(c, now, ac, seconds, phase)
    return c


# ====================================================================== pictures
def _is_pixel_art(img: Any, w: int, h: int) -> bool:
    if img.width <= 2 * w and img.height <= 2 * h:
        return True
    colors = img.getcolors(64) if img.width * img.height <= 512 * 512 else None
    return colors is not None


def _resample_to(img: Any, size: tuple[int, int], pixel_art: bool) -> Any:
    from PIL import Image  # noqa: PLC0415

    if pixel_art:
        return img.resize(size, Image.Resampling.NEAREST)
    if img.width < size[0] or img.height < size[1]:
        return img.resize(size, Image.Resampling.BICUBIC)
    # Box-reduce large pictures first, then Lanczos for the last step: sharp without aliasing.
    return img.resize(size, Image.Resampling.LANCZOS, reducing_gap=2.0)


def _fit(img: Any, w: int, h: int, fit: str, bg: RGB, pixel_art: bool, pan: tuple[float, float] = (0.0, 0.0)) -> Any:
    from PIL import Image  # noqa: PLC0415

    if fit == "stretch":
        return _resample_to(img, (w, h), pixel_art)
    k = max(w / img.width, h / img.height) if fit == "cover" else min(w / img.width, h / img.height)
    nw, nh = max(1, round(img.width * k)), max(1, round(img.height * k))
    if fit == "cover":
        # Crop the source to the panel's aspect first (keeps the resample exact).
        cw = min(img.width, max(1, round(w / k)))
        ch = min(img.height, max(1, round(h / k)))
        left = (img.width - cw) / 2 * (1 + max(-1.0, min(1.0, pan[0])))
        top = (img.height - ch) / 2 * (1 + max(-1.0, min(1.0, pan[1])))
        img = img.crop((round(left), round(top), round(left) + cw, round(top) + ch))
        return _resample_to(img, (w, h), pixel_art)
    pic = _resample_to(img, (nw, nh), pixel_art)
    out = Image.new("RGB", (w, h), bg)
    out.paste(pic, ((w - nw) // 2, (h - nh) // 2))
    return out


def _enhance(pic: Any, *, brightness: float, contrast: float, saturation: float, hue_shift: int, photo: bool) -> Any:
    from PIL import ImageEnhance, ImageFilter  # noqa: PLC0415

    if photo:
        # Tiny screens flatten photos: a light sharpen and a little extra colour help them read.
        pic = pic.filter(ImageFilter.UnsharpMask(radius=1.0, percent=45, threshold=2))
        saturation *= 1.18
        contrast *= 1.06
    if abs(brightness - 1.0) > 1e-3:
        pic = ImageEnhance.Brightness(pic).enhance(max(0.0, brightness))
    if abs(contrast - 1.0) > 1e-3:
        pic = ImageEnhance.Contrast(pic).enhance(max(0.0, contrast))
    if abs(saturation - 1.0) > 1e-3:
        pic = ImageEnhance.Color(pic).enhance(max(0.0, saturation))
    shift = int(round((hue_shift % 360) / 360 * 256)) % 256
    if shift:
        hh, ss, vv = pic.convert("HSV").split()
        hh = hh.point(lambda v: (v + shift) % 256)
        from PIL import Image  # noqa: PLC0415

        pic = Image.merge("HSV", (hh, ss, vv)).convert("RGB")
    return pic


def image_to_frames(
    raw: bytes,
    w: int,
    h: int,
    *,
    fit: str = "cover",
    rotate: int = 0,
    zoom: float = 1.0,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
    mirror: bool = False,
    brightness: float = 1.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    hue_shift: int = 0,
    frame_step: int = 1,
    max_frames: int = 120,
    bg: RGB = BLACK,
) -> list[tuple[bytes, int]]:
    """A still or animated picture (PNG, JPEG, GIF, WebP...) as panel frames with durations (ms).

    fit: cover (fill, crop), contain (whole picture, bars) or stretch. rotate: degrees
    clockwise. zoom >= 1 crops into the picture; pan_x / pan_y (-1..1) move the crop.
    hue_shift turns every colour (degrees). frame_step keeps every Nth frame.
    """
    from PIL import Image, ImageOps, ImageSequence  # noqa: PLC0415

    bg = solid(bg, BLACK)
    fit = fit if fit in ("cover", "contain", "stretch") else "cover"
    try:
        img = Image.open(io.BytesIO(raw))
    except Exception as err:  # noqa: BLE001 - any decoder error means "not a picture"
        raise ValueError("not a picture Pillow can read") from err
    frames: list[tuple[bytes, int]] = []
    step = max(1, int(frame_step or 1))
    max_frames = max(1, int(max_frames or 1))
    pending_ms = 0
    pixel_art: bool | None = None
    for index, src in enumerate(ImageSequence.Iterator(img)):
        duration = int(src.info.get("duration", img.info.get("duration", 100)) or 100)
        duration = max(20, duration)
        if index % step:
            if frames:
                frames[-1] = (frames[-1][0], frames[-1][1] + duration)
            else:
                pending_ms += duration
            continue
        if len(frames) >= max_frames:
            break
        rgba = src.convert("RGBA")
        base = Image.new("RGBA", rgba.size, (*bg, 255))
        base.alpha_composite(rgba)
        pic = base.convert("RGB")
        rot = int(rotate or 0) % 360
        if rot in (90, 180, 270):
            pic = pic.transpose({90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[rot])
        elif rot:
            pic = pic.rotate(-rot, Image.Resampling.BICUBIC, expand=True, fillcolor=bg)
        if mirror:
            pic = ImageOps.mirror(pic)
        z = float(zoom or 1.0)
        px, py = max(-1.0, min(1.0, float(pan_x or 0))), max(-1.0, min(1.0, float(pan_y or 0)))
        if z > 1.0:
            cw, ch = max(1, round(pic.width / z)), max(1, round(pic.height / z))
            cx = (pic.width - cw) / 2 * (1 + px)
            cy = (pic.height - ch) / 2 * (1 + py)
            pic = pic.crop((round(cx), round(cy), round(cx) + cw, round(cy) + ch))
            px = py = 0.0
        if pixel_art is None:
            pixel_art = _is_pixel_art(pic, w, h)
        pic = _fit(pic, w, h, fit, bg, pixel_art, (px, py))
        pic = _enhance(
            pic,
            brightness=float(brightness or 0) if brightness is not None else 1.0,
            contrast=float(contrast) if contrast is not None else 1.0,
            saturation=float(saturation) if saturation is not None else 1.0,
            hue_shift=int(hue_shift or 0),
            photo=not pixel_art,
        )
        data = pic.tobytes()
        if frames and frames[-1][0] == data:
            frames[-1] = (data, frames[-1][1] + duration + pending_ms)
        else:
            frames.append((data, duration + pending_ms))
        pending_ms = 0
    if not frames:
        raise ValueError("the picture has no frames")
    return frames


# ====================================================================== now playing
NOWPLAYING_STYLES = ["art", "art_progress", "art_title", "vinyl", "bars"]

_ART_CACHE: dict[tuple[Any, ...], tuple[Any, Canvas]] = {}


def _art_canvas(art: Any, w: int, h: int) -> Canvas:
    """The cover scaled to w x h (cover fit), cached per picture and size."""
    key = (id(art), getattr(art, "size", None), w, h)
    hit = _ART_CACHE.get(key)
    if hit is not None and hit[0] is art:
        return hit[1]
    from PIL import Image  # noqa: PLC0415

    img = art.convert("RGB") if getattr(art, "mode", "RGB") != "RGB" else art
    pixel = _is_pixel_art(img, w, h)
    pic = _fit(img, w, h, "cover", BLACK, pixel)
    pic = _enhance(pic, brightness=1.0, contrast=1.0, saturation=1.0, hue_shift=0, photo=not pixel)
    canvas = Canvas.from_image(pic if isinstance(pic, Image.Image) else pic)
    if len(_ART_CACHE) > 12:
        _ART_CACHE.clear()
    _ART_CACHE[key] = (art, canvas)
    return canvas


def dominant_color(art: Any) -> RGB:
    """The most characterful colour of a cover, pushed to full brightness for LEDs."""
    if art is None:
        return (200, 60, 255)
    key = ("dom", id(art), getattr(art, "size", None))
    hit = _ART_CACHE.get(key)
    if hit is not None and hit[0] is art:
        return hit[1]  # type: ignore[return-value]
    import colorsys  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    small = art.convert("RGB").resize((24, 24), Image.Resampling.BOX)
    q = small.quantize(colors=8, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette() or []
    best, best_score = (200, 60, 255), -1.0
    for count, idx in q.getcolors() or []:
        r, g, b = pal[idx * 3 : idx * 3 + 3]
        hh, ss, vv = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        score = count * (0.15 + ss) * (0.2 + vv)
        if ss > 0.18 and vv > 0.15 and score > best_score:
            best, best_score = hsv(hh, max(0.65, ss), 1.0), score
    if best_score < 0:
        best = (230, 230, 240)
    _ART_CACHE[key] = (art, best)  # type: ignore[assignment]
    return best


def _placeholder(w: int, h: int, t: float = 0.0) -> Canvas:
    """No cover: a deep violet-to-blue gradient with a soft music note."""
    from .icons import BIG_ICONS, ICONS  # noqa: PLC0415

    c = Canvas(w, h)
    top, bottom = (40, 10, 70), (5, 25, 70)
    for y in range(h):
        row = lerp(top, bottom, y / max(1, h - 1))
        c.fill_rect(0, y, w, 1, row)
    side = min(w, h)
    rows = BIG_ICONS["music"] if side >= 14 else ICONS["music"]
    n = len(rows)
    sc = max(1, (side * 2 // 3) // n)
    sz = n * sc
    x0, y0 = (w - sz) // 2, (h - sz) // 2
    note = (255, 140, 230)
    for yy, row in enumerate(rows):
        for xx, ch in enumerate(row):
            if ch == ".":
                continue
            col = lerp(note, (140, 170, 255), yy / n)
            c.fill_rect(x0 + xx * sc, y0 + yy * sc, sc, sc, col)
    return c


def _art_or_placeholder(art: Any, w: int, h: int) -> Canvas:
    if art is None:
        return _placeholder(w, h)
    return _art_canvas(art, w, h).copy()


def _caption(info: dict[str, Any]) -> str:
    title = str(info.get("title") or "").strip()
    artist = str(info.get("artist") or "").strip()
    if title and artist:
        return f"{artist} - {title}"
    return title or artist or str(info.get("album") or "").strip()


def _scroll_text(c: Canvas, text: str, box: tuple[int, int, int, int], t: float, color: Color, *, font: str = "normal", speed: float = 14.0, pause: float = 1.2, scale: int = 1) -> None:
    """One line in the box: centred if it fits, otherwise a seamless loop driven by time."""
    x0, y0, bw, bh = box
    f = FONTS[font]
    if not text or bw <= 0:
        return
    sc = max(1, scale)
    while sc > 1 and f.height * sc > bh:
        sc -= 1
    mask = text_mask_rows(text, f, sc)
    tw = len(mask[0]) if mask and mask[0] else 0
    top, bottom = used_rows(text, f)
    if bottom >= f.cap and f.cap < f.height:
        # Descenders present: centre the whole cell so they do not hit the edge.
        y = y0 + (bh - f.height * sc + 1) // 2
    else:
        y = y0 + (bh - (bottom - top + 1) * sc) // 2 - top * sc
    if tw <= bw:
        draw_text(c, text, f, x0 + (bw - tw) // 2, y, color, scale=sc)
        return
    speed *= sc
    period = tw + max(10 * sc, bw // 2)
    travel = (t * speed) % (period + pause * speed)
    off = 0 if travel < pause * speed else int(travel - pause * speed)
    layer = Canvas(bw, c.h)
    layer.mask(mask, -off, y, color)
    layer.mask(mask, -off + period, y, color)
    for yy in range(max(0, y0), min(c.h, y0 + bh)):
        for xx in range(bw):
            px = layer.get(xx, yy)
            if px != BLACK:
                c.set(x0 + xx, yy, px)


def _pause_mark(c: Canvas) -> None:
    s = max(1, min(c.w, c.h) // 32)
    bw, bh, gap = 2 * s, 5 * s, s
    x0 = c.w - (2 * bw + gap) - 2 * s
    y0 = 2 * s
    c.fill_rect(x0 - s, y0 - s, 2 * bw + gap + 2 * s, bh + 2 * s, BLACK)
    c.fill_rect(x0, y0, bw, bh, WHITE)
    c.fill_rect(x0 + bw + gap, y0, bw, bh, WHITE)


def _progress(info: dict[str, Any]) -> float | None:
    try:
        pos = float(info.get("position"))
        dur = float(info.get("duration"))
    except (TypeError, ValueError):
        return None
    if dur <= 0:
        return None
    return max(0.0, min(1.0, pos / dur))


def _progress_bar(c: Canvas, y: int, frac: float | None, color: RGB, x0: int = 0, width: int | None = None) -> None:
    width = c.w - x0 if width is None else width
    c.fill_rect(x0, y, width, 1, (45, 45, 50))
    if frac is None:
        return
    fill = frac * width
    full = int(fill)
    c.fill_rect(x0, y, full, 1, color)
    if full < width:
        c.blend(x0 + full, y, color, fill - full)


def _vinyl(w: int, h: int, art: Any, t: float, playing: bool) -> Canvas:
    c = Canvas(w, h)
    side = min(w, h)
    cx, cy = (w - 1) / 2 if w == h else (side - 1) / 2, (h - 1) / 2
    r = side / 2 - 0.3
    label_r = r * 0.42
    angle = (t * 2 * math.pi * 0.3) if playing else 0.0
    lab = None
    if art is not None:
        d = max(4, int(label_r * 2 + 2))
        lab = _art_canvas(art, d, d)
        lab_c = (d - 1) / 2
    dom = dominant_color(art) if art is not None else (255, 100, 200)
    ca, sa = math.cos(-angle), math.sin(-angle)
    for y in range(max(0, int(cy - r - 1)), min(h, int(cy + r + 2))):
        for x in range(max(0, int(cx - r - 1)), min(w, int(cx + r + 2))):
            dx, dy = x - cx, y - cy
            d = math.hypot(dx, dy)
            cov = r + 0.5 - d
            if cov <= 0:
                continue
            if d <= label_r + 0.35:
                if d < max(0.6, r * 0.05):
                    col = (10, 10, 12)
                elif lab is not None:
                    sx = dx * ca - dy * sa + lab_c
                    sy = dx * sa + dy * ca + lab_c
                    col = lab.get(min(lab.w - 1, max(0, round(sx))), min(lab.h - 1, max(0, round(sy))))
                else:
                    a = math.atan2(dy, dx) + angle
                    col = lerp(dom, WHITE, 0.25) if math.cos(a) > 0 else cscale(dom, 0.8)
            else:
                a = math.atan2(dy, dx)
                groove = 0.5 + 0.5 * math.cos(d * 2.6)
                # A fixed sheen: light from the top-left catches the grooves.
                sheen = max(0.0, math.cos(2 * (a + math.pi / 4))) ** 3
                v = 22 + 10 * groove + 70 * sheen * (0.6 + 0.4 * groove)
                col = (int(v), int(v), int(v * 1.08))
                if d > r - 0.9:
                    col = (60, 60, 66)
            c.blend(x, y, col, min(1.0, cov))
    if w >= 2 * h:
        return c
    # Tone arm from the top-right corner.
    if side >= 24:
        ax, ay = w - 2.5, 1.5
        hx, hy = cx + r * 0.55, cy - r * 0.05
        _capsule(c, ax, ay, ax - 0.5, ay + r * 0.55, 0.45, (190, 190, 200))
        _capsule(c, ax - 0.5, ay + r * 0.55, hx, hy + r * 0.3, 0.45, (190, 190, 200))
        _soft_disc(c, ax, ay, 1.2, (120, 120, 130))
    return c


def _bars(w: int, h: int, top: int, art: Any, t: float, playing: bool) -> Canvas:
    c = Canvas(w, h)
    dom = dominant_color(art)
    tip = lerp(dom, WHITE, 0.55)
    deep = cscale(dom, 0.8)
    area_h = h - top
    bw = max(1, w // 16)
    gap = 1
    n = max(4, (w + gap) // (bw + gap))
    total = n * bw + (n - 1) * gap
    x0 = (w - total) // 2

    def level(i: int, tt: float) -> float:
        if not playing:
            return 0.12 + 0.05 * math.sin(i * 1.7)
        f = i / max(1, n - 1)
        bass = 0.75 - 0.35 * f
        v = (
            0.42 * (0.5 + 0.5 * math.sin(tt * (5.1 + 1.3 * i % 3) + i * 1.9))
            + 0.33 * (0.5 + 0.5 * math.sin(tt * (8.3 + 0.7 * (i % 5)) + i * 0.7))
            + 0.25 * (0.5 + 0.5 * math.sin(tt * 2.2 + i * 2.6))
        )
        return max(0.08, min(1.0, 0.15 + 1.05 * v * bass + 0.2 * (1 - f) * (0.5 + 0.5 * math.sin(tt * 9.0))))

    for i in range(n):
        lv = level(i, t)
        peak = max([lv] + [level(i, t - k * 0.12) - 0.07 * k for k in range(1, 6)])
        hgt = max(1, round(lv * (area_h - 2)))
        x = x0 + i * (bw + gap)
        for k in range(hgt):
            y = h - 1 - k
            col = lerp(deep, dom, k / max(1, area_h * 0.5)) if k < area_h * 0.5 else lerp(dom, tip, (k - area_h * 0.5) / max(1, area_h * 0.5))
            c.fill_rect(x, y, bw, 1, col)
        py = h - 1 - max(hgt, round(peak * (area_h - 2)))
        if py >= top and playing:
            c.fill_rect(x, py, bw, 1, (235, 235, 245))
    return c


def now_playing_frame(info: dict[str, Any], art: Any, w: int, h: int, *, style: str = "art_progress", t: float = 0.0) -> Canvas:
    """One frame of the "now playing" screen. info: title, artist, album, state, position, duration (s)."""
    style = style if style in NOWPLAYING_STYLES else "art_progress"
    state = str(info.get("state") or "")
    playing = state == "playing"
    paused = state == "paused"
    idle = state in ("", "off", "idle", "standby", "unavailable", "unknown") and not info.get("title")
    caption = _caption(info)
    frac = _progress(info)
    dom = dominant_color(art)
    wide = _wide(w, h)
    k = _k(w, h)

    if style == "vinyl":
        c = _vinyl(w, h, art, t, playing)
        if wide:
            side = min(w, h)
            _scroll_text(c, caption, (side + 2, 0, w - side - 3, h), t, WHITE, font="normal" if h >= 10 else "small")
    elif style == "bars":
        tf = "normal" if h >= 24 and w >= 24 else "small"
        band = (FONTS[tf].height * k + 2) if not wide else 0
        if wide:
            side = h
            c = Canvas(w, h)
            bars = _bars(w - side - 1, h, 0, art, t, playing)
            c.blit(_art_or_placeholder(art, side, side), 0, 0)
            c.blit(bars, side + 1, 0)
        else:
            c = _bars(w, h, band + 1, art, t, playing)
            _scroll_text(c, caption, (0, 0, w, band), t, lerp(dom, WHITE, 0.6), font=tf, scale=k)
    elif style == "art_title":
        if wide:
            side = h
            c = Canvas(w, h)
            c.blit(_art_or_placeholder(art, side, side), 0, 0)
            _scroll_text(c, caption, (side + 2, 0, w - side - 2, h - 2), t, WHITE, font="normal" if h >= 12 else "small")
            _progress_bar(c, h - 1, frac, dom, side + 2, w - side - 2)
        else:
            tf = "normal" if h >= 24 else "small"
            band = FONTS[tf].height * k + 1
            art_h = h - band - 1
            c = Canvas(w, h)
            c.blit(_art_or_placeholder(art, w, art_h), 0, 0)
            _progress_bar(c, art_h, frac, lerp(dom, WHITE, 0.3))
            _scroll_text(c, caption, (0, art_h + 1, w, band), t, WHITE, font=tf, scale=k)
    else:
        if wide:
            side = h
            c = Canvas(w, h)
            c.blit(_art_or_placeholder(art, side, side), 0, 0)
            bottom = h - (2 if style == "art_progress" else 0)
            _scroll_text(c, caption, (side + 2, 0, w - side - 2, bottom), t, WHITE, font="normal" if h >= 12 else "small")
            if style == "art_progress":
                _progress_bar(c, h - 1, frac, dom, side + 2, w - side - 2)
        else:
            c = _art_or_placeholder(art, w, h)
            if style == "art_progress":
                # A dark line under a bright one keeps the bar readable on any cover.
                c.fill_rect(0, h - 2, w, 1, BLACK)
                _progress_bar(c, h - 1, frac, WHITE)
    if paused or (idle and style != "bars"):
        c.fade(0.55)
        if paused:
            _pause_mark(c)
    return c


__all__ = [
    "CLOCK_STYLES",
    "NOWPLAYING_STYLES",
    "SECONDS_MODES",
    "clock_frame",
    "clock_ticks_every_second",
    "countdown_parts",
    "dominant_color",
    "draw_segments",
    "draw_text",
    "image_to_frames",
    "marquee",
    "now_playing_frame",
    "parse_target",
    "stops_color",
    "temperature_color",
    "text_pages",
    "time_words",
    "wrap_lines",
]
