"""Built-in 32x32 pictures and small animations for the gallery.

All artwork is original and drawn in code. Shapes are built as sets of pixels
("masks") from simple maths (discs, polygons, strokes, rings), then painted
either flat or shaded with a short tone ramp lit from the top left, which gives
the soft 3D look of hand-made pixel art. The background stays black (LEDs off)
unless a picture needs a sky.

Pictures are built on first use and cached for the life of the process, so
importing this module is cheap. Every entry is stored at 32x32 and converted to
other panel sizes on request with ``fit_frame``.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from .canvas import BLACK, RGB, WHITE, Canvas, fit_frame, frame_to_b64, gradient, lerp, scale

N = 32  # native size of every gallery picture
C = 15.5  # centre of the panel in pixel coordinates

Pts = set[tuple[int, int]]

CATEGORIES: list[dict[str, str]] = [
    {"id": "weather", "name": "Weather", "icon": "mdi:weather-partly-cloudy"},
    {"id": "nature", "name": "Nature", "icon": "mdi:flower"},
    {"id": "animals", "name": "Animals", "icon": "mdi:paw"},
    {"id": "food", "name": "Food", "icon": "mdi:food-apple"},
    {"id": "home", "name": "Home & tech", "icon": "mdi:home-lightbulb"},
    {"id": "love", "name": "Love & faces", "icon": "mdi:emoticon-happy"},
    {"id": "holidays", "name": "Holidays", "icon": "mdi:gift"},
    {"id": "symbols", "name": "Symbols & icons", "icon": "mdi:star-four-points"},
    {"id": "space", "name": "Space", "icon": "mdi:rocket-launch"},
]


# ================================================================ colour ramps
def tones(base: RGB, n: int = 4) -> list[RGB]:
    """n tones from shadow to highlight around base (shadows lean cool, lights warm)."""
    below = 1 if n <= 3 else 2
    above = max(1, n - 1 - below)
    dark = lerp(scale(base, 0.32), (20, 10, 50), 0.25)
    light = lerp(base, (255, 250, 228), 0.6)
    out = [lerp(base, dark, j / below) for j in range(below, 0, -1)]
    out.append(base)
    out += [lerp(base, light, j / above) for j in range(1, above + 1)]
    return out


# Shared ramps
YELLOW_FACE = tones((255, 196, 30), 5)
GOLD = tones((240, 175, 25), 5)
LEAF = tones((70, 190, 60), 4)
SNOW_T = tones((225, 235, 250), 4)
SILVER = tones((165, 170, 185), 4)
WOOD = tones((150, 95, 45), 4)
SKIN = tones((255, 200, 50), 5)
FEAT: RGB = (85, 40, 12)  # facial features on yellow faces
GLINT: RGB = (255, 255, 255)


# ====================================================================== masks
def region(test: Callable[[int, int], bool], box: tuple[int, int, int, int] = (0, 0, N, N)) -> Pts:
    x0, y0, x1, y1 = box
    return {(x, y) for y in range(max(0, y0), min(N, y1)) for x in range(max(0, x0), min(N, x1)) if test(x, y)}


def _box(cx: float, cy: float, rx: float, ry: float) -> tuple[int, int, int, int]:
    return (int(cx - rx) - 1, int(cy - ry) - 1, int(cx + rx) + 2, int(cy + ry) + 2)


def ellipse(cx: float, cy: float, rx: float, ry: float) -> Pts:
    return region(lambda x, y: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0, _box(cx, cy, rx, ry))


def disc(cx: float, cy: float, r: float) -> Pts:
    return ellipse(cx, cy, r, r)


def rect(x: int, y: int, w: int, h: int) -> Pts:
    return {(i, j) for j in range(max(0, y), min(N, y + h)) for i in range(max(0, x), min(N, x + w))}


def rrect(x: int, y: int, w: int, h: int, r: float = 2) -> Pts:
    """Rounded rectangle covering pixels x..x+w-1, y..y+h-1."""
    x1, y1 = x + w - 1, y + h - 1

    def test(px: int, py: int) -> bool:
        dx = max(x + r - px, 0, px - (x1 - r))
        dy = max(y + r - py, 0, py - (y1 - r))
        return dx * dx + dy * dy <= r * r + 0.5

    return region(test, (x, y, x + w, y + h))


def poly(points: Sequence[tuple[float, float]]) -> Pts:
    """Pixels whose centre lies inside the polygon (even-odd rule)."""
    out: Pts = set()
    ys = [p[1] for p in points]
    n = len(points)
    for y in range(max(0, math.floor(min(ys))), min(N, math.ceil(max(ys)) + 1)):
        py = y + 0.0013
        cross = []
        for i in range(n):
            x1, y1 = points[i]
            x2, y2 = points[(i + 1) % n]
            if (y1 <= py) != (y2 <= py):
                cross.append(x1 + (py - y1) * (x2 - x1) / (y2 - y1))
        cross.sort()
        for a, b in zip(cross[::2], cross[1::2], strict=False):
            for x in range(max(0, math.ceil(a - 0.0007)), min(N, math.floor(b + 0.0007) + 1)):
                out.add((x, y))
    return out


def stroke(x0: float, y0: float, x1: float, y1: float, r: float) -> Pts:
    """A capsule: every pixel within r of the segment."""
    dx, dy = x1 - x0, y1 - y0
    ll = dx * dx + dy * dy or 1e-9

    def test(x: int, y: int) -> bool:
        t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / ll))
        ex, ey = x - (x0 + dx * t), y - (y0 + dy * t)
        return ex * ex + ey * ey <= r * r

    return region(test, (int(min(x0, x1) - r) - 1, int(min(y0, y1) - r) - 1, int(max(x0, x1) + r) + 2, int(max(y0, y1) + r) + 2))


def path(points: Sequence[tuple[float, float]], r: float) -> Pts:
    out: Pts = set()
    for a, b in zip(points, points[1:], strict=False):
        out |= stroke(a[0], a[1], b[0], b[1], r)
    return out


def _angle_in(a: float, a0: float, a1: float) -> bool:
    a %= 360
    a0 %= 360
    a1 %= 360
    return a0 <= a <= a1 if a0 <= a1 else (a >= a0 or a <= a1)


def ring(cx: float, cy: float, r0: float, r1: float, a0: float | None = None, a1: float | None = None) -> Pts:
    """Annulus between radii r0 and r1; optional arc from a0 to a1 degrees (0 = right, 90 = down)."""

    def test(x: int, y: int) -> bool:
        d = math.hypot(x - cx, y - cy)
        if not r0 <= d <= r1:
            return False
        if a0 is None or a1 is None:
            return True
        return _angle_in(math.degrees(math.atan2(y - cy, x - cx)), a0, a1)

    return region(test, _box(cx, cy, r1, r1))


def heart(cx: float, cy: float, s: float, rot: float = 0.0) -> Pts:
    """Classic heart curve, about 2.3*s wide; cy is the centre of the lobes' circle."""
    ca, sa = math.cos(math.radians(rot)), math.sin(math.radians(rot))

    def test(x: int, y: int) -> bool:
        dx, dy = x - cx, y - cy
        u = (dx * ca + dy * sa) / s
        v = -(-dx * sa + dy * ca) / s
        q = u * u + v * v - 1
        return q * q * q - u * u * v * v * v <= 0

    return region(test, _box(cx, cy, 1.4 * s, 1.4 * s))


def star_points(cx: float, cy: float, r1: float, r2: float, n: int = 5, rot: float = -90) -> list[tuple[float, float]]:
    pts = []
    for i in range(n * 2):
        a = math.radians(rot + i * 180 / n)
        r = r1 if i % 2 == 0 else r2
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def rotate(points: Iterable[tuple[float, float]], cx: float, cy: float, deg: float) -> list[tuple[float, float]]:
    ca, sa = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [(cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca) for x, y in points]


def mirror_x(pts: Pts) -> Pts:
    return {(N - 1 - x, y) for x, y in pts}


def sym(pts: Pts) -> Pts:
    return pts | mirror_x(pts)


def shift(pts: Pts, dx: int, dy: int) -> Pts:
    return {(x + dx, y + dy) for x, y in pts if 0 <= x + dx < N and 0 <= y + dy < N}


def edge(pts: Pts) -> Pts:
    """Pixels of pts that touch a pixel outside (4-neighbours)."""
    return {(x, y) for x, y in pts if not {(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)} <= pts}


def around(pts: Pts, diagonal: bool = False) -> Pts:
    """Pixels just outside pts (an outline drawn around a shape)."""
    nb = ((1, 0), (-1, 0), (0, 1), (0, -1)) + (((1, 1), (1, -1), (-1, 1), (-1, -1)) if diagonal else ())
    out = {(x + dx, y + dy) for x, y in pts for dx, dy in nb}
    return {p for p in out - pts if 0 <= p[0] < N and 0 <= p[1] < N}


def cmap(rows: Sequence[str], x0: int | None = None, y0: int | None = None) -> dict[str, Pts]:
    """A character map as {char: pixels}; centred on the panel unless x0/y0 are given."""
    w = max(len(r) for r in rows)
    x0 = (N - w) // 2 if x0 is None else x0
    y0 = (N - len(rows)) // 2 if y0 is None else y0
    out: dict[str, Pts] = {}
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch not in ". ":
                out.setdefault(ch, set()).add((x0 + i, y0 + j))
    return out


# =================================================================== painting
LIGHT = (-0.55, -0.83)  # direction towards the light: top left


def _components(pts: Pts) -> list[Pts]:
    left = set(pts)
    comps = []
    while left:
        seed = left.pop()
        comp = {seed}
        stack = [seed]
        while stack:
            x, y = stack.pop()
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q in left:
                    left.discard(q)
                    comp.add(q)
                    stack.append(q)
        comps.append(comp)
    return comps


def _depth(comp: Pts) -> dict[tuple[int, int], int]:
    """Distance (in pixels) from the outside, 1 on the border."""
    depth = {p: 1 for p in edge(comp)}
    frontier = list(depth)
    d = 1
    while frontier:
        d += 1
        nxt = []
        for x, y in frontier:
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q in comp and q not in depth:
                    depth[q] = d
                    nxt.append(q)
        frontier = nxt
    return depth


def fill(
    cv: Canvas,
    pts: Pts,
    col: RGB | Sequence[RGB],
    *,
    light: tuple[float, float] = LIGHT,
    soft: float = 0.42,
    rim: float = 0.18,
    bias: float = 0.0,
    outline: RGB | None = None,
    whole: bool = False,
) -> None:
    """Paint pts flat (an RGB tuple) or shaded with a ramp (a list of tones, dark to light).

    Shading treats each connected part as a rounded lump lit from `light`;
    `whole=True` shades all parts as one lump.
    """
    if not pts:
        return
    if isinstance(col, tuple):
        for x, y in pts:
            cv.set(x, y, col)
        if outline is not None:
            for x, y in edge(pts):
                cv.set(x, y, outline)
        return
    ramp = list(col)
    n = len(ramp)
    lx, ly = light
    for comp in [pts] if whole else _components(pts):
        xs = [p[0] for p in comp]
        ys = [p[1] for p in comp]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        rx, ry = (max(xs) - min(xs)) / 2 + 1, (max(ys) - min(ys)) / 2 + 1
        depth = _depth(comp)
        for x, y in comp:
            d = (x - cx) / rx * lx + (y - cy) / ry * ly
            e = depth[(x, y)]
            v = 0.55 + bias + soft * d + 0.05 * (min(e, 4) - 1)
            if e == 1 and d < 0.1:
                v -= rim
            i = max(0, min(n - 1, round(v * (n - 1))))
            cv.set(x, y, ramp[i])
    if outline is not None:
        for x, y in edge(pts):
            cv.set(x, y, outline)


def dots(cv: Canvas, points: Iterable[tuple[int, int]], col: RGB) -> None:
    for x, y in points:
        cv.set(x, y, col)


def sky(cv: Canvas, stops: Sequence[RGB], y0: int = 0, y1: int = N) -> None:
    """A vertical gradient background between rows y0 and y1."""
    for y in range(y0, y1):
        cv.hline(0, N - 1, y, gradient(stops, (y - y0) / max(1, y1 - y0 - 1)))


def stars(cv: Canvas, points: Iterable[tuple[int, int, int]]) -> None:
    """Background stars as (x, y, brightness 0..255)."""
    for x, y, b in points:
        cv.set(x, y, (b, b, min(255, b + 20)))


def _rng(seed: int) -> Callable[[], float]:
    """A tiny deterministic random generator (pictures look the same on every start)."""
    state = [seed * 2654435761 % 4294967296 or 1]

    def nxt() -> float:
        state[0] = (1103515245 * state[0] + 12345) % 2147483648
        return state[0] / 2147483648

    return nxt


# =================================================================== registry
_ENTRIES: list[tuple[str, str, str, Callable[[], Canvas | list[Canvas]], int | list[int]]] = []


def pic(gid: str, name: str, category: str, ms: int | list[int] = 0) -> Callable[[Callable[[], Any]], Callable[[], Any]]:
    """Register a picture maker: it returns a Canvas, or a list of Canvas frames."""

    def deco(fn: Callable[[], Any]) -> Callable[[], Any]:
        _ENTRIES.append((gid, name, category, fn, ms))
        return fn

    return deco


# ==================================================================== weather
CLOUD_T = tones((205, 215, 235), 4)
STORM_T = tones((120, 125, 150), 4)


def cloud_pts(dx: float = 0, dy: float = 0, k: float = 1.0) -> Pts:
    """A fluffy cloud about 24x14 px, centred unless shifted."""
    parts = (
        disc(9.5 * k + dx + 15.5 * (1 - k), 18 * k + dy + 15.5 * (1 - k), 4.6 * k),
        disc(15.5 + dx, 13.5 * k + dy + 15.5 * (1 - k), 6.6 * k),
        disc(21.8 * k + dx + 15.5 * (1 - k), 16.5 * k + dy + 15.5 * (1 - k), 5.2 * k),
        rrect(round(5 * k + dx + 15.5 * (1 - k)), round(17 * k + dy + 15.5 * (1 - k)), round(22 * k), round(6 * k), 2.6 * k),
    )
    out: Pts = set()
    for p in parts:
        out |= p
    return out


def sun_disc(cv: Canvas, cx: float, cy: float, r: float, glow: float = 0.5) -> None:
    cv.glow(cx, cy, r * 2.0, (255, 110, 0), glow)
    fill(cv, disc(cx, cy, r), tones((255, 200, 30), 5), soft=0.35)


@pic("sun", "Sun", "weather", 260)
def sun() -> list[Canvas]:
    frames = []
    for k in range(4):
        cv = Canvas()
        cv.glow(C, C, 16, (255, 100, 0), 0.35)
        rays: Pts = set()
        for i in range(8):
            a = i * 45
            longer = (i % 2 == 0) == (k < 2)
            reach = 15.2 if longer else 12.6
            if k in (1, 3):
                reach = 13.9
            base = rotate([(C - 2.3, C - 9.2), (C + 2.3, C - 9.2), (C, C - reach)], C, C, a)
            rays |= poly(base)
        fill(cv, rays, [(255, 120, 0), (255, 160, 10), (255, 205, 40)], soft=0.5, rim=0)
        fill(cv, disc(C, C, 8.2), tones((255, 200, 30), 5), soft=0.35)
        frames.append(cv)
    return frames


@pic("cloud", "Cloud", "weather")
def cloud() -> Canvas:
    cv = Canvas()
    fill(cv, shift(cloud_pts(), 0, 0), CLOUD_T)
    return cv


@pic("partly_cloudy", "Sun and cloud", "weather")
def partly_cloudy() -> Canvas:
    cv = Canvas()
    cx, cy = 20, 11
    rays: Pts = set()
    for i in range(8):
        rays |= poly(rotate([(cx - 1.6, cy - 7.4), (cx + 1.6, cy - 7.4), (cx, cy - 11)], cx, cy, i * 45))
    cv.glow(cx, cy, 12, (255, 110, 0), 0.4)
    fill(cv, rays, [(255, 130, 0), (255, 190, 30)], rim=0)
    fill(cv, disc(cx, cy, 6.2), tones((255, 200, 30), 5), soft=0.35)
    pts = cloud_pts(-3, 6)
    for x, y in around(pts):
        cv.set(x, y, BLACK)
    fill(cv, pts, CLOUD_T)
    return cv


def _rain_frame(k: int, flakes: bool) -> Canvas:
    cv = Canvas()
    rnd = _rng(7 if flakes else 3)
    cols = [4, 8, 12, 16, 20, 24, 28] if not flakes else [5, 10, 15, 20, 25, 7, 13, 18, 23]
    for i, x in enumerate(cols):
        y0 = int(rnd() * 12)
        if flakes:
            y = 17 + (y0 + k * 3 + i * 5) % 15
            xx = x + (1 if (k + i) % 4 < 2 else 0)
            b = (230, 240, 255)
            cv.set(xx, y, b)
            if i % 3 == 0:
                for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cv.set(xx + ddx, y + ddy, (150, 180, 230))
        else:
            y = 18 + (y0 + k * 3) % 12
            cv.set(x, y, (120, 200, 255))
            cv.set(x, y - 1, (40, 110, 230))
            cv.set(x, y - 2, (20, 50, 140))
    pts = cloud_pts(0, -6)
    fill(cv, pts, CLOUD_T if flakes else tones((165, 175, 200), 4))
    return cv


@pic("rain", "Rain", "weather", 150)
def rain() -> list[Canvas]:
    return [_rain_frame(k, False) for k in range(4)]


@pic("snow", "Snow", "weather", 320)
def snow() -> list[Canvas]:
    return [_rain_frame(k, True) for k in range(5)]


@pic("storm", "Thunderstorm", "weather", [110, 80, 140, 900])
def storm() -> list[Canvas]:
    frames = []
    bolt = poly([(17, 15), (11, 24), (15, 24), (12, 31), (21, 21), (17, 21), (20, 15)])
    for k in (1, 2, 3, 0):
        cv = Canvas()
        flash = k in (1, 3)
        for i, x in enumerate((5, 9, 23, 27, 13)):
            y = 19 + (i * 5 + k * 3) % 11
            cv.set(x, y, (100, 170, 255))
            cv.set(x, y - 1, (30, 80, 180))
        if flash:
            cv.glow(16, 23, 10, (255, 230, 120), 0.5 if k == 1 else 0.3)
            fill(cv, bolt, [(255, 200, 0), (255, 240, 80), (255, 255, 220)] if k == 1 else [(220, 150, 0), (255, 210, 40)])
        fill(cv, cloud_pts(0, -6), tones((150, 150, 185), 4) if flash else STORM_T)
        frames.append(cv)
    return frames


@pic("rainbow", "Rainbow", "weather")
def rainbow() -> Canvas:
    cv = Canvas()
    bands = [(255, 30, 30), (255, 130, 0), (255, 225, 0), (40, 210, 50), (30, 150, 255), (110, 60, 230)]
    for i, c in enumerate(bands):
        fill(cv, ring(C, 25, 13.6 - i * 1.55, 15.2 - i * 1.55, 180, 360), c)
    left = disc(4.5, 24, 3.6) | disc(8.5, 23, 4) | rrect(1, 24, 12, 4, 1.8)
    fill(cv, left, CLOUD_T)
    fill(cv, mirror_x(left), CLOUD_T)
    return cv


MOON_T = tones((235, 225, 190), 4)


@pic("moon_phases", "Moon phases", "weather", 450)
def moon_phases() -> list[Canvas]:
    frames = []
    cx, cy, r = C, C, 11.5
    craters = [(11.5, 11.5, 2.2), (19, 18, 2.6), (13, 20, 1.5), (20, 10, 1.3)]
    for k in range(8):
        cv = Canvas()
        th = ((k + 4) % 8) * math.pi / 4
        lit: Pts = set()
        dark: Pts = set()
        for x, y in disc(cx, cy, r):
            nx, ny = (x - cx) / r, (y - cy) / r
            edge_x = math.sqrt(max(0.0, 1 - ny * ny))
            on = nx > math.cos(th) * edge_x if th <= math.pi else nx < math.cos(th - math.pi) * edge_x
            (lit if on else dark).add((x, y))
        fill(cv, dark, (28, 30, 44))
        fill(cv, lit, MOON_T, light=(0.0, -0.3), soft=0.25, rim=0.25)
        for ccx, ccy, cr in craters:
            for p in disc(ccx, ccy, cr) & lit:
                cv.set(*p, (165, 158, 135))
            for p in disc(ccx - 0.6, ccy - 0.6, cr * 0.55) & lit:
                cv.set(*p, (190, 182, 155))
        frames.append(cv)
    return frames


@pic("night", "Starry night", "weather", 380)
def night() -> list[Canvas]:
    frames = []
    moon = disc(12, 15, 9.5) - disc(16.5, 12, 8.2)
    sparkles = [(24, 6, 0), (27, 17, 1), (20, 26, 2), (6, 4, 3), (28, 27, 0), (17, 3, 2)]
    tiny = [(3, 26, 120), (9, 29, 90), (30, 10, 110), (22, 14, 80), (14, 28, 70), (1, 11, 90), (26, 2, 100)]
    for k in range(4):
        cv = Canvas()
        stars(cv, tiny)
        cv.glow(10, 16, 13, (80, 90, 160), 0.35)
        fill(cv, moon, tones((250, 220, 120), 4), soft=0.3)
        for x, y, ph in sparkles:
            big = (k + ph) % 4 == 0
            mid = (k + ph) % 4 in (1, 3)
            cv.set(x, y, (255, 255, 230))
            if big or mid:
                arm = (255, 230, 150) if big else (120, 110, 80)
                for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cv.set(x + ddx, y + ddy, arm)
            if big:
                for ddx, ddy in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                    cv.set(x + ddx, y + ddy, (110, 100, 70))
        frames.append(cv)
    return frames


@pic("snowflake", "Snowflake", "weather")
def snowflake() -> Canvas:
    cv = Canvas()
    pts: Pts = set()
    for i in range(6):
        a = math.radians(-90 + i * 60)
        ex, ey = C + 13.5 * math.cos(a), C + 13.5 * math.sin(a)
        pts |= stroke(C, C, ex, ey, 0.85)
        for rr, ln in ((6.5, 3.8), (10.5, 2.8)):
            bx, by = C + rr * math.cos(a), C + rr * math.sin(a)
            for side in (-1, 1):
                b = a + side * math.radians(55)
                pts |= stroke(bx, by, bx + ln * math.cos(b), by + ln * math.sin(b), 0.7)
    cv.glow(C, C, 15, (40, 90, 200), 0.3)
    fill(cv, pts, [(90, 160, 255), (160, 215, 255), (235, 250, 255)], soft=0.6, rim=0, whole=True)
    fill(cv, disc(C, C, 2.2), (255, 255, 255))
    return cv


@pic("umbrella", "Umbrella", "weather")
def umbrella() -> Canvas:
    cv = Canvas()
    cy, rx, ry = 16, 14, 12
    canopy = ellipse(C, cy, rx, ry) - region(lambda x, y: y > cy)
    for i in range(5):
        canopy -= ellipse(C - rx + 2.8 + i * 5.6, cy + 0.6, 2.6, 1.7)
    reds: Pts = set()
    for x, y in canopy:
        half = rx * math.sqrt(max(0.01, 1 - ((y - cy) / ry) ** 2))
        u = max(-1.0, min(1.0, (x - C) / half))
        if int((math.asin(u) / math.pi + 0.5) * 5 - 1e-9) % 2 == 0:
            reds.add((x, y))
    fill(cv, reds, tones((230, 35, 50), 4), whole=True, soft=0.5)
    fill(cv, canopy - reds, tones((240, 240, 248), 4)[1:], whole=True, soft=0.5)
    fill(cv, rect(15, cy - ry - 2, 1, 3), (190, 195, 210))
    handle = rect(15, cy, 2, 11) | ring(12.5, 27, 2.2, 3.6, 0, 180)
    fill(cv, handle, (200, 140, 75))
    fill(cv, {p for p in handle if p[0] == 16 and p[1] < 27}, (140, 90, 45))
    return cv


# ===================================================================== nature
@pic("tree", "Tree", "nature")
def tree() -> Canvas:
    cv = Canvas()
    fill(cv, ellipse(C, 29, 11, 2), tones((40, 120, 40), 3))
    trunk = poly([(13.5, 30), (14.5, 19), (16.5, 19), (17.5, 30)]) | poly([(12, 30), (15, 26), (19, 30)])
    fill(cv, trunk, WOOD)
    crown = disc(C, 10.5, 8.5) | disc(9, 14.5, 6.5) | disc(22, 14.5, 6.5) | disc(C, 17, 6)
    fill(cv, crown, tones((45, 160, 55), 5), soft=0.5)
    for cx, cy, r in ((12, 8, 2.2), (8, 13, 1.8), (17, 7, 1.6), (13, 13, 1.6)):
        for p in disc(cx, cy, r) & crown:
            cv.set(*p, (120, 215, 80))
    for cx, cy, r in ((21, 18, 2), (16, 20, 1.6), (25, 15, 1.4)):
        for p in disc(cx, cy, r) & crown:
            cv.set(*p, (25, 100, 40))
    for ax, ay in ((10, 17), (19, 11), (24, 13), (14, 20), (8, 11)):
        cv.set(ax, ay, (235, 40, 40))
        cv.set(ax + 1, ay, (200, 20, 30))
        cv.set(ax, ay + 1, (170, 15, 25))
        cv.set(ax + 1, ay + 1, (150, 10, 20))
        cv.set(ax, ay, (255, 120, 110))
    return cv


TULIP = [
    "T..T..T",
    "TT.T.TT",
    "TTTTTTT",
    "TTTTTTT",
    "TTTTTTT",
    ".TTTTT.",
    "..TTT..",
]


@pic("flowers", "Tulips", "nature")
def flowers() -> Canvas:
    cv = Canvas()
    heads = [(7, 9, (235, 40, 50)), (15.5, 5, (255, 200, 20)), (24, 10, (245, 90, 190))]
    stems: Pts = set()
    for hx, hy, _ in heads:
        stems |= stroke(hx, hy + 6, hx + (C - hx) * 0.3, 30, 0.6)
    leaves = poly([(9, 30), (4, 20), (11, 25)]) | poly([(22, 30), (27, 21), (20, 25)]) | poly([(15, 30), (12, 21), (17, 26)])
    fill(cv, stems, tones((50, 160, 50), 3), whole=True)
    fill(cv, leaves, LEAF)
    for hx, hy, col in heads:
        fill(cv, cmap(TULIP, round(hx - 3.5), hy)["T"], tones(col, 5), soft=0.45)
    fill(cv, rect(2, 30, 28, 2), tones((40, 120, 40), 3))
    return cv


@pic("sunflower", "Sunflower", "nature")
def sunflower() -> Canvas:
    cv = Canvas()
    cx, cy = C, 12
    stem = stroke(C, 19, 15.5, 31, 0.9)
    fill(cv, stem, tones((50, 150, 50), 3), whole=True)
    fill(cv, poly([(15, 26), (8, 21), (5, 23), (10, 27)]), LEAF)
    fill(cv, poly([(16, 24), (23, 19), (26, 21), (21, 25)]), LEAF)
    petals: Pts = set()
    for i in range(12):
        a = math.radians(i * 30)
        ca, sa = math.cos(a), math.sin(a)

        def test(x: int, y: int, ca: float = ca, sa: float = sa) -> bool:
            u = (x - cx) * ca + (y - cy) * sa - 7.8
            v = -(x - cx) * sa + (y - cy) * ca
            return (u / 3.6) ** 2 + (v / 2.0) ** 2 <= 1

        petals |= region(test, (0, 0, N, 24))
    fill(cv, petals, tones((255, 200, 20), 5), whole=True, soft=0.5)
    core = disc(cx, cy, 5.2)
    fill(cv, core, tones((120, 65, 25), 4), soft=0.5)
    for x, y in core:
        if (x + y) % 2 == 0 and (x, y) not in edge(core):
            cv.set(x, y, scale(cv.get(x, y), 0.65))
    return cv


@pic("cactus", "Cactus", "nature")
def cactus() -> Canvas:
    cv = Canvas()
    body = stroke(C, 6.5, C, 24, 3.6)
    arms = path([(12, 18), (8, 18), (8, 11)], 2.1) | path([(19, 15), (23.5, 15), (23.5, 9)], 2.1)
    g = tones((60, 170, 70), 5)
    fill(cv, arms, g)
    fill(cv, body, g, soft=0.5)
    for x, y in body:
        if x in (14, 17) and 5 < y < 23:
            cv.set(x, y, scale(cv.get(x, y), 0.72))
    for x, y in ((13, 9), (18, 12), (13, 15), (18, 18), (13, 21), (8, 13), (23, 11), (18, 7)):
        cv.set(x, y, (230, 240, 200))
    flower = disc(C, 3.5, 2.2)
    fill(cv, flower, tones((255, 90, 160), 3))
    cv.set(15, 3, (255, 220, 60))
    cv.set(16, 3, (255, 220, 60))
    fill(cv, rect(8, 23, 16, 3), tones((205, 100, 55), 4))
    fill(cv, poly([(9.5, 26), (22.5, 26), (20.5, 31.5), (11.5, 31.5)]), tones((185, 85, 45), 4))
    return cv


@pic("mushroom", "Mushroom", "nature")
def mushroom() -> Canvas:
    cv = Canvas()
    stem = poly([(12, 15), (19, 15), (20.8, 28), (10.2, 28)])
    fill(cv, stem, tones((235, 220, 195), 4))
    fill(cv, ellipse(C, 15.5, 11, 1.8), tones((200, 170, 140), 3))
    cap = ellipse(C, 15, 14, 11) - region(lambda x, y: y > 15)
    fill(cv, cap, tones((225, 40, 35), 5), soft=0.5)
    for sx, sy, r in ((10, 9, 2.2), (18.5, 6.5, 2.4), (23.5, 11.5, 1.8), (14.5, 12.5, 1.4), (5, 13, 1.3), (25, 7, 1.0)):
        fill(cv, disc(sx, sy, r) & cap, tones((245, 240, 230), 3), soft=0.4)
    grass = set()
    for gx in range(3, 29):
        h = 1 + ((gx * 7) % 5 == 0) + ((gx * 3) % 4 == 0)
        grass |= rect(gx, 29 - h, 1, h + 1)
    fill(cv, grass, tones((50, 160, 50), 3), whole=True)
    return cv


@pic("mountains", "Mountain sunset", "nature")
def mountains() -> Canvas:
    cv = Canvas()
    sky(cv, [(25, 10, 70), (120, 30, 110), (255, 80, 70), (255, 170, 70)], 0, 21)
    cv.glow(21, 17, 12, (255, 180, 60), 0.6)
    fill(cv, disc(21, 17, 4.8), (255, 230, 150))
    back = poly([(-1, 21), (7, 8), (12, 13), (19, 6), (26, 12), (32, 9), (32, 24), (-1, 24)])
    fill(cv, back, tones((110, 70, 150), 4), light=(0.8, -0.6))
    snow_caps = poly([(4.5, 11.5), (7, 8), (9.5, 11), (8, 12.5), (6.5, 11)]) | poly([(16.5, 9), (19, 6), (21.6, 8.5), (20, 10), (18, 9)])
    fill(cv, snow_caps & back, [(220, 190, 220), (255, 225, 235)], light=(0.8, -0.6))
    front = poly([(-1, 32), (-1, 22), (5, 17), (10, 22), (17, 14), (24, 21), (29, 18), (32, 20), (32, 32)])
    fill(cv, front, tones((55, 35, 85), 4), light=(0.8, -0.6))
    for x in range(N):
        for y in range(28, N):
            if (x * 5 + y * 3) % 7 == 0:
                cv.set(x, y, (40, 25, 60))
    return cv


@pic("waves", "Waves", "nature", 140)
def waves() -> list[Canvas]:
    frames = []
    layers = [  # base row, amplitude, period, px per frame, colour ramp, foam
        (14, 0.8, 16, 2, (30, 90, 170), (120, 190, 240)),
        (19, 1.2, 16, -2, (20, 70, 150), (150, 210, 250)),
        (25, 1.8, 32, 4, (10, 50, 120), (220, 245, 255)),
    ]
    for k in range(8):
        cv = Canvas()
        sky(cv, [(60, 130, 230), (150, 200, 250), (255, 220, 170)], 0, 15)
        cv.glow(23, 8, 8, (255, 200, 80), 0.6)
        fill(cv, disc(23, 8, 3.2), (255, 240, 170))
        for base, amp, period, speed, col, foam in layers:
            for x in range(N):
                top = base + amp * math.sin(2 * math.pi * (x + speed * k) / period)
                t0 = math.ceil(top)
                for y in range(t0, N):
                    depth = (y - top) / 8
                    cv.set(x, y, lerp(col, scale(col, 0.55), depth))
                cv.set(x, t0, foam)
                if amp > 1.5 and math.cos(2 * math.pi * (x + speed * k) / period) > 0.3:
                    cv.set(x, t0 + 1, lerp(foam, col, 0.5))
        frames.append(cv)
    return frames


@pic("clover", "Four-leaf clover", "nature")
def clover() -> Canvas:
    cv = Canvas()
    cx, cy = C, 13.5
    fill(cv, path([(C, 15), (17, 22), (20, 29)], 0.8), tones((50, 150, 50), 3), whole=True)
    for i, a in enumerate((0, 90, 180, 270)):
        ra = math.radians(a - 45)
        hx, hy = cx + 6.2 * math.cos(ra), cy + 6.2 * math.sin(ra)
        leaf = heart(hx, hy, 4.4, rot=a + 135)
        fill(cv, leaf, tones((50 + i * 6, 175, 60), 5), soft=0.5)
        for t in range(1, 5):
            cv.set(round(cx + t * 1.2 * math.cos(ra)), round(cy + t * 1.2 * math.sin(ra)), (150, 230, 120))
    return cv


@pic("campfire", "Campfire", "nature", 110)
def campfire() -> list[Canvas]:
    frames = []
    logs = [stroke(5, 28.5, 26, 24.5, 1.8), stroke(5, 24.5, 26, 28.5, 1.8)]
    sparks = [(12, 0.0), (19, 0.35), (15, 0.7), (21, 0.15)]
    for k in range(4):
        cv = Canvas()
        cv.glow(C, 23, 15, (255, 80, 0), 0.45 + 0.08 * (k % 2))
        for i, lg in enumerate(logs):
            fill(cv, lg, WOOD)
            end = (5, 28.5) if i == 0 else (5, 24.5)
            fill(cv, disc(end[0], end[1], 1.6), tones((215, 170, 110), 3))
        layers = [
            (11.0, 8.0, (230, 40, 0)),
            (8.5, 6.0, (255, 120, 0)),
            (5.5, 4.0, (255, 200, 40)),
            (3.0, 2.2, (255, 250, 200)),
        ]
        for j, (height, width, col) in enumerate(layers):
            pts: Pts = set()
            for y in range(int(25 - height * 1.6), 26):
                hgt = (25 - y) / (height * 1.6)
                if hgt < 0 or hgt > 1:
                    continue
                wob = 1.6 * math.sin(2 * math.pi * (k / 4 + hgt * 0.9 + j * 0.13)) * hgt
                half = width * math.sqrt(max(0.0, 1 - hgt)) * (1 - 0.3 * hgt)
                for x in range(N):
                    if abs(x - (C + wob)) <= half:
                        pts.add((x, y))
            fill(cv, pts, col)
        for sx, ph in sparks:
            p = (k / 4 + ph) % 1
            y = 12 - p * 11
            x = sx + math.sin(p * 6 + ph * 9) * 1.2
            cv.add(round(x), round(y), (255, 180, 60), 1 - p)
        frames.append(cv)
    return frames


# ==================================================================== animals
@pic("cat", "Cat", "animals")
def cat() -> Canvas:
    cv = Canvas()
    fur = tones((240, 140, 40), 5)
    ears = sym(poly([(3, 16), (5.5, 2), (14, 9)]))
    head = ellipse(C, 18.5, 12.5, 10.5)
    fill(cv, ears | head, fur, soft=0.45, whole=True)
    fill(cv, sym(poly([(6, 11), (7, 5.5), (11, 9)])), tones((250, 140, 150), 3))
    for x in (12, 15, 16, 19):
        h = 3 if x in (15, 16) else 2
        for y in range(9, 9 + h):
            cv.set(x, y, (175, 80, 20))
    for x, y in ((4, 19), (5, 20), (27, 19), (26, 20), (4, 22), (27, 22)):
        cv.set(x, y, (180, 85, 25))
    muzzle = ellipse(12.8, 23.5, 3.6, 2.8) | ellipse(18.2, 23.5, 3.6, 2.8)
    fill(cv, muzzle, tones((250, 235, 215), 3), soft=0.3)
    for ex in (10, 21):
        fill(cv, ellipse(ex, 17, 2.7, 3.1), tones((110, 210, 60), 3), light=(0, 1))
        for y in range(15, 20):
            cv.set(ex, y, (20, 25, 10))
        cv.set(ex - 1, 15, GLINT)
    fill(cv, poly([(13.5, 20.5), (17.5, 20.5), (15.5, 23)]), (255, 120, 140))
    dots(cv, [(15, 23), (16, 23), (14, 24), (17, 24), (13, 24), (18, 24)], (110, 50, 30))
    whisk = (235, 235, 225)
    for y0, y1 in ((22, 21), (24, 25)):
        cv.line(7, y0, 0, y1, whisk)
        cv.line(24, y0, 31, y1, whisk)
    return cv


@pic("dog", "Dog", "animals")
def dog() -> Canvas:
    cv = Canvas()
    fur = tones((215, 155, 80), 5)
    ear_col = tones((120, 65, 30), 4)
    head = ellipse(C, 16, 10.5, 11)
    fill(cv, head, fur, soft=0.45)
    fill(cv, ellipse(20.5, 12, 3.4, 3.2), tones((150, 90, 40), 3))
    ear = poly([(8, 5), (3.5, 8), (1.5, 17), (3, 23), (6.5, 21), (9, 11)])
    fill(cv, ear, ear_col)
    fill(cv, mirror_x(ear), ear_col)
    muzzle = ellipse(C, 21.5, 6.3, 4.6)
    fill(cv, muzzle, tones((245, 225, 190), 4), soft=0.3)
    tongue = ellipse(C, 26.5, 2.2, 2.6) - region(lambda x, y: y < 25)
    fill(cv, tongue, tones((245, 90, 110), 3))
    cv.set(15, 26, (200, 60, 80))
    fill(cv, ellipse(C, 18.5, 2.6, 1.8), tones((45, 35, 35), 3))
    cv.set(14, 18, (150, 140, 150))
    dots(cv, [(15, 20), (16, 20), (15, 21), (16, 21), (14, 22), (13, 22), (17, 22), (18, 22), (12, 21), (19, 21)], (80, 45, 30))
    for ex in (11, 20):
        fill(cv, disc(ex, 12.5, 1.6), (25, 18, 15))
        cv.set(ex - 1, 12, GLINT)
    dots(cv, [(10, 9), (11, 9), (20, 9), (21, 9)], (240, 210, 160))
    return cv


@pic("fox", "Fox", "animals")
def fox() -> Canvas:
    cv = Canvas()
    fur = tones((245, 115, 20), 5)
    ears = sym(poly([(3, 13), (5, 1), (13.5, 8)]))
    head = poly([(2, 12), (8, 8), (23, 8), (29, 12), (27, 18), (19, 27), (12, 27), (4, 18)])
    fill(cv, ears | head, fur, whole=True, soft=0.45)
    tips = {p for p in ears if p[1] <= 4}
    fill(cv, tips, (70, 35, 25))
    fill(cv, sym(poly([(6, 10), (6.5, 4.5), (11, 8.5)])), tones((90, 45, 30), 3))
    cheek = sym(poly([(3, 14), (9, 16), (13.5, 21), (15.5, 21), (15.5, 28), (12, 27), (5, 19)]))
    fill(cv, cheek & (head | ears), tones((245, 240, 230), 4), soft=0.3, whole=True)
    for ex in (10, 21):
        eye = {(ex, 15), (ex + (1 if ex < 15 else -1), 15), (ex, 16), (ex + (1 if ex < 15 else -1), 16)}
        dots(cv, eye, (30, 20, 15))
        cv.set(ex, 15, (200, 200, 200) if ex < 15 else (30, 20, 15))
        if ex > 15:
            cv.set(ex - 1, 15, (200, 200, 200))
    fill(cv, ellipse(C, 26, 2.3, 1.4), tones((40, 30, 30), 3))
    cv.set(15, 25, (140, 130, 130))
    return cv


def _owl(open_eyes: bool) -> Canvas:
    cv = Canvas()
    fill(cv, rect(3, 29, 26, 2), WOOD)
    feather = tones((150, 95, 55), 5)
    tufts = sym(poly([(5, 10), (5.5, 2), (11.5, 7)]))
    body = ellipse(C, 18, 10.5, 11.5)
    fill(cv, tufts | body, feather, whole=True)
    wing = ellipse(6.5, 20, 3.2, 7.5)
    fill(cv, wing, tones((110, 65, 35), 4))
    fill(cv, mirror_x(wing), tones((110, 65, 35), 4))
    belly = ellipse(C, 22.5, 6.2, 6.5)
    fill(cv, belly, tones((230, 205, 160), 4), soft=0.3)
    for x, y in belly:
        if (y % 3 == 0) and ((x + y // 3) % 3 == 0):
            cv.set(x, y, (175, 135, 90))
            cv.set(x + 1, y + 1, (175, 135, 90)) if (x + 1, y + 1) in belly else None
    for ex in (10.5, 20.5):
        fill(cv, disc(ex, 13, 4.6), tones((245, 230, 195), 3), soft=0.3)
        if open_eyes:
            fill(cv, disc(ex, 13, 3.0), tones((255, 175, 20), 3), light=(0, 1))
            fill(cv, disc(ex, 13, 1.6), (20, 15, 10))
            cv.set(int(ex) - 1, 11, GLINT)
        else:
            fill(cv, ring(ex, 11.5, 2.2, 3.2, 30, 150), (110, 65, 35))
    fill(cv, poly([(14, 15), (17, 15), (15.5, 19)]), tones((250, 150, 30), 3))
    for fx in (12, 19):
        dots(cv, [(fx, 28), (fx + 1, 28), (fx + 2, 28), (fx, 29), (fx + 2, 29), (fx + 1, 29)], (255, 160, 30))
    return cv


@pic("owl", "Owl", "animals", [2600, 180])
def owl() -> list[Canvas]:
    return [_owl(True), _owl(False)]


@pic("fish", "Fish", "animals", 200)
def fish() -> list[Canvas]:
    frames = []
    body_t = tones((255, 120, 20), 5)
    for k in range(4):
        cv = Canvas()
        wag = [0, 1.6, 0, -1.6][k]
        tail = poly([(21, 15), (29, 8 + wag), (27, 15 + wag * 0.5), (29, 22 + wag)])
        fill(cv, tail, body_t)
        fill(cv, poly([(9, 10), (13, 4.5), (19, 6), (18, 10)]), body_t)
        fill(cv, poly([(11, 20), (15, 25), (17, 20)]), body_t)
        body = ellipse(13.5, 15, 9.5, 6.8)
        fill(cv, body, body_t, soft=0.45)
        for sx, w in ((9, 2), (16, 2)):
            band = {p for p in body if sx <= p[0] < sx + w}
            fill(cv, band, (250, 250, 250))
            for x, y in band:
                for ddx in (-1, w):
                    if (x + ddx, y) in body and (x + ddx, y) not in band:
                        cv.set(x + ddx, y, (40, 20, 15))
        for x, y in tail:
            if x == 22 or x == 21:
                cv.set(x, y, (40, 20, 15)) if (x, y) not in body else None
        fill(cv, disc(7, 13, 1.7), (250, 250, 250))
        cv.set(6, 13, (10, 10, 10))
        cv.set(7, 13, (10, 10, 10))
        cv.set(6, 12, (10, 10, 10))
        cv.set(7, 12, (10, 10, 10))
        cv.set(6, 12, GLINT)
        cv.set(4, 16, (150, 60, 10))
        for i, (bx, ph) in enumerate(((3, 0), (5, 2), (2, 1))):
            y = 10 - ((k + ph * 2) % 4) * 2.5 - i
            if y >= 0:
                for p in ring(bx, y, 0.6, 1.3):
                    cv.set(*p, (110, 180, 255))
        frames.append(cv)
    return frames


@pic("bird", "Bird", "animals", 130)
def bird() -> list[Canvas]:
    frames = []
    blue = tones((40, 130, 235), 5)
    for k in range(4):
        cv = Canvas()
        dy = [1, 0, -1, 0][k]
        fill(cv, poly([(9, 17 + dy), (1, 13 + dy), (2, 19 + dy), (9, 21 + dy)]), tones((30, 80, 170), 4))
        body = ellipse(15, 18 + dy, 7.5, 5.5) | disc(21, 12 + dy, 4.6)
        fill(cv, body, blue, whole=True, soft=0.45)
        fill(cv, ellipse(19, 18.5 + dy, 3.8, 3.6) & body, tones((255, 130, 40), 4), soft=0.3)
        fill(cv, poly([(24.5, 10.5 + dy), (29, 12.5 + dy), (24.5, 14 + dy)]), tones((255, 190, 30), 3))
        cv.set(22, 11 + dy, (15, 15, 25))
        cv.set(23, 11 + dy, (15, 15, 25))
        cv.set(22, 10 + dy, GLINT)
        dots(cv, [(14, 24 + dy), (17, 24 + dy), (14, 25 + dy), (17, 25 + dy)], (220, 140, 40))
        tip = [(9, 3), (6, 11), (9, 27), (6, 11)][k]
        wing = poly([(11, 16 + dy), (18, 16 + dy), (tip[0] + 4, tip[1] + dy), (tip[0], tip[1] + dy)])
        fill(cv, wing, tones((25, 95, 200), 4), soft=0.5)
        frames.append(cv)
    return frames


@pic("bee", "Bee", "animals", 90)
def bee() -> list[Canvas]:
    frames = []
    for k in range(2):
        cv = Canvas()
        dy = k
        body = ellipse(14, 19 + dy, 8.5, 6.5)
        fill(cv, poly([(5.5, 18 + dy), (2, 19.5 + dy), (5.5, 21 + dy)]), (60, 45, 40))
        fill(cv, body, tones((255, 200, 20), 5), soft=0.45)
        for sx in (9, 14):
            band = {p for p in body if sx <= p[0] < sx + 2}
            fill(cv, band, tones((70, 50, 45), 3), whole=True)
        head = disc(23.5, 17 + dy, 4.6)
        fill(cv, head, tones((255, 210, 40), 5), soft=0.4)
        dots(cv, [(24, 15 + dy), (25, 15 + dy), (24, 16 + dy), (25, 16 + dy)], (20, 15, 15))
        cv.set(24, 15 + dy, GLINT)
        dots(cv, [(24, 19 + dy), (25, 20 + dy), (26, 20 + dy), (27, 19 + dy)], (120, 60, 20))
        for ax, tx in ((22, 21), (25, 27)):
            cv.line(ax, 13 + dy, tx, 8 + dy, (110, 85, 70))
            cv.set(tx, 7 + dy, (150, 120, 100))
        if k == 0:
            back, front = ellipse(17.5, 8.5, 3.2, 4.8), ellipse(12, 9.5, 3.6, 5.2)
        else:
            back, front = ellipse(17, 12, 4.6, 2.6), ellipse(10.5, 13, 5.2, 2.8)
        wing_t = [(90, 150, 200), (150, 210, 245), (215, 240, 255)]
        fill(cv, back, wing_t, soft=0.5)
        fill(cv, front, wing_t, soft=0.5)
        for x, y in edge(front):
            cv.set(x, y, (235, 250, 255))
        frames.append(cv)
    return frames


@pic("butterfly", "Butterfly", "animals", 150)
def butterfly() -> list[Canvas]:
    frames = []
    for sx in (1.0, 0.7, 0.32, 0.7):
        cv = Canvas()
        for y in range(N):
            for x in range(N):
                u = abs(x - C) / sx
                if u < 1.0:
                    continue
                e_up = ((u - 7.5) / 6.8) ** 2 + ((y - 10.5) / 7.6) ** 2
                e_lo = ((u - 6) / 4.8) ** 2 + ((y - 21) / 5.6) ** 2
                e = min(e_up, e_lo)
                if e > 1:
                    continue
                if e > 0.62:
                    c = (45, 25, 20)
                    if (round(u) + y) % 3 == 0 and e < 0.9:
                        c = (250, 250, 235)
                else:
                    c = lerp((255, 190, 40), (240, 90, 10), e / 0.62)
                    if e_up < e_lo and abs(e_up - 0.3) < 0.04:
                        c = (120, 50, 15)
                if sx < 0.5:
                    c = scale(c, 0.8)
                cv.set(x, y, c)
        body = stroke(C, 9, C, 24, 1.0)
        fill(cv, body, tones((90, 60, 45), 3))
        fill(cv, disc(C, 7.5, 1.8), tones((90, 60, 45), 3))
        for side in (-1, 1):
            cv.line(C + side * 1, 6, C + side * 4, 1, (110, 80, 60))
            cv.set(C + side * 4.5, 1, (200, 160, 120))
        frames.append(cv)
    return frames


@pic("penguin", "Penguin", "animals")
def penguin() -> Canvas:
    cv = Canvas()
    dark = tones((60, 75, 115), 4)
    fill(cv, ellipse(12, 29.5, 3.2, 1.4) | ellipse(19, 29.5, 3.2, 1.4), tones((255, 150, 30), 3))
    flip = poly([(7.5, 14), (3, 24), (5, 25), (9, 20)])
    fill(cv, flip, dark)
    fill(cv, mirror_x(flip), dark)
    body = ellipse(C, 17, 9, 12.5)
    fill(cv, body, dark, soft=0.5)
    belly = ellipse(C, 20.5, 6.4, 8.5) | disc(12.5, 10.5, 3.3) | disc(18.5, 10.5, 3.3)
    fill(cv, belly & body, tones((235, 240, 250), 4), soft=0.35, whole=True)
    for ex in (12, 19):
        dots(cv, [(ex, 10), (ex, 11)], (20, 20, 30))
        cv.set(ex, 10, (20, 20, 30))
    cv.set(12, 10, GLINT)
    cv.set(19, 10, GLINT)
    fill(cv, poly([(13.5, 12.5), (17.5, 12.5), (15.5, 15.5)]), tones((255, 160, 30), 3))
    dots(cv, [(10, 13), (21, 13)], (255, 150, 170))
    return cv


@pic("bunny", "Bunny", "animals")
def bunny() -> Canvas:
    cv = Canvas()
    fur = tones((225, 222, 235), 4)
    ears = ellipse(11.5, 7.5, 2.8, 7) | ellipse(19.5, 7.5, 2.8, 7)
    fill(cv, ears, fur)
    fill(cv, ellipse(11.5, 8, 1.2, 5) | ellipse(19.5, 8, 1.2, 5), tones((255, 150, 170), 3))
    body = ellipse(C, 25, 8.5, 6.5)
    fill(cv, body, fur)
    head = ellipse(C, 16.5, 7.8, 6.6)
    fill(cv, head, fur, soft=0.4)
    fill(cv, ellipse(11.5, 30, 2.6, 1.6) | ellipse(19.5, 30, 2.6, 1.6), tones((240, 238, 248), 3))
    for ex in (12, 19):
        dots(cv, [(ex, 15), (ex, 16)], (25, 20, 35))
    cv.set(12, 15, GLINT)
    cv.set(19, 15, GLINT)
    dots(cv, [(15, 18), (16, 18)], (255, 110, 140))
    dots(cv, [(15, 19), (16, 19), (14, 20), (17, 20)], (150, 120, 140))
    dots(cv, [(9, 18), (10, 18), (21, 18), (22, 18)], (255, 160, 180))
    return cv


@pic("frog", "Frog", "animals")
def frog() -> Canvas:
    cv = Canvas()
    g = tones((80, 190, 60), 5)
    head = ellipse(C, 19.5, 13.5, 10) | disc(9, 10.5, 5.3) | disc(22, 10.5, 5.3)
    fill(cv, head, g, whole=True, soft=0.45)
    belly = ellipse(C, 25, 9, 4.5) & head
    fill(cv, belly, tones((170, 225, 110), 3), soft=0.3)
    for ex in (9, 22):
        fill(cv, disc(ex, 10, 3.2), tones((245, 245, 235), 3), soft=0.3)
        fill(cv, ellipse(ex + 0.5, 10.5, 1.4, 1.9), (20, 25, 20))
        cv.set(ex, 9, GLINT)
    fill(cv, ring(C, 13, 8.5, 9.6, 40, 140), (40, 90, 35))
    dots(cv, [(14, 17), (17, 17)], (40, 90, 35))
    dots(cv, [(5, 19), (6, 19), (25, 19), (26, 19), (5, 20), (26, 20)], (255, 130, 150))
    return cv


# ======================================================================= food
@pic("coffee", "Coffee", "food", 220)
def coffee() -> list[Canvas]:
    frames = []
    for k in range(4):
        cv = Canvas()
        fill(cv, ellipse(14.5, 28.5, 12, 2.3), tones((200, 205, 215), 3))
        fill(cv, ring(22.5, 19.5, 2.2, 4.6, -90, 90), tones((200, 60, 55), 4))
        mug = rrect(6, 12, 16, 16, 3) | rect(6, 12, 16, 4)
        fill(cv, mug, tones((215, 55, 50), 5), soft=0.5)
        fill(cv, heart(14, 20, 2.6), tones((255, 235, 225), 3))
        fill(cv, ellipse(13.5, 12, 7.6, 1.6), (90, 50, 25))
        fill(cv, ellipse(13.5, 12.3, 6.0, 1.0), (60, 32, 15))
        for i, x0 in enumerate((10, 14, 18)):
            for y in range(1, 10):
                fade = (y - 1) / 9
                x = x0 + 1.3 * math.sin(0.75 * y + k * math.pi / 2 + i * 2.1)
                cv.plot_aa(x, y, (200, 200, 210), 0.9 * fade)
        frames.append(cv)
    return frames


@pic("pizza", "Pizza", "food")
def pizza() -> Canvas:
    cv = Canvas()
    cheese = poly([(3.5, 7), (27.5, 7), (C, 30)])
    fill(cv, cheese, tones((255, 205, 60), 5), soft=0.35)
    for x, y in ((8, 10), (22, 12), (13, 17), (18, 21), (16, 26), (10, 12)):
        cv.set(x, y, (255, 235, 140))
    for px, py, r in ((10.5, 11, 2.5), (20, 10.5, 2.4), (C, 17.5, 2.4), (14, 24, 1.6), (21, 15, 1.4)):
        fill(cv, disc(px, py, r) & cheese, tones((205, 40, 30), 4))
    for x, y in ((14, 11), (15, 11), (8, 9), (24, 9), (18, 14), (12, 19)):
        cv.set(x, y, (60, 150, 50))
    crust = stroke(4, 6, 27, 6, 2.4)
    fill(cv, crust, tones((215, 135, 50), 5))
    return cv


@pic("donut", "Donut", "food")
def donut() -> Canvas:
    cv = Canvas()
    cx, cy = C, C
    dough = disc(cx, cy, 13.2) - disc(cx, cy, 4.2)
    fill(cv, dough, tones((215, 150, 80), 5), soft=0.5, whole=True)
    icing = region(lambda x, y: 5.2 <= math.hypot(x - cx, y - cy) <= 11.3 + 1.0 * math.sin(7 * math.atan2(y - cy, x - cx)))
    fill(cv, icing, tones((255, 115, 175), 5), soft=0.5, whole=True)
    cols = [(255, 255, 255), (255, 230, 40), (60, 210, 255), (120, 230, 80), (180, 110, 255)]
    rnd = _rng(5)
    for i in range(22):
        a = rnd() * math.tau
        r = 6.4 + rnd() * 4.0
        x, y = round(cx + r * math.cos(a)), round(cy + r * math.sin(a))
        horiz = rnd() < 0.5
        q = (x + 1, y) if horiz else (x, y + 1)
        if (x, y) in icing and q in icing:
            cv.set(x, y, cols[i % 5])
            cv.set(*q, scale(cols[i % 5], 0.75))
    return cv


@pic("burger", "Burger", "food")
def burger() -> Canvas:
    cv = Canvas()
    bun = tones((225, 145, 55), 5)
    fill(cv, rrect(5, 23, 22, 5, 2.2), bun)
    fill(cv, rrect(4, 18, 24, 5, 2.4), tones((120, 60, 35), 4))
    cheese = rect(4, 16, 24, 2) | poly([(8, 17), (11, 17), (9.5, 20.5)]) | poly([(19, 17), (22, 17), (20.5, 21)])
    fill(cv, cheese, tones((255, 200, 30), 3))
    lettuce = rect(3, 15, 26, 1) | {(x, 16) for x in range(3, 29) if x % 3 != 0}
    fill(cv, lettuce, tones((90, 200, 60), 3))
    top = ellipse(C, 14.5, 13, 10.5) - region(lambda x, y: y > 14)
    fill(cv, top, bun, soft=0.5)
    for x, y in ((9, 8), (14, 6), (19, 7), (23, 10), (12, 10), (17, 11), (7, 12), (21, 4)):
        cv.set(x, y, (255, 245, 210))
        cv.set(x + 1, y, (230, 210, 170))
    return cv


@pic("ice_cream", "Ice cream", "food")
def ice_cream() -> Canvas:
    cv = Canvas()
    cone = poly([(8.5, 18), (22.5, 18), (C, 31.5)])
    fill(cv, cone, tones((225, 160, 80), 4), soft=0.4)
    for x, y in cone:
        if (x + y) % 4 == 0 or (x - y) % 4 == 0:
            cv.set(x, y, scale(cv.get(x, y), 0.72))
    low = disc(C, 15.5, 6.5) | disc(10, 18, 2.5) | disc(21, 18, 2.5) | disc(C, 19, 2.4)
    fill(cv, low, tones((140, 225, 185), 5), whole=True)
    top = disc(C, 8.8, 5.6) | disc(12, 12, 2) | disc(19, 12.4, 2.2)
    fill(cv, top, tones((255, 120, 165), 5), whole=True)
    fill(cv, disc(17.5, 3.2, 2.1), tones((225, 20, 40), 4))
    cv.line(18, 1, 20, 0, (90, 150, 40))
    cv.set(17, 2, GLINT)
    return cv


@pic("watermelon", "Watermelon", "food")
def watermelon() -> Canvas:
    cv = Canvas()
    cx, cy = C, 8.5
    half = region(lambda x, y: y >= cy and math.hypot(x - cx, y - cy) <= 15.2)
    rind = {p for p in half if math.hypot(p[0] - cx, p[1] - cy) > 13.6}
    pale = {p for p in half if 12.3 < math.hypot(p[0] - cx, p[1] - cy) <= 13.6}
    flesh = half - rind - pale
    fill(cv, rind, tones((40, 150, 50), 3), whole=True)
    fill(cv, pale, (200, 240, 170))
    fill(cv, flesh, tones((245, 50, 70), 4), whole=True, soft=0.3)
    for x, y in ((9, 12), (15, 15), (21, 12), (12, 18), (19, 18), (15, 10), (6, 10), (25, 10), (15, 20)):
        if (x, y) in flesh and (x, y + 1) in flesh:
            cv.set(x, y, (40, 20, 20))
            cv.set(x, y + 1, (25, 10, 10))
    return cv


@pic("cake", "Birthday cake", "food", [160, 130, 180])
def cake() -> list[Canvas]:
    frames = []
    for k in range(3):
        cv = Canvas()
        fill(cv, ellipse(C, 29, 14, 1.8), tones((200, 205, 220), 3))
        sponge = rect(5, 17, 22, 11)
        fill(cv, sponge, tones((235, 175, 100), 4), soft=0.4)
        fill(cv, rect(5, 22, 22, 1), (255, 240, 220))
        icing = ellipse(C, 17, 11, 2.6) | {(x, y) for x in range(5, 27) for y in range(17, 19 + (3 if x % 5 == 1 else 1 if x % 5 == 3 else 0))}
        fill(cv, icing, tones((255, 120, 175), 4), soft=0.4, whole=True)
        for x, y in ((8, 16), (13, 15), (19, 16), (23, 17), (10, 18)):
            cv.set(x, y, [(255, 255, 255), (80, 220, 255), (255, 230, 40)][(x + y) % 3])
        candle = rect(15, 8, 2, 8)
        for x, y in candle:
            cv.set(x, y, (90, 170, 255) if (y + x) % 3 else (255, 255, 255))
        cv.set(15, 7, (70, 60, 50))
        lean, tall = [(0, 5.2), (-0.6, 4.4), (0.6, 4.8)][k]
        cv.glow(C + lean, 4, 7, (255, 150, 30), [0.5, 0.35, 0.45][k])
        flame: Pts = set()
        for y in range(0, 8):
            hgt = (7 - y) / tall
            if 0 <= hgt <= 1:
                half = 1.6 * math.sqrt(1 - hgt) * (1 - 0.4 * hgt) + 0.2
                for x in range(12, 20):
                    if abs(x - (C + lean * hgt * 2)) <= half:
                        flame.add((x, y))
        fill(cv, flame, (255, 150, 20))
        fill(cv, {p for p in flame if p[1] >= 5}, (255, 240, 170))
        frames.append(cv)
    return frames


@pic("apple", "Apple", "food")
def apple() -> Canvas:
    cv = Canvas()
    body = disc(11.5, 18, 8.6) | disc(19.5, 18, 8.6) | ellipse(C, 21, 10, 8.5)
    body -= ellipse(C, 9.2, 2.5, 1.8)
    fill(cv, body, tones((225, 30, 40), 5), soft=0.5, whole=True)
    fill(cv, path([(C, 10), (16.5, 6), (17.5, 3.5)], 0.7), tones((110, 70, 30), 3), whole=True)
    leaf = poly(rotate([(18, 5), (22, 2.6), (27, 5), (22, 7.4)], 18, 5, -15))
    fill(cv, leaf, LEAF)
    dots(cv, [(9, 13), (10, 12), (8, 14), (8, 15)], (255, 190, 190))
    return cv


@pic("strawberry", "Strawberry", "food")
def strawberry() -> Canvas:
    cv = Canvas()
    berry = ellipse(C, 13.5, 11, 6.5) | poly([(4.8, 14), (26.2, 14), (19, 27), (C, 30), (12, 27)])
    berry -= region(lambda x, y: y < 8)
    fill(cv, berry, tones((235, 35, 50), 5), soft=0.5, whole=True)
    inner = berry - edge(berry)
    for y in range(11, 29, 3):
        for x in range(4 + (y // 3) % 2 * 2, 28, 4):
            if (x, y) in inner:
                cv.set(x, y, (255, 225, 90))
    leaves: Pts = set()
    for a in (-70, -40, -10, 15, 40, 70):
        leaves |= poly(rotate([(C - 1.3, 8), (C + 1.3, 8), (C, 14)], C, 8, a))
    leaves |= ellipse(C, 8, 5, 1.6)
    fill(cv, leaves, LEAF, whole=True)
    fill(cv, stroke(C, 7, 17, 3, 0.7), tones((80, 150, 50), 3))
    return cv


# ============================================================ home and tech
@pic("house", "House", "home", 320)
def house() -> list[Canvas]:
    frames = []
    for k in range(4):
        cv = Canvas()
        sky(cv, [(5, 8, 35), (20, 25, 70)], 0, 28)
        stars(cv, [(3, 3, 150), (10, 6, 90), (27, 4, 160), (22, 9, 80), (5, 12, 70), (29, 12, 110)])
        fill(cv, rect(0, 28, N, 4), tones((30, 90, 40), 3))
        fill(cv, rect(21, 5, 3, 7), tones((150, 60, 50), 3))
        for i in range(3):  # smoke puffs drifting up from the chimney
            ph = (k / 4 + i / 3) % 1
            cv.glow(22.5 + ph * 3, 4.5 - ph * 4, 1.8 + ph * 1.6, (120, 120, 140), 0.9 * (1 - ph))
        walls = rect(6, 15, 20, 13)
        fill(cv, walls, tones((230, 205, 160), 4), soft=0.35)
        roof = poly([(2.5, 16), (C, 4), (28.5, 16)])
        fill(cv, roof, tones((200, 60, 45), 5), soft=0.4)
        fill(cv, rect(14, 20, 4, 8), tones((120, 70, 35), 3))
        cv.set(17, 24, (255, 210, 80))
        for wx in (8, 20):
            cv.glow(wx + 2, 19.5, 6, (255, 170, 40), 0.35)
            win = rect(wx, 18, 4, 4)
            fill(cv, win, [(255, 170, 40), (255, 210, 90), (255, 240, 170)], light=(-0.4, -0.9))
            for x, y in win:
                if x == wx + 2 or y == 20:
                    cv.set(x, y, (120, 70, 35))
        fill(cv, disc(C, 11, 1.8), (255, 220, 110))
        frames.append(cv)
    return frames


@pic("lightbulb", "Light bulb", "home")
def lightbulb() -> Canvas:
    cv = Canvas()
    cv.glow(C, 11, 16, (255, 170, 30), 0.45)
    glass = disc(C, 11, 8.6) | poly([(9.5, 15), (21.5, 15), (19, 21.5), (12, 21.5)])
    fill(cv, glass, tones((255, 215, 70), 4), soft=0.4)
    fil = [(13, 19), (13, 14), (14, 11), (15, 13), (16, 11), (17, 13), (18, 11), (18, 14), (18, 19)]
    for a, b in zip(fil, fil[1:], strict=False):
        cv.line(a[0], a[1], b[0], b[1], (255, 250, 220))
    dots(cv, [(10, 7), (11, 6), (10, 8), (12, 5)], (255, 255, 240))
    for y in range(22, 28):
        c = (200, 205, 215) if y % 2 == 0 else (130, 135, 150)
        cv.hline(12, 19, y, c)
    fill(cv, rect(14, 28, 4, 2), (80, 80, 90))
    return cv


@pic("plug", "Plug", "home")
def plug() -> Canvas:
    cv = Canvas()
    for px in (11, 19):
        fill(cv, rect(px, 1, 2, 8), tones((200, 205, 215), 3), light=(-1, 0))
    body = rrect(7, 8, 18, 11, 3)
    fill(cv, body, tones((235, 238, 245), 4), soft=0.4)
    fill(cv, poly([(10.5, 18), (20.5, 18), (18.5, 23), (12.5, 23)]), tones((210, 213, 225), 4))
    cable = path([(C, 22), (C, 26), (17.5, 29), (22, 30), (27, 28.5), (31, 29)], 1.1)
    fill(cv, cable, tones((120, 125, 140), 3), whole=True)
    fill(cv, disc(C, 13, 1.3), (60, 220, 90))
    return cv


@pic("battery", "Battery charging", "home", [450, 450, 1000, 450, 450])
def battery() -> list[Canvas]:
    frames = []
    level_cols = [(230, 40, 40), (255, 140, 0), (200, 220, 30), (60, 220, 70)]
    bolt = poly([(17, 9), (11, 17), (15, 17), (13, 23), (20, 14), (16, 14), (18, 9)])
    for k in (2, 3, 4, 0, 1):
        cv = Canvas()
        shell = rrect(2, 9, 25, 14, 2) - rect(4, 11, 21, 10)
        fill(cv, shell, tones((200, 205, 215), 4), whole=True)
        fill(cv, rrect(27, 13, 2, 6, 0.8), tones((200, 205, 215), 3))
        col = level_cols[min(k, 4) - 1] if k else (230, 40, 40)
        if k == 4:
            col = (60, 220, 70)
        for i in range(k):
            fill(cv, rect(5 + i * 5, 12, 4, 8), tones(col, 4))
        if k < 4:
            for x, y in around(bolt, True):
                cv.set(x, y, BLACK)
            fill(cv, bolt, [(255, 220, 40), (255, 250, 170)], light=(-0.5, -0.8))
        frames.append(cv)
    return frames


@pic("wifi", "Wi-Fi", "home", [900, 300, 300, 300])
def wifi() -> list[Canvas]:
    frames = []
    cx, cy = C, 24.5
    arcs = [ring(cx, cy, r - 2.6, r, 225, 315) for r in (8.6, 14.2, 19.8)]
    dot = disc(cx, cy, 2.4)
    for k in (3, 0, 1, 2):
        cv = Canvas()
        fill(cv, dot, tones((60, 200, 255), 4))
        for i, arc in enumerate(arcs):
            if i < k:
                fill(cv, arc, tones((60, 200, 255), 4), soft=0.3, rim=0)
            else:
                fill(cv, arc, (18, 35, 50))
        frames.append(cv)
    return frames


@pic("washer", "Washing machine", "home", 110)
def washer() -> list[Canvas]:
    frames = []
    cx, cy = C, 19
    for k in range(4):
        cv = Canvas()
        box = rrect(4, 2, 24, 28, 2.5)
        fill(cv, box, tones((225, 228, 238), 4), soft=0.35)
        cv.hline(5, 26, 8, (150, 155, 170))
        fill(cv, rect(7, 4, 7, 3), (20, 60, 70))
        dots(cv, [(8, 5), (9, 5), (11, 5), (12, 5)], (60, 230, 210))
        fill(cv, disc(23, 5, 1.8), tones((150, 155, 170), 3))
        dots(cv, [(17, 5), (19, 5)], (100, 105, 120))
        fill(cv, disc(cx, cy, 9.3), tones((165, 170, 185), 4))
        glass = disc(cx, cy, 7.2)
        fill(cv, glass, (25, 45, 90))
        water = {p for p in glass if p[1] >= cy + 1.5 * math.sin((p[0] + k * 2) * 0.8) - 0.5}
        fill(cv, water, (40, 110, 200))
        for i, col in enumerate(((255, 80, 80), (255, 220, 50), (90, 220, 120))):
            a = math.radians(k * 30 + i * 120)
            bx, by = cx + 3.6 * math.cos(a), cy + 3.6 * math.sin(a)
            fill(cv, disc(bx, by, 1.6) & glass, col)
        dots(cv, [(11, 15), (12, 14), (11, 16)], (200, 230, 255))
        frames.append(cv)
    return frames


def _bell_poly(angle: float) -> tuple[Pts, Pts, Pts]:
    px, py = C, 4.0
    prof = [(-2.5, 2.5), (2.5, 2.5), (6, 4.5), (8, 9), (8.6, 14), (10, 18.5), (12, 20.5), (12, 22.5),
            (-12, 22.5), (-12, 20.5), (-10, 18.5), (-8.6, 14), (-8, 9), (-6, 4.5)]
    body = poly(rotate([(px + x, py + y) for x, y in prof], px, py, angle))
    lip = poly(rotate([(px - 12, py + 20.5), (px + 12, py + 20.5), (px + 12, py + 22.5), (px - 12, py + 22.5)], px, py, angle))
    cx, cy = rotate([(px, py + 25)], px, py, -angle * 0.6)[0]
    knob = ring(*rotate([(px, py + 0.5)], px, py, angle)[0], 0.9, 2.1)
    return body | knob, lip & body, disc(cx, cy, 2.1)


@pic("bell", "Bell", "home", [140, 140, 140, 140])
def bell() -> list[Canvas]:
    frames = []
    for k, ang in enumerate((0, 16, 0, -16)):
        cv = Canvas()
        body, lip, clapper = _bell_poly(ang)
        fill(cv, clapper, tones((200, 150, 40), 3))
        fill(cv, body, GOLD, soft=0.5, whole=True)
        fill(cv, lip, tones((255, 200, 60), 4), whole=True)
        if ang:
            side = 1 if ang < 0 else -1
            bx = C + side * 13
            for dx, dy in ((0, 0), (1, 3), (0, 6)):
                cv.set(round(bx + side * dx), 14 + dy, (255, 240, 160))
                cv.set(round(bx + side * (dx + 1)), 14 + dy, (200, 170, 90))
        frames.append(cv)
    return frames


@pic("fan", "Fan", "home", 80)
def fan() -> list[Canvas]:
    frames = []
    cx, cy = C, 13.5
    for k in range(4):
        cv = Canvas()
        fill(cv, rect(15, 23, 2, 6), tones((170, 175, 190), 3))
        fill(cv, ellipse(C, 29.5, 7, 1.6), tones((150, 155, 170), 3))
        fill(cv, ring(cx, cy, 11.6, 12.8), (110, 115, 130))
        for spoke in range(8):
            a = math.radians(spoke * 45 + 22.5)
            for r in range(3, 12, 2):
                cv.set(round(cx + r * math.cos(a)), round(cy + r * math.sin(a)), (55, 58, 70))
        blades: Pts = set()
        for i in range(3):
            a = math.radians(k * 30 + i * 120)
            ca, sa = math.cos(a), math.sin(a)

            def test(x: int, y: int, ca: float = ca, sa: float = sa) -> bool:
                u = (x - cx) * ca + (y - cy) * sa - 5.6
                v = -(x - cx) * sa + (y - cy) * ca
                return (u / 5.2) ** 2 + ((v - 0.8 * u * 0.3) / 2.8) ** 2 <= 1

            blades |= region(test)
        fill(cv, blades, tones((90, 190, 255), 4), soft=0.4)
        fill(cv, disc(cx, cy, 2.2), tones((200, 205, 215), 3))
        frames.append(cv)
    return frames


@pic("lock", "Padlock", "home")
def lock() -> Canvas:
    cv = Canvas()
    shackle = ring(C, 12, 4.6, 7.4, 180, 360) | rect(8, 12, 3, 4) | rect(21, 12, 3, 4)
    fill(cv, shackle, SILVER, whole=True)
    body = rrect(6, 14, 20, 16, 2.5)
    fill(cv, body, GOLD, soft=0.45)
    hole = disc(C, 20.5, 2) | poly([(14.5, 21), (16.5, 21), (17.5, 26), (13.5, 26)])
    fill(cv, hole, (60, 35, 10))
    return cv


@pic("thermometer", "Thermometer", "home")
def thermometer() -> Canvas:
    cv = Canvas()
    tube = stroke(C, 4, C, 22, 3.3)
    fill(cv, tube, tones((215, 225, 240), 4))
    fill(cv, stroke(C, 4, C, 22, 2.2), (40, 45, 60))
    fill(cv, disc(C, 25, 5.2), tones((215, 225, 240), 4))
    fill(cv, stroke(C, 10, C, 22, 1.4) | disc(C, 25, 3.8), tones((235, 30, 40), 4), whole=True)
    for y in (7, 10, 13, 16, 19):
        cv.hline(19, 21 if y % 2 else 20, y, (190, 195, 210))
    return cv


# =========================================================== love and faces
def face(cv: Canvas, ramp: list[RGB] = YELLOW_FACE, cx: float = C, cy: float = C, r: float = 13.5) -> None:
    fill(cv, disc(cx, cy, r), ramp, soft=0.4)


def eye(cv: Canvas, cx: float, cy: float, rx: float = 1.7, ry: float = 2.7) -> None:
    fill(cv, ellipse(cx, cy, rx, ry), FEAT)
    cv.set(round(cx - 0.6), round(cy - ry + 1.3), GLINT)


def closed_eye(cv: Canvas, cx: float, cy: float, happy: bool = True) -> None:
    if happy:
        fill(cv, ring(cx, cy + 1, 2.0, 3.1, 200, 340), FEAT)
    else:
        fill(cv, ring(cx, cy - 1.5, 2.0, 3.1, 20, 160), FEAT)


def cheeks(cv: Canvas, y: float = 19.5, dx: float = 8, alpha: float = 0.55) -> None:
    for x, yy in ellipse(C - dx, y, 2.4, 1.3) | ellipse(C + dx, y, 2.4, 1.3):
        cv.blend(x, yy, (255, 90, 90), alpha)


@pic("heart", "Heart", "love")
def heart_pic() -> Canvas:
    cv = Canvas()
    cv.glow(C, 15, 17, (200, 0, 40), 0.3)
    fill(cv, heart(C, 16.3, 11.8), tones((235, 20, 55), 5), soft=0.5)
    dots(cv, [(8, 8), (9, 8), (7, 9), (7, 10), (10, 7)], (255, 200, 210))
    return cv


@pic("heartbeat", "Heartbeat", "love", [520, 110, 110, 220])
def heartbeat() -> list[Canvas]:
    frames = []
    for s, g in ((10.0, 0.2), (12.4, 0.45), (11.0, 0.3), (12.4, 0.45)):
        cv = Canvas()
        cv.glow(C, 15, 16, (220, 0, 40), g)
        fill(cv, heart(C, 16.0, s), tones((235, 20, 55), 5), soft=0.5)
        hx, hy = round(C - s * 0.58), round(16 - s * 0.6)
        dots(cv, [(hx, hy), (hx + 1, hy), (hx, hy + 1)], (255, 200, 210))
        frames.append(cv)
    return frames


@pic("hearts", "Floating hearts", "love", 120)
def hearts() -> list[Canvas]:
    frames = []
    spec = [(8, 4, 5.0, (235, 30, 70)), (22, 14, 4.2, (255, 100, 170)), (13, 24, 3.4, (255, 60, 110)),
            (25, 30, 3.0, (230, 30, 90)), (4, 19, 2.6, (255, 140, 190))]
    for k in range(12):
        cv = Canvas()
        for x0, y0, s, col in spec:
            y = (y0 - k * 3) % 36 - 3
            x = x0 + 1.5 * math.sin(2 * math.pi * (k / 12) + y0)
            fill(cv, heart(x, y, s), tones(col, 4), soft=0.5)
        frames.append(cv)
    return frames


def smile(cv: Canvas) -> None:
    fill(cv, ring(C, 15.5, 6.6, 8.3, 25, 155), FEAT)


@pic("smile", "Smile", "love", [2600, 160])
def smile_pic() -> list[Canvas]:
    frames = []
    for blink in (False, True):
        cv = Canvas()
        face(cv)
        if blink:
            closed_eye(cv, 10.5, 12, False)
            closed_eye(cv, 20.5, 12, False)
        else:
            eye(cv, 10.5, 12)
            eye(cv, 20.5, 12)
        smile(cv)
        cheeks(cv)
        frames.append(cv)
    return frames


@pic("wink", "Wink", "love")
def wink() -> Canvas:
    cv = Canvas()
    face(cv)
    eye(cv, 10.5, 12)
    closed_eye(cv, 20.5, 12)
    smile(cv)
    cheeks(cv)
    return cv


@pic("laugh", "Laugh", "love")
def laugh() -> Canvas:
    cv = Canvas()
    face(cv)
    closed_eye(cv, 10.5, 11)
    closed_eye(cv, 20.5, 11)
    mouth = disc(C, 16.5, 8) - region(lambda x, y: y < 17)
    fill(cv, mouth, (90, 20, 25))
    fill(cv, mouth & region(lambda x, y: y <= 18), (250, 250, 250))
    fill(cv, mouth & ellipse(C, 24, 4, 2), tones((240, 80, 90), 3))
    cheeks(cv, 17.5, 10)
    return cv


@pic("love_eyes", "In love", "love")
def love_eyes() -> Canvas:
    cv = Canvas()
    face(cv)
    for ex in (10, 21):
        fill(cv, heart(ex, 12.5, 3.6), tones((235, 25, 55), 4), soft=0.6)
    smile(cv)
    cheeks(cv)
    return cv


ZZ = {
    3: ["ZZZ", ".Z.", "ZZZ"],
    4: ["ZZZZ", "..Z.", ".Z..", "ZZZZ"],
    5: ["ZZZZZ", "...Z.", "..Z..", ".Z...", "ZZZZZ"],
}


@pic("sleepy", "Sleepy", "love", [700, 420, 420, 420])
def sleepy() -> list[Canvas]:
    frames = []
    for k in (3, 0, 1, 2):
        cv = Canvas()
        face(cv, cx=13, cy=18.5, r=12)
        closed_eye(cv, 8.5, 16, False)
        closed_eye(cv, 17.5, 16, False)
        fill(cv, ring(13, 23.5, 1.0, 2.2), FEAT)
        for x, y in ellipse(6, 21, 2, 1.1) | ellipse(20, 21, 2, 1.1):
            cv.blend(x, y, (255, 90, 90), 0.45)
        for i, (size, x0, y0) in enumerate(((3, 20, 10), (4, 23, 5), (5, 26, 1))):
            if i < k:
                pts = cmap(ZZ[size], x0, y0)["Z"]
                fill(cv, pts, (150, 200, 255) if i < 2 else (220, 240, 255))
        frames.append(cv)
    return frames


@pic("cool", "Cool", "love")
def cool() -> Canvas:
    cv = Canvas()
    face(cv)
    glasses = rrect(5, 10, 10, 6, 2) | rrect(17, 10, 10, 6, 2) | rect(13, 11, 6, 2) | rect(3, 10, 3, 2) | rect(26, 10, 3, 2)
    fill(cv, glasses & disc(C, C, 13.5), (30, 30, 40))
    for lx in (6, 18):
        dots(cv, [(lx + 1, 11), (lx + 2, 11), (lx + 1, 12)], (150, 170, 210))
    fill(cv, ring(17.5, 15.5, 6.2, 7.8, 30, 115), FEAT)
    return cv


@pic("surprised", "Surprised", "love")
def surprised() -> Canvas:
    cv = Canvas()
    face(cv)
    eye(cv, 10.5, 12.5, 2.0, 3.0)
    eye(cv, 20.5, 12.5, 2.0, 3.0)
    fill(cv, ring(10.5, 9, 3.5, 4.5, 225, 315), FEAT)
    fill(cv, ring(20.5, 9, 3.5, 4.5, 225, 315), FEAT)
    fill(cv, ellipse(C, 22, 3, 3.6), (90, 20, 25))
    fill(cv, ring(C, 22, 2.4, 3.7), FEAT)
    return cv


@pic("sad", "Sad", "love")
def sad() -> Canvas:
    cv = Canvas()
    face(cv)
    eye(cv, 10.5, 13)
    eye(cv, 20.5, 13)
    for a, b in (((7, 9), (12, 8)), ((24, 9), (19, 8))):
        cv.line(a[0], a[1], b[0], b[1], FEAT)
    fill(cv, ring(C, 27, 5.6, 7.2, 215, 325), FEAT)
    drop = disc(22, 20.5, 1.6) | poly([(20.6, 20), (23.4, 20), (22, 16.5)])
    fill(cv, drop, tones((80, 180, 255), 3))
    return cv


@pic("angry", "Angry", "love")
def angry() -> Canvas:
    cv = Canvas()
    face(cv, tones((245, 95, 40), 5))
    eye(cv, 10.5, 14, 1.7, 2.2)
    eye(cv, 20.5, 14, 1.7, 2.2)
    fill(cv, stroke(6, 8.5, 13, 11.5, 0.9) | stroke(25, 8.5, 18, 11.5, 0.9), (70, 20, 10))
    fill(cv, ring(C, 27, 5.6, 7.2, 220, 320), (70, 20, 10))
    return cv


# ================================================================= holidays
@pic("xmas_tree", "Christmas tree", "holidays", 380)
def xmas_tree() -> list[Canvas]:
    frames = []
    tiers = poly([(C, 3), (22.5, 11.5), (8.5, 11.5)]) | poly([(C, 7), (25.5, 19), (5.5, 19)]) | poly([(C, 12), (29, 27), (2, 27)])
    lights = [(13, 9), (18, 10), (10, 16), (16, 15), (21, 17), (7, 24), (12, 22), (18, 23), (24, 24), (15, 19), (27, 26), (4, 26)]
    cols = [(255, 40, 40), (255, 200, 30), (60, 150, 255), (255, 80, 200), (60, 230, 230)]
    for k in range(4):
        cv = Canvas()
        fill(cv, rect(14, 27, 4, 4), WOOD)
        fill(cv, tiers, tones((35, 150, 65), 5), soft=0.45, whole=True)
        for t in range(14):
            x, y = 10 + t, 13 + round(t * 0.35)
            if (x, y) in tiers and t % 2 == 0:
                cv.set(x, y, (255, 215, 90))
            x2, y2 = 6 + t * 1.4, 20 + round(t * 0.3)
            if (round(x2), y2) in tiers and t % 2 == 1:
                cv.set(round(x2), y2, (255, 215, 90))
        for i, (x, y) in enumerate(lights):
            col = cols[i % len(cols)]
            on = (i + k) % 4 != 0
            if on:
                cv.glow(x, y, 2.6, col, 0.45)
                cv.set(x, y, lerp(col, WHITE, 0.35))
            else:
                cv.set(x, y, scale(col, 0.35))
        cv.glow(C, 3, 6, (255, 200, 40), 0.5 if k % 2 else 0.35)
        fill(cv, poly(star_points(C, 3.4, 3.6, 1.5)), tones((255, 210, 40), 3))
        frames.append(cv)
    return frames


@pic("gift", "Gift", "holidays")
def gift() -> Canvas:
    cv = Canvas()
    box = rect(5, 15, 22, 15)
    fill(cv, box, tones((215, 30, 50), 5), soft=0.45)
    lid = rect(4, 11, 24, 5)
    fill(cv, lid, tones((240, 50, 65), 5), soft=0.45)
    cv.hline(5, 26, 16, (120, 10, 25))
    rib = tones((255, 200, 40), 4)
    fill(cv, rect(14, 11, 4, 19), rib, whole=True)
    bow = ellipse(10, 8, 4.6, 3) | ellipse(21, 8, 4.6, 3)
    fill(cv, bow, rib)
    fill(cv, ellipse(10, 8, 2, 1.2) | ellipse(21, 8, 2, 1.2), (150, 90, 10))
    fill(cv, rrect(13, 7, 6, 4, 1.4), tones((255, 210, 60), 3))
    return cv


@pic("snowman", "Snowman", "holidays")
def snowman() -> Canvas:
    cv = Canvas()
    arm = (140, 90, 50)
    cv.line(8, 20, 2, 14, arm)
    cv.line(4, 16, 2, 17, arm)
    cv.line(23, 20, 29, 14, arm)
    cv.line(27, 16, 29, 17, arm)
    fill(cv, disc(C, 23, 8), SNOW_T, soft=0.45)
    fill(cv, disc(C, 11.5, 5.8), SNOW_T, soft=0.45)
    for y in (20, 24, 28):
        fill(cv, disc(C, y, 0.9), (40, 40, 55))
    scarf = rrect(9, 16, 14, 3, 1.2) | rect(18, 16, 3, 8)
    fill(cv, scarf, tones((225, 35, 45), 4), whole=True)
    for x, y in scarf:
        if (x + y) % 4 == 0:
            cv.set(x, y, (255, 230, 230))
    hat = rect(9, 6, 14, 2) | rect(11, 0, 10, 6)
    fill(cv, hat, tones((60, 60, 80), 4), soft=0.4, whole=True)
    cv.hline(11, 20, 4, (210, 40, 50))
    dots(cv, [(13, 10), (18, 10)], (25, 25, 35))
    fill(cv, poly([(C, 11.6), (22, 13), (C, 13.6)]), tones((255, 130, 20), 3))
    dots(cv, [(13, 14), (14, 15), (16, 15), (17, 14)], (60, 60, 75))
    return cv


@pic("bauble", "Bauble", "holidays")
def bauble() -> Canvas:
    cv = Canvas()
    fill(cv, ring(C, 2.5, 0.8, 2), tones((240, 190, 60), 3))
    fill(cv, rect(13, 4, 6, 3), GOLD)
    ball = disc(C, 17.5, 11.3)
    fill(cv, ball, tones((215, 25, 45), 5), soft=0.5)
    band = {p for p in ball if 15 <= p[1] <= 19}
    for x, y in band:
        zig = 17 + (abs((x % 6) - 3) - 1.5)
        if abs(y - zig) <= 0.6:
            cv.set(x, y, (255, 215, 70))
        elif y in (15, 19):
            cv.set(x, y, (210, 160, 40))
    for x, y in ((11, 23), (C, 24), (20, 23), (11, 11), (20, 11), (C, 10)):
        cv.set(round(x), y, (255, 240, 200))
    dots(cv, [(9, 11), (8, 12), (8, 13), (10, 10)], (255, 200, 200))
    return cv


@pic("candy_cane", "Candy cane", "holidays")
def candy_cane() -> Canvas:
    cv = Canvas()
    hx, hy, rr, w = 14.5, 10, 6, 2.4
    leg = 13.0
    for y in range(N):
        for x in range(N):
            best = None
            if y >= hy:
                d = abs(x - (hx + rr))
                if y <= 29 and d <= w:
                    s = math.pi * rr + (leg - hy) + (y - hy)
                    best = (d * (1 if x < hx + rr else -1), s)
                d2 = abs(x - (hx - rr))
                if y <= leg and d2 <= w:
                    s = leg - y
                    best = best or (d2 * (1 if x < hx - rr else -1), s)
            else:
                dd = math.hypot(x - hx, y - hy)
                if abs(dd - rr) <= w:
                    a = math.atan2(hy - y, hx - x)
                    s = (leg - hy) + a * rr
                    best = ((rr - dd), s)
            if best is None:
                continue
            off, s = best
            red = int((s + off * 0.9) / 2.2) % 2 == 0
            v = 0.6 + 0.18 * off / w
            base = (225, 30, 45) if red else (245, 245, 250)
            cv.set(x, y, lerp(scale(base, 0.55), base, v) if v < 1 else lerp(base, WHITE, v - 1))
    return cv


@pic("pumpkin", "Pumpkin", "holidays", [170, 110, 220])
def pumpkin() -> list[Canvas]:
    frames = []
    eyes = poly([(6.5, 16.5), (13.5, 16.5), (10, 10)]) | poly([(17.5, 16.5), (24.5, 16.5), (21, 10)])
    nose = poly([(13.5, 20.5), (17.5, 20.5), (C, 17.2)])
    mouth = poly([(5.5, 21.5), (25.5, 21.5), (22, 27.5), (9, 27.5)]) - rect(10, 21, 2, 3) - rect(20, 21, 2, 3) - rect(15, 26, 2, 3)
    face_pts = eyes | nose | mouth
    sides = ellipse(9.5, 18.5, 7, 10.2) | ellipse(21.5, 18.5, 7, 10.2)
    mid = ellipse(C, 18.5, 6.6, 11)
    for glow in (1.0, 0.72, 0.9):
        cv = Canvas()
        fill(cv, path([(C, 8), (16, 5), (18.5, 2.5)], 1.3), tones((90, 140, 40), 3), whole=True)
        org = tones((225, 95, 10), 5)
        fill(cv, sides, org, soft=0.5)
        fill(cv, mid, org, soft=0.5)
        for p in edge(mid):
            if p in sides and p[1] > 9:
                cv.set(*p, (150, 55, 5))
        for p in around(face_pts):
            cv.set(*p, (90, 30, 0))
        lit = [scale(c, 0.55 + 0.45 * glow) for c in ((255, 140, 0), (255, 205, 40), (255, 245, 160))]
        fill(cv, face_pts, lit, light=(0, 1), soft=0.45, rim=0)
        frames.append(cv)
    return frames


@pic("ghost", "Ghost", "holidays", 170)
def ghost() -> list[Canvas]:
    frames = []
    for k in range(4):
        cv = Canvas()
        dy = [0, -1, -2, -1][k]
        body = disc(C, 12 + dy, 9.2) | region(lambda x, y, dy=dy, k=k: 6.3 <= x <= 24.7 and 12 + dy <= y <= 25 + dy + 1.8 * math.sin(2 * math.pi * (x + k * 1.5) / 6))
        arms = ellipse(5.5, 18 + dy, 2.4, 1.6) | ellipse(25.5, 17 + dy, 2.4, 1.6)
        fill(cv, body | arms, tones((220, 230, 255), 4), soft=0.4, whole=True)
        fill(cv, ellipse(12, 12 + dy, 1.7, 2.5) | ellipse(19, 12 + dy, 1.7, 2.5), (20, 20, 40))
        fill(cv, ellipse(C, 18.5 + dy, 1.6, 2.1), (40, 30, 60))
        dots(cv, [(11, 11 + dy), (18, 11 + dy)], (180, 190, 230))
        for x, y in ellipse(9.5, 15.5 + dy, 1.5, 0.9) | ellipse(21.5, 15.5 + dy, 1.5, 0.9):
            cv.blend(x, y, (255, 120, 160), 0.5)
        frames.append(cv)
    return frames


@pic("easter_egg", "Easter egg", "holidays")
def easter_egg() -> Canvas:
    cv = Canvas()
    cx, cy = C, 16.5
    egg = region(lambda x, y: ((x - cx) / (9.6 * (1 + 0.13 * (y - cy) / 13))) ** 2 + ((y - cy) / 13.2) ** 2 <= 1)
    fill(cv, egg, tones((120, 185, 255), 5), soft=0.5)
    for x, y in egg:
        zz = 10 + abs((x % 6) - 3) * 0.67
        if abs(y - zz) < 0.7:
            cv.set(x, y, (255, 110, 170))
        if 15 <= y <= 18:
            cv.set(x, y, (255, 220, 60) if y in (16, 17) else (230, 170, 30))
            if y in (16, 17) and x % 4 == 1:
                cv.set(x, y, (255, 255, 255))
        zz2 = 22 + (3 - abs((x % 6) - 3)) * 0.67
        if abs(y - zz2) < 0.7:
            cv.set(x, y, (110, 220, 110))
    for x, y in edge(egg):
        cv.set(x, y, scale(cv.get(x, y), 0.6))
    dots(cv, [(11, 7), (10, 8), (10, 9)], (230, 245, 255))
    return cv


@pic("fireworks", "Fireworks", "holidays", 110)
def fireworks() -> list[Canvas]:
    frames = []
    bursts = [(10, 11, 0, (255, 200, 60), (255, 60, 40), 16), (22, 18, 4, (120, 230, 255), (230, 80, 255), 14)]
    for k in [(i + 3) % 8 for i in range(8)]:
        cv = Canvas()
        for bx, by, start, c1, c2, n in bursts:
            p = ((k - start) % 8) / 8
            rr = 12 * (1 - (1 - p) ** 2.2)
            bright = (1 - p) ** 1.1
            if p == 0:
                cv.glow(bx, by, 4, (255, 255, 220), 1.0)
                continue
            for i in range(n):
                a = 2 * math.pi * i / n + start
                for tr in range(4):
                    r2 = rr - tr * 1.1
                    if r2 < 0:
                        continue
                    x = bx + r2 * math.cos(a)
                    y = by + r2 * math.sin(a) + 3.5 * p * p
                    col = lerp(c1, c2, p)
                    cv.plot_aa(x, y, col, bright * (2.4 - tr * 0.65))
            if p < 0.3:
                cv.glow(bx, by, 5, (255, 240, 200), 0.6 * (1 - p / 0.3))
        frames.append(cv)
    return frames


# ================================================================== symbols
@pic("check", "Check", "symbols")
def check() -> Canvas:
    cv = Canvas()
    fill(cv, path([(5, 16), (12.5, 23.5), (26.5, 8)], 2.6), tones((40, 205, 80), 5), soft=0.4, whole=True)
    return cv


@pic("cross", "Cross", "symbols")
def cross() -> Canvas:
    cv = Canvas()
    fill(cv, stroke(7, 7, 24, 24, 2.6) | stroke(24, 7, 7, 24, 2.6), tones((235, 40, 45), 5), soft=0.4, whole=True)
    return cv


@pic("warning", "Warning", "symbols")
def warning() -> Canvas:
    cv = Canvas()
    tri = [(C, 3), (29, 27), (2, 27)]
    shape = poly(tri) | path(tri + [tri[0]], 1.4)
    fill(cv, shape, tones((255, 195, 20), 5), soft=0.4)
    fill(cv, poly([(14, 10.5), (17, 10.5), (16.5, 20), (14.5, 20)]), (50, 35, 10))
    fill(cv, disc(C, 23.2, 1.5), (50, 35, 10))
    return cv


@pic("music", "Music", "symbols", 160)
def music() -> list[Canvas]:
    frames = []
    for k in range(4):
        cv = Canvas()
        da, db = [(0, 0), (-2, -1), (-3, -3), (-1, -2)][k]
        heads = ellipse(8.5, 24 + da, 3.6, 2.6) | ellipse(21.5, 22 + db, 3.6, 2.6)
        stems = rect(11, 8 + da, 2, 16) | rect(24, 6 + db, 2, 16)
        beam = poly([(11, 7 + da), (26, 4 + db), (26, 8.5 + db), (11, 11.5 + da)])
        col = tones((190, 90, 255), 5)
        fill(cv, beam | stems, col, whole=True, soft=0.4)
        fill(cv, heads, col, soft=0.5)
        sp = [(3, 6), (29, 15), (17, 28)][k % 3]
        cv.set(*sp, (255, 230, 255))
        for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            cv.set(sp[0] + ddx, sp[1] + ddy, (140, 90, 190))
        frames.append(cv)
    return frames


@pic("star", "Star", "symbols")
def star() -> Canvas:
    cv = Canvas()
    cx, cy = C, 16.5
    pts = poly(star_points(cx, cy, 15, 6.2))
    cv.glow(cx, cy, 14, (255, 160, 0), 0.25)
    ramp = tones((255, 190, 20), 5)
    light = math.atan2(-0.83, -0.55)
    for x, y in pts:
        a = math.atan2(y - cy, x - cx)
        tip = math.radians(round((math.degrees(a) + 90) / 72) * 72 - 90)
        side = 1 if math.sin(a - tip) > 0 else -1
        normal = tip + side * math.radians(55)
        v = 0.55 + 0.45 * math.cos(normal - light)
        cv.set(x, y, ramp[max(0, min(4, round(v * 4)))])
    return cv


@pic("lightning", "Lightning", "symbols")
def lightning() -> Canvas:
    cv = Canvas()
    bolt = poly([(19, 1), (7, 18), (14.5, 18), (11, 31), (25.5, 12), (17.5, 12), (23, 1)])
    cv.glow(16, 16, 15, (255, 170, 0), 0.3)
    fill(cv, bolt, tones((255, 205, 20), 5), soft=0.5)
    return cv


@pic("flag_pl", "Polish flag", "symbols", 160)
def flag_pl() -> list[Canvas]:
    frames = []
    x0, x1, y0, y1 = 7, 29, 5, 21
    for k in range(4):
        cv = Canvas()
        fill(cv, rect(4, 3, 2, 28), tones((180, 185, 200), 3), light=(-1, 0))
        fill(cv, disc(4.5, 2.5, 1.6), GOLD)
        for x in range(x0, x1 + 1):
            t = (x - x0) / (x1 - x0)
            ph = 2 * math.pi * (t * 1.4 - k / 4)
            off = 1.6 * math.sin(ph) * (0.25 + 0.75 * t)
            shade = 1 + 0.22 * math.cos(ph) * (0.3 + 0.7 * t)
            mid = (y0 + y1) / 2 + off
            for y in range(N):
                yy = y - off
                if y0 <= yy <= y1:
                    base = (245, 245, 250) if y < mid else (225, 20, 50)
                    cv.set(x, y, (min(255, int(base[0] * shade)), min(255, int(base[1] * shade)), min(255, int(base[2] * shade))))
        frames.append(cv)
    return frames


ARROW = [(C, 2.5), (28, 15), (20.5, 15), (20.5, 29), (10.5, 29), (10.5, 15), (3, 15)]


def _arrow(deg: float) -> Canvas:
    cv = Canvas()
    fill(cv, poly(rotate(ARROW, C, C, deg)), tones((40, 190, 255), 5), soft=0.45)
    return cv


@pic("arrow_up", "Arrow up", "symbols")
def arrow_up() -> Canvas:
    return _arrow(0)


@pic("arrow_right", "Arrow right", "symbols")
def arrow_right() -> Canvas:
    return _arrow(90)


@pic("arrow_down", "Arrow down", "symbols")
def arrow_down() -> Canvas:
    return _arrow(180)


@pic("arrow_left", "Arrow left", "symbols")
def arrow_left() -> Canvas:
    return _arrow(270)


@pic("power", "Power", "symbols")
def power() -> Canvas:
    cv = Canvas()
    col = tones((40, 200, 120), 5)
    fill(cv, ring(C, 17, 8.4, 11.6, -55, 235), col, soft=0.4, whole=True)
    fill(cv, rrect(14, 2, 4, 15, 1.6), col)
    return cv


@pic("thumbs_up", "Thumbs up", "symbols")
def thumbs_up() -> Canvas:
    cv = Canvas()
    line = (205, 120, 15)
    fill(cv, rect(3, 14, 6, 15), tones((40, 110, 220), 4), outline=(20, 50, 120))
    fill(cv, rrect(8, 13, 13, 16, 2), SKIN, outline=line)
    for i, y in enumerate((14, 17.6, 21.2, 24.8)):
        f = stroke(17, y + 1.5, 24.5 - i * 0.8, y + 1.5, 1.75)
        fill(cv, f, SKIN, outline=line)
    fill(cv, stroke(11.5, 13, 12.5, 4.5, 3.1) - rect(0, 14, N, N), SKIN, outline=line)
    return cv


# ===================================================================== space
@pic("planet", "Ringed planet", "space")
def planet() -> Canvas:
    cv = Canvas()
    stars(cv, [(3, 4, 150), (27, 3, 120), (5, 27, 100), (29, 25, 140), (24, 29, 80), (2, 15, 90), (12, 2, 70)])
    cx, cy, tilt = C, C, math.radians(-20)
    ca, sa = math.cos(tilt), math.sin(tilt)

    def ring_part(front: bool) -> Pts:
        def test(x: int, y: int) -> bool:
            u = (x - cx) * ca + (y - cy) * sa
            v = -(x - cx) * sa + (y - cy) * ca
            e_out = (u / 15.5) ** 2 + (v / 4.6) ** 2
            e_in = (u / 10.6) ** 2 + (v / 3.0) ** 2
            return e_out <= 1 and e_in > 1 and ((v > 0) == front)

        return region(test)

    band = [(235, 190, 120), (220, 150, 80), (240, 210, 150), (200, 120, 60), (230, 180, 110)]
    ring_t = [(140, 120, 100), (200, 180, 140), (240, 225, 190)]
    fill(cv, ring_part(False), ring_t, whole=True)
    body = disc(cx, cy, 8.6)
    for x, y in body:
        v = -(x - cx) * sa + (y - cy) * ca
        base = band[int((v + 9) / 3.6) % 5]
        nx, ny = (x - cx) / 8.6, (y - cy) / 8.6
        lit = 0.6 + 0.55 * (-0.55 * nx - 0.83 * ny)
        cv.set(x, y, scale(base, max(0.35, min(1.15, lit))))
    fill(cv, ring_part(True), ring_t, whole=True)
    return cv


@pic("rocket", "Rocket", "space", 100)
def rocket() -> list[Canvas]:
    frames = []
    trail = [(4, 0, 2), (27, 7, 3), (8, 13, 2), (24, 22, 2), (2, 25, 3), (29, 16, 2)]
    for k in range(4):
        cv = Canvas()
        for sx, sy, ln in trail:
            y = (sy + k * 8) % 32
            for j in range(ln):
                cv.set(sx, y - j, (90 - j * 25, 100 - j * 25, 140 - j * 30))
        flen = [6, 8, 7, 9][k]
        cv.glow(C, 26, 6, (255, 120, 0), 0.5)
        outer = region(lambda x, y, f=flen: 24 <= y <= 24 + f and abs(x - C) <= 2.6 * (1 - (y - 24) / (f + 1)) + 0.3)
        fill(cv, outer, (255, 110, 10))
        fill(cv, {p for p in outer if abs(p[0] - C) < 1.5 and p[1] < 24 + flen * 0.6}, (255, 230, 120))
        fins = poly([(11, 15), (6, 21), (6, 25), (11, 22)])
        fill(cv, fins | mirror_x(fins), tones((225, 40, 45), 4))
        body = region(lambda x, y: 4 <= y <= 23 and abs(x - C) <= 4.6 * min(1.0, math.sqrt(max(0.0, (y - 2.5) / 9))))
        fill(cv, body, tones((225, 230, 240), 4), soft=0.5)
        fill(cv, {p for p in body if p[1] <= 7}, tones((225, 40, 45), 4))
        fill(cv, disc(C, 13, 2.8), tones((150, 155, 170), 3))
        fill(cv, disc(C, 13, 1.8), tones((60, 160, 255), 3))
        cv.set(15, 12, GLINT)
        fill(cv, rect(13, 23, 6, 2), tones((110, 115, 130), 3))
        frames.append(cv)
    return frames


@pic("ufo", "UFO", "space", 160)
def ufo() -> list[Canvas]:
    frames = []
    cols = [(255, 60, 60), (255, 220, 40), (60, 230, 120), (60, 160, 255)]
    for k in range(4):
        cv = Canvas()
        stars(cv, [(3, 3, 140), (27, 5, 110), (9, 1, 80), (29, 12, 90), (1, 11, 70)])
        for y in range(18, N):
            t = (y - 18) / 13
            half = 3 + t * 8
            for x in range(N):
                if abs(x - C) <= half:
                    stripe = 0.25 if (y + k) % 4 == 0 else 0.0
                    cv.blend(x, y, (140, 255, 150), 0.18 + stripe * (1 - t) + 0.12 * (1 - t))
        fill(cv, ellipse(C, 11, 5.8, 5.2) - region(lambda x, y: y > 12), [(60, 140, 170), (110, 210, 230), (200, 250, 255)])
        saucer = ellipse(C, 13.5, 14, 3.6)
        fill(cv, saucer, SILVER, soft=0.5)
        fill(cv, ellipse(C, 16.2, 7, 1.4), (90, 95, 110))
        for i, x in enumerate((5, 10, 15, 20, 25)):
            c = cols[(i + k) % 4]
            cv.set(x + (1 if x > 15 else 0), 14, c)
            cv.add(x + (1 if x > 15 else 0), 13, c, 0.35)
        frames.append(cv)
    return frames


@pic("astronaut", "Astronaut", "space")
def astronaut() -> Canvas:
    cv = Canvas()
    stars(cv, [(2, 3, 140), (29, 4, 110), (27, 28, 120), (3, 29, 90), (30, 18, 80)])
    suit = tones((225, 230, 240), 4)
    fill(cv, rrect(8, 15, 16, 11, 2), tones((150, 155, 170), 3))
    fill(cv, stroke(9, 19, 4, 12.5, 2.2) | stroke(22, 19, 26.5, 25, 2.2), suit)
    fill(cv, rrect(10, 16, 12, 11, 2.5), suit, soft=0.4)
    fill(cv, rect(11, 26, 4, 4) | rect(17, 26, 4, 4), suit)
    fill(cv, rect(11, 29, 4, 2) | rect(17, 29, 4, 2), tones((150, 155, 170), 3))
    fill(cv, rect(13, 19, 6, 4), (90, 95, 115))
    dots(cv, [(14, 20), (16, 20), (17, 21)], (255, 70, 70))
    cv.set(15, 21, (60, 220, 255))
    fill(cv, disc(4, 11.5, 1.8), suit)
    fill(cv, disc(C, 10, 7.6), suit, soft=0.4)
    visor = ellipse(C, 10.5, 5.2, 4)
    fill(cv, visor, [(20, 25, 60), (40, 60, 130), (90, 120, 200)], light=(0.6, 0.8))
    dots(cv, [(12, 8), (13, 8), (12, 9), (19, 12)], (200, 230, 255))
    return cv


@pic("comet", "Comet", "space", 110)
def comet() -> list[Canvas]:
    frames = []
    hx, hy = 24.5, 7.5
    dx, dy = -0.72, 0.69
    rnd = _rng(11)
    parts = [(rnd(), (rnd() - 0.5) * 2) for _ in range(40)]
    for k in range(4):
        cv = Canvas()
        stars(cv, [(4, 4, 120), (12, 2, 90), (28, 20, 110), (20, 28, 80), (7, 15, 70)])
        for y in range(N):
            for x in range(N):
                along = (x - hx) * dx + (y - hy) * dy
                across = abs(-(x - hx) * dy + (y - hy) * dx)
                if 0 < along < 28:
                    width = 0.9 + along * 0.3
                    f = (1 - along / 28) ** 1.3 * max(0.0, 1 - across / width) * 0.8
                    if f > 0:
                        cv.add(x, y, lerp((120, 220, 255), (50, 60, 220), along / 28), f * 0.9)
        for s0, side in parts:
            s = (s0 + k / 4 * 0.25) % 1
            dist = 2 + s * 24
            spread = side * (0.6 + s * 4.5)
            x = hx + dx * dist - dy * spread
            y = hy + dy * dist + dx * spread
            col = lerp((210, 245, 255), (90, 110, 255), s)
            cv.plot_aa(x, y, col, (1 - s) * 1.1)
        cv.glow(hx, hy, 6, (120, 200, 255), 0.8)
        fill(cv, disc(hx, hy, 1.8), (255, 255, 255))
        frames.append(cv)
    return frames


@pic("galaxy", "Galaxy", "space", 160)
def galaxy() -> list[Canvas]:
    frames = []
    rnd = _rng(23)
    arm = []
    for _ in range(120):
        t = rnd()
        r = 1.5 + t * 13.5
        a = t * 3.1 + (rnd() - 0.5) * (0.4 + 0.5 * t)
        arm.append((r, a, rnd()))
    for k in range(6):
        cv = Canvas()
        rot = k * math.pi / 6
        cv.glow(C, C, 14, (70, 40, 120), 0.5)
        cv.glow(C, C, 7, (255, 200, 150), 0.9)
        for r, a, b in arm:
            for flip in (0, math.pi):
                ang = a + flip + rot
                x = C + r * math.cos(ang)
                y = C + r * math.sin(ang) * 0.8
                col = lerp((255, 210, 230), (90, 120, 255), r / 15)
                cv.plot_aa(x, y, col, 0.45 + 0.45 * b)
        frames.append(cv)
    return frames


# ================================================================== catalogue
_CACHE: dict[str, dict[str, Any]] | None = None
_LIST: list[dict[str, Any]] | None = None
_LOCK = threading.Lock()


def _build() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for gid, name, category, make, ms in _ENTRIES:
        made = make()
        frames = made if isinstance(made, list) else [made]
        raws = [c.to_bytes() for c in frames]
        if isinstance(ms, list):
            durations = [int(d) for d in ms]
        else:
            durations = [int(ms) if len(raws) > 1 and ms else 1000] * len(raws)
        out[gid] = {"id": gid, "name": name, "category": category, "frames": raws, "durations": durations}
    return out


def _catalogue() -> dict[str, dict[str, Any]]:
    global _CACHE  # noqa: PLW0603
    if _CACHE is None:
        with _LOCK:
            if _CACHE is None:
                _CACHE = _build()
    return _CACHE


def gallery_list() -> list[dict[str, Any]]:
    """Every picture: id, name, category, animated, frame count and a 32x32 thumbnail (b64)."""
    global _LIST  # noqa: PLW0603
    if _LIST is None:
        _LIST = [
            {
                "id": e["id"],
                "name": e["name"],
                "category": e["category"],
                "animated": len(e["frames"]) > 1,
                "frames": len(e["frames"]),
                "thumb": frame_to_b64(e["frames"][0]),
            }
            for e in _catalogue().values()
        ]
    return [dict(e) for e in _LIST]


def get_entry(entry_id: str, w: int = N, h: int = N) -> dict[str, Any]:
    """One picture with its frames fitted to w x h and per-frame durations in ms."""
    e = _catalogue().get(entry_id) if isinstance(entry_id, str) else None
    if e is None:
        raise ValueError(f"unknown gallery picture {entry_id!r}")
    w, h = int(w), int(h)
    if w < 1 or h < 1:
        raise ValueError(f"bad size {w}x{h}")
    frames = list(e["frames"]) if (w, h) == (N, N) else [fit_frame(f, N, N, w, h) for f in e["frames"]]
    return {"id": e["id"], "name": e["name"], "category": e["category"], "frames": frames, "durations": list(e["durations"])}
