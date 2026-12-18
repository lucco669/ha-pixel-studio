"""Effects, part A: classic, nature, space and calm.

Every effect is a pure function of time where it can be: an effect with
``loop_seconds`` draws frame t and frame t + loop_seconds identically (all its
motion uses whole numbers of cycles per loop), so it can be baked into a GIF.
Simulations (fire, snow, rain, storms) keep state and use the real time step.

Geometry scales with the panel: ``self.s`` is the short side divided by 32
(object sizes), ``self.sa`` the square root of the area divided by 32 (pattern
sizes), so a 64x64 panel shows the same scene with finer detail.
"""

from __future__ import annotations

import math
from typing import Any

from .canvas import BLACK, RGB, WHITE, Canvas, gradient, lerp, palette, scale, solid
from .effects import Effect, Param, register

TAU = math.tau
_SN = 1024
_SIN = [math.sin(TAU * i / _SN) for i in range(_SN)]
_BLACK3 = bytes(3)


# ------------------------------------------------------------------ helpers
def _speed() -> Param:
    return Param("speed", "Speed", "int", 5, 1, 10)


def _clamp01(v: float) -> float:
    return 0.0 if v <= 0 else 1.0 if v >= 1 else v


def _smooth(e0: float, e1: float, v: float) -> float:
    k = _clamp01((v - e0) / (e1 - e0))
    return k * k * (3 - 2 * k)


def _frac(v: float) -> float:
    return v - math.floor(v)


def _stops(value: Any) -> list[RGB]:
    """Palette stops; a single colour becomes a small dark-to-light range of it."""
    st = palette(value)
    if len(st) == 1:
        c = st[0]
        return [scale(c, 0.3), c, lerp(c, WHITE, 0.5), c]
    return list(st)


def _lut(stops: list[RGB], n: int = 256, wrap: bool = True, dark: float = 0.0, bands: int = 1) -> list[RGB]:
    out = []
    for i in range(n):
        c = gradient(stops, i / n, wrap=True) if wrap else gradient(stops, i / (n - 1))
        if dark:
            f = 1 - dark * (0.5 - 0.5 * math.cos(TAU * bands * i / n))
            c = scale(c, f)
        out.append(c)
    return out


def _blut(lut: list[RGB]) -> list[bytes]:
    return [bytes(c) for c in lut]


def _shades(lut: list[RGB], levels: int = 16) -> list[list[bytes]]:
    """[level][index] -> 3 bytes: the palette at `levels` brightness steps (0 = black)."""
    return [[bytes((c[0] * lv // (levels - 1), c[1] * lv // (levels - 1), c[2] * lv // (levels - 1))) for c in lut] for lv in range(levels)]


def _b8(vals: list[float]) -> bytes:
    return bytes(255 if v >= 255 else 0 if v <= 0 else int(v) for v in vals)


def _noise_tex(rng: Any, size: int = 64, cells: int = 4, octaves: int = 3) -> list[float]:
    """Tileable value-noise fBm, size x size floats in 0..1 (size a power of two)."""
    tex = [0.0] * (size * size)
    amp = 1.0
    c = cells
    for _ in range(octaves):
        grid = [rng.random() for _ in range(c * c)]
        step = size / c
        fxs = []
        for x in range(size):
            g = x / step
            i = int(g)
            f = g - i
            fxs.append((i % c, (i + 1) % c, f * f * (3 - 2 * f)))
        for y in range(size):
            g = y / step
            iy = int(g)
            fy = g - iy
            fy = fy * fy * (3 - 2 * fy)
            r0 = (iy % c) * c
            r1 = ((iy + 1) % c) * c
            row = y * size
            for x, (x0, x1, fx) in enumerate(fxs):
                a = grid[r0 + x0]
                top = a + (grid[r0 + x1] - a) * fx
                b = grid[r1 + x0]
                bot = b + (grid[r1 + x1] - b) * fx
                tex[row + x] += (top + (bot - top) * fy) * amp
        amp *= 0.5
        c *= 2
    lo, hi = min(tex), max(tex)
    k = 1.0 / ((hi - lo) or 1.0)
    return [(v - lo) * k for v in tex]


def _sample(tex: list[float], size: int, w: int, h: int, ox: float, oy: float, sc: float, scy: float | None = None) -> list[float]:
    """Bilinear samples of a tileable texture at (x*sc+ox, y*scy+oy) for every pixel."""
    m = size - 1
    if scy is None:
        scy = sc
    cols = []
    for x in range(w):
        u = x * sc + ox
        iu = math.floor(u)
        cols.append((iu & m, (iu + 1) & m, u - iu))
    out: list[float] = []
    ap = out.append
    for y in range(h):
        v = y * scy + oy
        iv = math.floor(v)
        fv = v - iv
        r0 = (iv & m) * size
        r1 = ((iv + 1) & m) * size
        for i0, i1, fu in cols:
            a = tex[r0 + i0]
            top = a + (tex[r0 + i1] - a) * fu
            b = tex[r1 + i0]
            bot = b + (tex[r1 + i1] - b) * fu
            ap(top + (bot - top) * fv)
    return out


class _Light:
    """Float RGB light buffer: additive glows and sub-pixel points, then one Canvas."""

    __slots__ = ("w", "h", "r", "g", "b")

    def __init__(self, w: int, h: int, bg: tuple[list[float], list[float], list[float]] | None = None) -> None:
        self.w, self.h = w, h
        if bg is None:
            n = w * h
            self.r, self.g, self.b = [0.0] * n, [0.0] * n, [0.0] * n
        else:
            self.r, self.g, self.b = list(bg[0]), list(bg[1]), list(bg[2])

    def add(self, x: int, y: int, c: RGB, a: float) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            i = y * self.w + x
            self.r[i] += c[0] * a
            self.g[i] += c[1] * a
            self.b[i] += c[2] * a

    def put(self, x: int, y: int, c: RGB, a: float = 1.0) -> None:
        """Blend c over the pixel with opacity a."""
        if 0 <= x < self.w and 0 <= y < self.h:
            i = y * self.w + x
            self.r[i] += (c[0] - self.r[i]) * a
            self.g[i] += (c[1] - self.g[i]) * a
            self.b[i] += (c[2] - self.b[i]) * a

    def plot(self, x: float, y: float, c: RGB, a: float = 1.0) -> None:
        x0, y0 = math.floor(x), math.floor(y)
        fx, fy = x - x0, y - y0
        self.add(x0, y0, c, a * (1 - fx) * (1 - fy))
        self.add(x0 + 1, y0, c, a * fx * (1 - fy))
        self.add(x0, y0 + 1, c, a * (1 - fx) * fy)
        self.add(x0 + 1, y0 + 1, c, a * fx * fy)

    def line(self, x0: float, y0: float, x1: float, y1: float, c: RGB, a: float = 1.0, a1: float | None = None) -> None:
        """Soft line; brightness fades from a to a1 along it."""
        if a1 is None:
            a1 = a
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) * 1.5))
        for k in range(n + 1):
            f = k / n
            self.plot(x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, c, (a + (a1 - a) * f) * 0.7)

    def glow(self, cx: float, cy: float, rad: float, c: RGB, a: float = 1.0) -> None:
        if rad <= 0 or a <= 0:
            return
        w = self.w
        r2 = rad * rad
        x0, x1 = max(0, math.ceil(cx - rad)), min(w - 1, math.floor(cx + rad))
        y0, y1 = max(0, math.ceil(cy - rad)), min(self.h - 1, math.floor(cy + rad))
        cr, cg, cb = c[0] * a, c[1] * a, c[2] * a
        R, G, B = self.r, self.g, self.b
        inv = 1.0 / r2
        for y in range(y0, y1 + 1):
            dy2 = (y - cy) * (y - cy)
            if dy2 >= r2:
                continue
            row = y * w
            for x in range(x0, x1 + 1):
                d2 = (x - cx) * (x - cx) + dy2
                if d2 < r2:
                    f = 1 - d2 * inv
                    f *= f
                    i = row + x
                    R[i] += cr * f
                    G[i] += cg * f
                    B[i] += cb * f

    def disc(self, cx: float, cy: float, rad: float, c: RGB, a: float = 1.0) -> None:
        """Antialiased filled disc (blended)."""
        x0, x1 = max(0, math.floor(cx - rad - 1)), min(self.w - 1, math.ceil(cx + rad + 1))
        y0, y1 = max(0, math.floor(cy - rad - 1)), min(self.h - 1, math.ceil(cy + rad + 1))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                d = math.hypot(x - cx, y - cy)
                cov = _clamp01(rad + 0.5 - d)
                if cov > 0:
                    self.put(x, y, c, cov * a)

    def canvas(self) -> Canvas:
        w, h = self.w, self.h
        buf = bytearray(w * h * 3)
        buf[0::3] = _b8(self.r)
        buf[1::3] = _b8(self.g)
        buf[2::3] = _b8(self.b)
        return Canvas.from_bytes(w, h, buf)


def _vgrad(h: int, stops: list[tuple[float, RGB]]) -> list[RGB]:
    """Row colours for a vertical gradient given (position 0..1, colour) stops."""
    out = []
    for y in range(h):
        p = y / max(1, h - 1)
        for k in range(len(stops) - 1):
            p0, c0 = stops[k]
            p1, c1 = stops[k + 1]
            if p <= p1 or k == len(stops) - 2:
                out.append(lerp(c0, c1, (p - p0) / ((p1 - p0) or 1)))
                break
    return out


def _rows_bg(w: int, rows: list[RGB]) -> tuple[list[float], list[float], list[float]]:
    r: list[float] = []
    g: list[float] = []
    b: list[float] = []
    for c in rows:
        r += [float(c[0])] * w
        g += [float(c[1])] * w
        b += [float(c[2])] * w
    return r, g, b


class _Base(Effect):
    """Shared geometry: centre, scale, and an init() hook."""

    def setup(self) -> None:
        self.s = min(self.w, self.h) / 32.0
        # Pattern scale: by area, so wide panels (64x16) do not get crowded patterns.
        self.sa = math.sqrt(self.w * self.h) / 32.0
        self.cx = (self.w - 1) / 2.0
        self.cy = (self.h - 1) / 2.0
        self.init()

    def init(self) -> None:
        pass


class _Loop(_Base):
    """A periodic effect: everything is a function of phase = t / loop_seconds."""

    base_loop = 8.0
    loop_seconds: float | None = 8.0

    def setup(self) -> None:
        sp = self.p.get("speed")
        self.loop_seconds = self.base_loop * 5.0 / sp if sp else self.base_loop
        super().setup()

    def phase(self, t: float) -> float:
        return (t / self.loop_seconds) % 1.0


class _Clock:
    """Time step helper for simulations (robust to uneven or backward steps)."""

    def __init__(self) -> None:
        self.last: float | None = None

    def step(self, t: float, cap: float = 0.5) -> float:
        if self.last is None or t < self.last:
            self.last = t
            return 0.0
        dt = min(cap, t - self.last)
        self.last = t
        return dt


# =================================================================== CLASSIC
@register
class Plasma(_Loop):
    id = "plasma"
    name = "Plasma"
    category = "classic"
    icon = "mdi:blur"
    description = "Liquid colour plasma flowing through the palette."
    params = [Param("palette", "Colours", "palette", "rainbow"), _speed(), Param("size", "Size", "int", 5, 1, 10)]
    fps = 12.0
    base_loop = 12.0

    def init(self) -> None:
        self.lut = _blut(_lut(_stops(self.p["palette"]), dark=0.3, bands=2))
        self.k = TAU * (2.4 - 0.16 * self.p["size"]) / (32 * self.sa)
        self.kd = self.k * _SN / TAU * 1.2

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h, k = self.w, self.h, self.k
        sin = math.sin
        ax = [sin(x * k + A) for x in range(w)]
        ay = [sin(y * k * 0.83 - 2 * A + 1.3) for y in range(h)]
        ad = [sin(i * k * 0.6 + 3 * A + 0.4) for i in range(w + h)]
        mx = self.cx + self.cx * 0.7 * sin(A + 0.5)
        my = self.cy + self.cy * 0.7 * sin(2 * A)
        dx2 = [(x - mx) ** 2 for x in range(w)]
        o4 = int(ph * _SN * 2)
        kd = self.kd
        shift = ph * 256
        S, lut, sq = _SIN, self.lut, math.sqrt
        out = []
        ap = out.append
        for y in range(h):
            ayy = ay[y]
            dyy = (y - my) ** 2
            off = h - 1 - y
            for x in range(w):
                v = ax[x] + ayy + ad[x + off] + S[int(sq(dx2[x] + dyy) * kd - o4) & 1023]
                ap(lut[int(v * 32 + shift) & 255])
        return Canvas.from_bytes(w, h, b"".join(out))


@register
class RainbowWave(_Loop):
    id = "rainbow_wave"
    name = "Rainbow wave"
    category = "classic"
    icon = "mdi:looks"
    description = "Bands of colour rolling across the panel."
    params = [
        Param("palette", "Colours", "palette", "rainbow"),
        _speed(),
        Param("shape", "Shape", "choice", "diagonal", options=["diagonal", "rings", "swirl", "waves"]),
        Param("size", "Band size", "int", 5, 1, 10),
    ]
    fps = 12.0
    base_loop = 6.0

    def init(self) -> None:
        self.lut = _blut(_lut(_stops(self.p["palette"])))
        cycles = 1.7 - 0.13 * self.p["size"]
        per = 256 * cycles / (32 * self.sa)
        shape = self.p["shape"]
        base = []
        for y in range(self.h):
            for x in range(self.w):
                dx, dy = x - self.cx, y - self.cy
                if shape == "diagonal":
                    v = (x + y) * per * 0.6
                elif shape == "rings":
                    v = math.hypot(dx, dy) * per
                elif shape == "swirl":
                    v = (math.atan2(dy, dx) / TAU) * 512 + math.hypot(dx, dy) * per * 0.7
                else:
                    v = x * per * 0.8
                base.append(v)
        self.base = base
        self.ky = TAU / (24 * self.sa)

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h = self.w, self.h
        amp = 26 if self.p["shape"] == "waves" else 10
        wob = [amp * math.sin(y * self.ky + A) for y in range(h)]
        shift = ph * 256
        lut, base = self.lut, self.base
        out = []
        ap = out.append
        i = 0
        for y in range(h):
            o = wob[y] - shift
            for _x in range(w):
                ap(lut[int(base[i] + o) & 255])
                i += 1
        return Canvas.from_bytes(w, h, b"".join(out))


@register
class Kaleidoscope(_Loop):
    id = "kaleidoscope"
    name = "Kaleidoscope"
    category = "classic"
    icon = "mdi:flower-tulip-outline"
    description = "Mirrored stained-glass patterns turning around the centre."
    params = [Param("palette", "Colours", "palette", "neon"), _speed(), Param("segments", "Mirrors", "int", 6, 3, 10)]
    fps = 10.0
    base_loop = 16.0

    def init(self) -> None:
        self.lut = _blut(_lut(_stops(self.p["palette"]), dark=0.92, bands=3))
        R = 16.0 * self.sa
        self.pol = []
        for y in range(self.h):
            for x in range(self.w):
                dx, dy = (x - self.cx) / R, (y - self.cy) / R
                self.pol.append((math.hypot(dx, dy), math.atan2(dy, dx)))
        self.seg = TAU / self.p["segments"]

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        sin, cos, hyp = math.sin, math.cos, math.hypot
        rot = A
        seg, half = self.seg, self.seg / 2
        p1x, p1y = 0.5 + 0.3 * sin(2 * A), 0.15 + 0.12 * sin(3 * A + 1)
        p2x, p2y = 0.25 + 0.2 * cos(A + 2), 0.35 + 0.2 * sin(2 * A + 0.3)
        p3x, p3y = 0.8 + 0.25 * sin(3 * A + 4), 0.05 + 0.1 * cos(A)
        o1, o2, o3 = int(ph * _SN * 3), int(ph * _SN * 2), int(ph * _SN * 4)
        K1, K2, K3 = _SN * 1.3, _SN * 0.9, _SN * 1.7
        shift = ph * 512
        S, lut = _SIN, self.lut
        out = []
        ap = out.append
        for r, th in self.pol:
            a = (th + rot) % seg
            if a > half:
                a = seg - a
            u, v = r * cos(a), r * sin(a)
            val = (
                S[int(hyp(u - p1x, v - p1y) * K1 - o1) & 1023]
                + S[int(hyp(u - p2x, v - p2y) * K2 + o2) & 1023]
                + S[int(hyp(u - p3x, v - p3y) * K3 - o3) & 1023]
            )
            ap(lut[int(val * 30 + r * 60 + shift) & 255])
        return Canvas.from_bytes(self.w, self.h, b"".join(out))


@register
class Metaballs(_Loop):
    id = "metaballs"
    name = "Metaballs"
    category = "classic"
    icon = "mdi:molecule"
    description = "Glossy blobs of colour that melt into each other."
    params = [Param("palette", "Colours", "palette", "party"), _speed(), Param("count", "Blobs", "int", 5, 2, 8)]
    fps = 10.0
    base_loop = 12.0

    def init(self) -> None:
        st = _stops(self.p["palette"])
        n = self.p["count"]
        rng = self.rng
        self.balls = []
        for i in range(n):
            c = gradient(st, i / n, wrap=True)
            self.balls.append(
                (
                    rng.choice((1, 2, 3)), rng.choice((1, 2)), rng.random() * TAU, rng.random() * TAU,
                    (rng.uniform(3.4, 5.0) * self.s) ** 2, c,
                )
            )

    def render(self, t: float) -> Canvas:
        A = TAU * self.phase(t)
        w, h = self.w, self.h
        ax, ay = self.cx * 0.78, self.cy * 0.78
        balls = []
        for kx, ky, px, py, r2, c in self.balls:
            bx = self.cx + ax * math.sin(kx * A + px)
            by = self.cy + ay * math.sin(ky * A + py)
            balls.append(([(x - bx) ** 2 for x in range(w)], by, r2, c[0], c[1], c[2]))
        out = []
        ap = out.append
        for y in range(h):
            rows = [(dx, (y - by) ** 2 + 0.6, r2, cr, cg, cb) for dx, by, r2, cr, cg, cb in balls]
            for x in range(w):
                F = W = R = G = B = 0.0
                for dx, dy, r2, cr, cg, cb in rows:
                    f = r2 / (dx[x] + dy)
                    F += f
                    f2 = f * f
                    W += f2
                    R += cr * f2
                    G += cg * f2
                    B += cb * f2
                if F < 0.4:
                    ap(_BLACK3)
                    continue
                if F < 1.0:
                    k = (F - 0.4) / 0.6
                    k = k * k * 0.32 / W
                    wm = 0.0
                else:
                    k = (0.8 + 0.2 * _clamp01((F - 1) * 0.6)) / W
                    wm = _clamp01((F - 2.6) * 0.15) * 0.35
                R = R * k
                G = G * k
                B = B * k
                if wm:
                    R += (255 - R) * wm
                    G += (255 - G) * wm
                    B += (255 - B) * wm
                ap(bytes((int(R) if R < 255 else 255, int(G) if G < 255 else 255, int(B) if B < 255 else 255)))
        return Canvas.from_bytes(w, h, b"".join(out))


@register
class Tunnel(_Loop):
    id = "tunnel"
    name = "Tunnel"
    category = "classic"
    icon = "mdi:rotate-orbit"
    description = "Flying down an endless chequered tunnel."
    params = [Param("palette", "Colours", "palette", "neon"), _speed()]
    fps = 12.0
    base_loop = 6.0

    def init(self) -> None:
        w, h = self.w, self.h
        W2, H2 = w * 2, h * 2
        R = min(w, h) / 2.0
        K = 14.0 * R
        self.W2 = W2
        self.D, self.U, self.F1, self.F2 = [], [], [], []
        for Y in range(H2):
            for X in range(W2):
                dx, dy = X - w + 0.5, Y - h + 0.5
                r = math.hypot(dx, dy)
                self.D.append(int(K / max(r, 0.5)))
                self.U.append(int((math.atan2(dy, dx) / TAU + 0.5) * 256) & 255)
                f = _clamp01((r / R) * 1.25) ** 1.3
                self.F1.append(int(f * 15))
                self.F2.append(int(f * 15 * 0.28))
        self.sh = _shades(_lut(_stops(self.p["palette"])), 16)

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h = self.w, self.h
        ox = int(round(w / 2 + w * 0.16 * math.sin(A)))
        oy = int(round(h / 2 + h * 0.16 * math.sin(2 * A + 1)))
        mv = int(ph * 256)
        rot = int(ph * 256)
        cs = int(ph * 256)
        D, U, F1, F2, sh, W2 = self.D, self.U, self.F1, self.F2, self.sh, self.W2
        out = []
        ap = out.append
        for y in range(h):
            j = (y + oy) * W2 + ox
            for _x in range(w):
                v = D[j] + mv
                u = U[j] + rot
                lvl = F1[j] if ((v >> 3) ^ (u >> 4)) & 1 else F2[j]
                ap(sh[lvl][(v * 2 + cs) & 255])
                j += 1
        return Canvas.from_bytes(w, h, b"".join(out))


@register
class Ripples(_Loop):
    id = "ripples"
    name = "Water drops"
    category = "classic"
    icon = "mdi:water"
    description = "Drops falling into dark water, rings spreading out."
    params = [Param("color", "Colour", "color", "cyan"), _speed(), Param("density", "Drops", "int", 5, 1, 10)]
    fps = 12.0
    base_loop = 8.0

    def init(self) -> None:
        rng = self.rng
        n = 2 + self.p["density"]
        self.drops = []
        for i in range(n):
            self.drops.append(((i + rng.uniform(0.0, 0.7)) / n, rng.uniform(0.15, 0.85) * self.w, rng.uniform(0.15, 0.85) * self.h))
        self.col = solid(self.p["color"], (0, 230, 255))
        self.bgrows = _vgrad(self.h, [(0, (0, 6, 22)), (1, (0, 16, 44))])

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        L = self.loop_seconds
        w, h, s = self.w, self.h, self.s
        v = 9.0 * s * self.base_loop / L  # ring speed in px/s (scales with the speed setting)
        active = []
        for t0, x0, y0 in self.drops:
            age = ((ph - t0) % 1.0) * L
            amp = 1.7 * math.exp(-age * 0.6 * self.base_loop / L)
            if amp < 0.06:
                continue
            active.append((x0, y0, age * v, amp, age * self.base_loop / L))
        cr, cg, cb = self.col
        out = []
        ap = out.append
        sq = math.sqrt
        width = 1.45 * max(1.0, s)
        for y in range(h):
            bg = self.bgrows[y]
            for x in range(w):
                I = 0.0
                for x0, y0, r, amp, age in active:
                    d = sq((x - x0) ** 2 + (y - y0) ** 2)
                    e = d - r
                    if e > width:
                        continue
                    if e > -width:
                        q = 1 - abs(e) / width
                        I += amp * q * q
                    e2 = d - r * 0.62
                    if -width < e2 < width:
                        q = 1 - abs(e2) / width
                        I += amp * 0.45 * q * q
                    if age < 0.25 and d < 2.2 * s:
                        I += (1 - age / 0.25) * (1 - d / (2.2 * s)) * 1.5
                if I <= 0.01:
                    ap(bytes(bg))
                    continue
                wm = _clamp01(I - 0.75) * 0.8
                R = bg[0] + cr * I + (255 - cr) * wm
                G = bg[1] + cg * I + (255 - cg) * wm
                B = bg[2] + cb * I + (255 - cb) * wm
                ap(bytes((int(R) if R < 255 else 255, int(G) if G < 255 else 255, int(B) if B < 255 else 255)))
        return Canvas.from_bytes(w, h, b"".join(out))


@register
class MatrixRain(_Loop):
    id = "matrix"
    name = "Digital rain"
    category = "classic"
    icon = "mdi:matrix"
    description = "Streams of glowing glyphs pouring down the screen."
    params = [Param("color", "Colour", "color", "green"), _speed(), Param("density", "Streams", "int", 6, 1, 10)]
    fps = 12.0
    base_loop = 8.0

    def init(self) -> None:
        rng = self.rng
        w, h = self.w, self.h
        dens = self.p["density"]
        self.streams = []
        for x in range(w):
            for k in range(2):
                if k and rng.random() > dens / 12:
                    continue
                if not k and rng.random() > 0.35 + dens * 0.065:
                    continue
                ln = rng.randint(max(3, int(h * 0.3)), max(4, int(h * 0.7)))
                self.streams.append((x, rng.choice((2, 3, 3, 4)), rng.random(), ln, rng.uniform(0.6, 1.0)))
        self.glyph = [rng.random() for _ in range(w * h)]
        self.qoff = [rng.randrange(6) for _ in range(w * h)]
        col = solid(self.p["color"], (0, 220, 30))
        self.levels = [bytes(scale(col, i / 31)) for i in range(32)]
        self.head = bytes(lerp(col, WHITE, 0.75))

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        w, h = self.w, self.h
        M = 48
        step = int(ph * M) % M
        buf = bytearray(w * h * 3)
        lv, G, Q = self.levels, self.glyph, self.qoff
        for x, k, off, ln, dim in self.streams:
            pos = ((ph * k + off) % 1.0) * (h + ln)
            hy = int(pos)
            for yy in range(max(0, hy - ln + 1), min(h, hy)):
                d = hy - yy
                b = (1 - d / ln) ** 1.15 * dim
                cell = yy * w + x
                g = 0.55 + 0.45 * _frac(G[cell] * 7.3 + ((step + Q[cell]) // 6) * 0.371)
                lvl = int(b * g * 31)
                i = cell * 3
                if lvl * 8 > buf[i] + buf[i + 1] + buf[i + 2] // 4:
                    buf[i : i + 3] = lv[lvl]
            if 0 <= hy < h:
                i = (hy * w + x) * 3
                buf[i : i + 3] = self.head
        return Canvas.from_bytes(w, h, buf)


@register
class LavaLamp(_Loop):
    id = "lava_lamp"
    name = "Lava lamp"
    category = "classic"
    icon = "mdi:lava-lamp"
    description = "Warm wax blobs rising, merging and sinking again."
    params = [Param("palette", "Colours", "palette", "lava"), _speed(), Param("count", "Blobs", "int", 5, 2, 8)]
    fps = 10.0
    base_loop = 16.0

    def init(self) -> None:
        rng = self.rng
        n = self.p["count"]
        self.blobs = []
        for i in range(n):
            self.blobs.append(
                (
                    (i + 0.5) / n * self.w + rng.uniform(-1, 1) * self.s,
                    rng.choice((1, 1, 2)), rng.random() * TAU, rng.random() * TAU,
                    (rng.uniform(3.0, 4.6) * self.s) ** 2,
                )
            )
        st = _stops(self.p["palette"])
        self.wax = [gradient(st, 0.25 + 0.47 * i / 63) for i in range(64)]
        base = gradient(st, 0.3)
        self.bg = [scale(base, 0.05 + 0.25 * (y / max(1, self.h - 1)) ** 2.5) for y in range(self.h)]
        self.glow = scale(base, 0.5)
        self.pool = (2.2 * self.s) ** 2

    def render(self, t: float) -> Canvas:
        A = TAU * self.phase(t)
        w, h = self.w, self.h
        amp = h * 0.36
        bl = []
        for x0, k, p, q, r2 in self.blobs:
            by = self.cy + amp * math.sin(k * A + p)
            bx = x0 + self.w * 0.06 * math.sin(A + q)
            bl.append(([(x - bx) ** 2 for x in range(w)], by, r2))
        pool = self.pool
        out = []
        ap = out.append
        wax, glow = self.wax, self.glow
        for y in range(h):
            rows = [(dx, (y - by) ** 2 + 0.5, r2) for dx, by, r2 in bl]
            fb = pool / ((h + 1.2 - y) ** 2) * 1.2 + pool / ((y + 2.0) ** 2) * 0.5
            bg = self.bg[y]
            for x in range(w):
                F = fb
                for dx, dy, r2 in rows:
                    F += r2 / (dx[x] + dy)
                if F >= 1.0:
                    c = wax[min(63, int((1 - 1 / F) * 95 + (y / h) * 10))]
                    ap(bytes(c))
                elif F > 0.45:
                    k = ((F - 0.45) / 0.55) ** 2 * 0.45
                    ap(bytes((min(255, int(bg[0] + glow[0] * k)), min(255, int(bg[1] + glow[1] * k)), min(255, int(bg[2] + glow[2] * k)))))
                else:
                    ap(bytes(bg))
        return Canvas.from_bytes(w, h, b"".join(out))


@register
class Spiral(_Loop):
    id = "spiral"
    name = "Spiral"
    category = "classic"
    icon = "mdi:camera-iris"
    description = "Hypnotic glowing spiral arms turning inwards."
    params = [Param("palette", "Colours", "palette", "rainbow"), _speed(), Param("arms", "Arms", "int", 3, 1, 6)]
    fps = 12.0
    base_loop = 8.0

    def init(self) -> None:
        arms = self.p["arms"]
        R = min(self.w, self.h) / 2.0
        self.arm, self.cb = [], []
        for y in range(self.h):
            for x in range(self.w):
                dx, dy = x - self.cx, y - self.cy
                r = math.hypot(dx, dy)
                th = math.atan2(dy, dx) / TAU
                self.arm.append((th * arms + math.log(r / R + 0.12) * 1.1) * 256)
                self.cb.append(r / R * 140)
        prof = []
        for i in range(256):
            v = 0.5 + 0.5 * math.cos(TAU * i / 256)
            prof.append(int(15 * (0.06 + 0.94 * v**1.6)))
        self.prof = prof
        self.sh = _shades(_lut(_stops(self.p["palette"])), 16)

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        off = ph * 256 * 2
        coff = ph * 256
        P, sh = self.prof, self.sh
        out = [sh[P[int(a - off) & 255]][int(c - coff) & 255] for a, c in zip(self.arm, self.cb)]
        return Canvas.from_bytes(self.w, self.h, b"".join(out))


@register
class Breathe(_Loop):
    id = "breathe"
    name = "Breathing"
    category = "classic"
    icon = "mdi:circle-slice-8"
    description = "One colour gently breathing in and out; a palette changes colour each breath."
    params = [Param("palette", "Colour", "palette", "cyan"), _speed()]
    fps = 12.0
    base_loop = 5.0

    def init(self) -> None:
        self.cols = palette(self.p["palette"])
        self.loop_seconds *= len(self.cols)
        R = math.hypot(self.w / 2, self.h / 2)
        self.rl = []
        for y in range(self.h):
            for x in range(self.w):
                r = math.hypot(x - self.cx, y - self.cy) / R
                self.rl.append(min(15, int(r * r * 16)))

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        n = len(self.cols)
        pos = ph * n
        i = int(pos) % n
        f = pos - int(pos)
        b = 0.5 - 0.5 * math.cos(TAU * f)
        b = 0.04 + 0.96 * b**1.5
        c = self.cols[i]
        tbl = []
        for lv in range(16):
            k = b * (1.0 - 0.5 * lv / 15)
            core = (1 - lv / 15) ** 2 * b * b * 0.28
            cc = scale(c, k)
            tbl.append(bytes(lerp(cc, WHITE, core)))
        return Canvas.from_bytes(self.w, self.h, b"".join([tbl[v] for v in self.rl]))


@register
class Twinkle(_Loop):
    id = "twinkle"
    name = "Twinkle"
    category = "classic"
    icon = "mdi:star-four-points"
    description = "Coloured lights sparkling on and off."
    params = [Param("palette", "Colours", "palette", "rainbow"), _speed(), Param("density", "Density", "int", 5, 1, 10)]
    fps = 12.0
    base_loop = 6.0

    def init(self) -> None:
        rng = self.rng
        st = _stops(self.p["palette"])
        n = max(4, int(self.w * self.h * (0.04 + 0.018 * self.p["density"])))
        cells = rng.sample(range(self.w * self.h), min(n, self.w * self.h))
        self.stars = []
        for cell in cells:
            c = lerp(gradient(st, rng.random(), wrap=True), WHITE, 0.15)
            self.stars.append((cell % self.w, cell // self.w, c, rng.choice((1, 1, 2)), rng.random(), rng.random() < 0.22))

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        L = _Light(self.w, self.h)
        for x, y, c, k, off, big in self.stars:
            b = math.sin(TAU * (k * ph + off))
            if b <= 0:
                continue
            b = b**1.5
            L.add(x, y, c, b)
            if big and b > 0.25:
                a = (b - 0.25) * 0.45
                L.add(x - 1, y, c, a)
                L.add(x + 1, y, c, a)
                L.add(x, y - 1, c, a)
                L.add(x, y + 1, c, a)
        return L.canvas()


# ==================================================================== NATURE
@register
class Fire(_Loop):
    id = "fire"
    name = "Fire"
    category = "nature"
    icon = "mdi:fire"
    description = "Dancing flames with drifting embers."
    params = [
        Param("palette", "Colours", "palette", "fire"),
        Param("height", "Flame height", "int", 5, 1, 10),
        _speed(),
        Param("embers", "Embers", "bool", True),
    ]
    fps = 12.0
    base_loop = 4.0

    def init(self) -> None:
        w, h, s = self.w, self.h, self.s
        rng = self.rng
        st = _stops(self.p["palette"])
        if sum(st[0]) > 60:
            st = [BLACK, scale(st[0], 0.5), *st]
        self.lut = [bytes(gradient(st, (i / 255) ** 1.15)) for i in range(256)]
        self.ember_c = gradient(st, 0.8)
        self.tex = _noise_tex(rng, 64, 4, 3)
        self.hf = 0.3 + 0.06 * self.p["height"]
        # Row terms: how much heat a row keeps (bottom hot, fading to the top).
        self.rowbase = [0.92 - ((h - 1 - y) / h) / self.hf for y in range(h)]
        self.rowamp = [1.2 + 1.0 * ((h - 1 - y) / h) for y in range(h)]
        self.sx = 1.6 / max(0.5, s)
        self.sy = 1.0 / max(0.5, s)
        self.embers = [
            (rng.uniform(0.1, 0.9) * w, rng.choice((1, 1, 2)), rng.random(), rng.random() * TAU, rng.uniform(0.6, 1.0))
            for _ in range(max(2, int(5 * w / 32)))
        ]

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        w, h = self.w, self.h
        n1 = _sample(self.tex, 64, w, h, 0.0, ph * 64 * 2, self.sx, self.sy)
        n2 = _sample(self.tex, 64, w, h, 23.0, 31 + ph * 64 * 3, self.sx * 2.1, self.sy * 1.7)
        lut, rb, ra = self.lut, self.rowbase, self.rowamp
        out = []
        ap = out.append
        i = 0
        for y in range(h):
            b, a = rb[y], ra[y]
            for _x in range(w):
                v = b + (n1[i] * 0.62 + n2[i] * 0.38 - 0.5) * a
                i += 1
                ap(lut[int(v * 255) if 0 < v < 1 else (255 if v >= 1 else 0)])
        cv = Canvas.from_bytes(w, h, b"".join(out))
        if self.p["embers"]:
            s = self.s
            for x0, k, off, p, br in self.embers:
                u = (ph * k + off) % 1.0
                y = h * (1 - self.hf * 0.7) - u * h * 0.75
                x = x0 + math.sin(u * 9 + p) * 2.0 * s
                cv.plot_aa(x, y, self.ember_c, br * (1 - u) ** 0.7)
        return cv


@register
class Ocean(_Loop):
    id = "ocean"
    name = "Ocean"
    category = "nature"
    icon = "mdi:waves"
    description = "Rolling waves under a sunset, a blue sky or the moon."
    params = [Param("scene", "Scene", "choice", "sunset", options=["sunset", "day", "night"]), _speed()]
    fps = 10.0
    base_loop = 8.0
    SCENES = {
        "sunset": {
            "sky": [(0, (20, 0, 50)), (0.55, (150, 20, 90)), (1, (255, 100, 40))],
            "sun": (255, 220, 110), "sun_pos": (0.66, 1.0), "sun_r": 4.0,
            "deep": [(40, 8, 60), (34, 12, 76), (28, 16, 92), (22, 20, 106)],
            "crest": [(255, 120, 80), (230, 90, 110), (190, 80, 140), (150, 70, 170)],
            "foam": (255, 220, 190), "glint": (255, 190, 80),
        },
        "day": {
            "sky": [(0, (0, 60, 220)), (1, (100, 195, 255))],
            "sun": (255, 250, 210), "sun_pos": (0.25, 0.35), "sun_r": 2.6,
            "deep": [(0, 50, 130), (0, 58, 140), (0, 66, 150), (0, 74, 160)],
            "crest": [(90, 200, 255), (70, 185, 250), (50, 170, 245), (40, 160, 240)],
            "foam": (235, 250, 255), "glint": (255, 255, 230),
        },
        "night": {
            "sky": [(0, (0, 0, 6)), (1, (8, 18, 52))],
            "sun": (230, 235, 255), "sun_pos": (0.7, 0.3), "sun_r": 2.4,
            "deep": [(2, 6, 26), (3, 8, 32), (4, 10, 38), (5, 12, 46)],
            "crest": [(50, 70, 130), (60, 80, 145), (70, 90, 160), (80, 100, 175)],
            "foam": (170, 190, 240), "glint": (220, 230, 255),
        },
    }

    def init(self) -> None:
        sc = self.SCENES[self.p["scene"]]
        self.sc = sc
        w, h, s = self.w, self.h, self.s
        self.hz = max(2, int(h * 0.42))
        self.sky = _vgrad(self.hz, sc["sky"])
        rng = self.rng
        self.stars = [(rng.randrange(w), rng.randrange(max(1, self.hz - 2)), rng.random()) for _ in range(int(w * self.hz * 0.035))]
        span = h - self.hz
        self.band = span * 0.27
        self.layers = []
        for i in range(4):
            base = self.hz + span * (0.06 + 0.25 * i)
            amp = (0.5 + 0.45 * i) * s
            kx = TAU * (3, 2, 2, 1)[i] / w * max(1, round(w / (32 * s)))
            self.layers.append((base, amp, kx, (2, 1, 2, 1)[i] * (1 if i % 2 else -1), rng.random() * TAU, i))
        self.sx = w * sc["sun_pos"][0]
        self.sy = self.hz * sc["sun_pos"][1] - 0.5

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h, s = self.w, self.h, self.s
        sc = self.sc
        far = lerp(sc["crest"][0], sc["deep"][0], 0.35)
        L = _Light(w, h, _rows_bg(w, self.sky + [far] * (h - self.hz)))
        hz = self.hz
        if self.p["scene"] == "night":
            for x, y, o in self.stars:
                L.add(x, y, (200, 210, 255), 0.3 + 0.5 * (0.5 + 0.5 * math.sin(TAU * (ph * 2 + o))))
        sun, r = sc["sun"], sc["sun_r"] * s
        L.glow(self.sx, self.sy, r * 2.6, sun, 0.3)
        L.disc(self.sx, self.sy, r, sun)
        for x in range(w):
            for y in range(hz, h):
                L.put(x, y, far)
        sin = math.sin
        glint, foam = sc["glint"], sc["foam"]
        band = self.band
        for base, amp, kx, kt, p, i in self.layers:
            lt, dk = sc["crest"][i], sc["deep"][i]
            for x in range(w):
                v = (0.5 + 0.5 * sin(kx * x + kt * A + p)) ** 1.6 * 2 - 1
                v = v * 0.8 + 0.2 * sin(2 * kx * x - 2 * kt * A + p * 1.7)
                crest = base - amp * v
                top = int(crest)
                fr = 1 - (crest - top)
                for y in range(max(hz, top + 1), h):
                    L.put(x, y, lerp(lt, dk, ((y - crest) / band) ** 0.5))
                fc = lerp(lt, foam, _clamp01((v - 0.45) / 0.55)) if v > 0.45 else lt
                if top >= hz - 1:
                    L.put(x, top, fc, fr)
                dxs = abs(x - self.sx)
                reach = (2.0 + i * 1.5) * s
                if dxs < reach:
                    g = sin(x * 1.7 + i * 2.1 + A * (3 + i))
                    if g > 0.75:
                        L.add(x, top + 1, glint, (g - 0.75) * 4 * (1 - dxs / reach))
        return L.canvas()


@register
class Aurora(_Loop):
    id = "aurora"
    name = "Aurora"
    category = "nature"
    icon = "mdi:aurora"
    description = "Northern lights rippling over a snowy forest."
    params = [Param("palette", "Colours", "palette", "aurora"), _speed()]
    fps = 10.0
    base_loop = 16.0

    def init(self) -> None:
        w, h, s = self.w, self.h, self.s
        rng = self.rng
        st = _stops(self.p["palette"])
        self.col = [gradient(st, 0.24 + 0.72 * i / 63) for i in range(64)]
        self.sky = _rows_bg(w, _vgrad(h, [(0, (0, 0, 4)), (0.7, (0, 6, 20)), (1, (4, 16, 30))]))
        self.stars = [(rng.randrange(w), rng.randrange(max(1, int(h * 0.7))), rng.random(), rng.uniform(0.25, 0.7)) for _ in range(int(w * h * 0.03))]
        gnd = [h - max(2, int(3 * s)) for _ in range(w)]
        self.ground = gnd
        tree = [-1] * w
        x = rng.randrange(3)
        while x < w:
            th = rng.uniform(4, 9) * s * (h / max(h, 32 * s))
            for dx in range(-int(th / 3.4) - 1, int(th / 3.4) + 2):
                xx = x + dx
                if 0 <= xx < w:
                    top = gnd[xx] - th + abs(dx) * 3.4
                    if tree[xx] < 0 or top < tree[xx]:
                        tree[xx] = top
            x += rng.randint(2, 5) + int(2 * s)
        self.tree = tree
        self.kx = TAU / (32 * self.sa)

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h = self.w, self.h
        L = _Light(w, h, self.sky)
        for x, y, o, b in self.stars:
            L.add(x, y, (210, 220, 255), b * (0.6 + 0.4 * math.sin(TAU * (3 * ph + o))))
        sin = math.sin
        kx = self.kx
        col = self.col
        R, G, B = L.r, L.g, L.b
        for c in (1, 0):
            amp = 1.0 if c == 0 else 0.55
            for x in range(w):
                yb = h * (0.66 - 0.16 * c) + h * 0.11 * sin(x * kx * 1.3 + A + c * 2.0) + h * 0.05 * sin(x * kx * 3.1 - 2 * A + c)
                ray = (0.5 + 0.5 * sin(x * kx * 4.3 + 3 * A + c * 4)) * (0.5 + 0.5 * sin(x * kx * 2.2 - 2 * A + 1 + c))
                ray = (0.25 + 0.75 * ray) * amp
                Hh = h * (0.34 + 0.12 * ray)
                y0 = max(0, int(yb - Hh))
                y1 = min(h - 1, int(yb + 1.5))
                for y in range(y0, y1 + 1):
                    d = (yb - y) / Hh
                    if d < 0:
                        b = ray * _clamp01(1 + d * Hh / 1.2)
                        d = 0.0
                    else:
                        b = ray * math.exp(-d * 1.7) * max(0.0, 1 - d) ** 0.7
                    if b <= 0.01:
                        continue
                    cc = col[min(63, int(d * 63))]
                    i = y * w + x
                    b *= 1.6
                    R[i] += cc[0] * b
                    G[i] += cc[1] * b
                    B[i] += cc[2] * b
        snow = (34, 44, 66)
        for x in range(w):
            for y in range(self.ground[x], h):
                L.put(x, y, lerp(snow, (14, 20, 34), (y - self.ground[x]) / max(1, h - self.ground[x])))
            tt = self.tree[x]
            if tt >= 0:
                top = int(tt)
                for y in range(max(0, top + 1), self.ground[x] + 1):
                    L.put(x, y, (0, 3, 4))
                if 0 <= top < h:
                    L.put(x, top, (0, 3, 4), 1 - (tt - top))
        return L.canvas()


@register
class RainOnGlass(_Base):
    id = "rain_glass"
    name = "Rain on glass"
    category = "nature"
    icon = "mdi:weather-pouring"
    description = "Raindrops running down a window in front of blurry city lights."
    params = [Param("density", "Rain", "int", 5, 1, 10)]
    fps = 10.0

    LIGHTS = [(255, 140, 30), (255, 40, 30), (255, 210, 120), (30, 170, 255), (255, 50, 160), (90, 255, 110), (255, 100, 10), (170, 90, 255)]

    def init(self) -> None:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        nb = max(5, int(10 * w * h / 1024))
        self.bokeh = []
        for i in range(nb):
            self.bokeh.append(
                (
                    rng.uniform(0, w), rng.uniform(h * 0.1, h * 0.95), rng.uniform(2.2, 4.8) * s,
                    self.LIGHTS[i % len(self.LIGHTS)], rng.uniform(0.3, 0.55), rng.random() * TAU, rng.uniform(0.1, 0.3),
                )
            )
        self.trail = [0.0] * (w * h)
        self.static: set[tuple[int, int]] = set()
        for _ in range(self._static_max()):
            self.static.add((rng.randrange(w), rng.randrange(h)))
        self.runners: list[list[float]] = []
        self.clock = _Clock()
        for _ in range(60):
            self._update(0.1)

    def _static_max(self) -> int:
        return int(self.w * self.h * 0.018 * (0.5 + self.p["density"] / 5))

    def _update(self, dt: float) -> None:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        dens = self.p["density"]
        T = self.trail
        decay = math.exp(-dt * 0.3)
        for i in range(w * h):
            if T[i]:
                T[i] = T[i] * decay if T[i] > 0.03 else 0.0
        if len(self.static) < self._static_max() and rng.random() < dt * (2 + dens):
            self.static.add((rng.randrange(w), rng.randrange(h)))
        if rng.random() < dt * (0.3 + dens * 0.12) * w / 32:
            self.runners.append([rng.uniform(0, w - 1), rng.uniform(-1, h * 0.5), rng.uniform(3, 7) * s])
        keep = []
        for r in self.runners:
            if rng.random() < dt * 0.6:
                r[2] = rng.uniform(1, 4) * s if r[2] > 8 * s else rng.uniform(8, 20) * s
            y0 = r[1]
            r[1] += r[2] * dt
            r[0] += math.sin(r[1] * 0.7) * 0.25 * dt * r[2] / max(1.0, s)
            xi = int(round(r[0]))
            for yy in range(max(0, int(y0)), min(h, int(r[1]) + 1)):
                if 0 <= xi < w:
                    T[yy * w + xi] = 1.0
                if (xi, yy) in self.static:
                    self.static.discard((xi, yy))
                    r[2] += 4 * s
            if r[1] < h + 2:
                keep.append(r)
        self.runners = keep

    def render(self, t: float) -> Canvas:
        self._update(self.clock.step(t))
        w, h, s = self.w, self.h, self.s
        L = _Light(w, h)
        hyp = math.hypot
        for x0, cy, r, c, a, p, f in self.bokeh:
            cx = x0 + math.sin(t * f + p) * 1.5 * s
            a *= 0.85 + 0.15 * math.sin(t * 0.7 + p * 3)
            for y in range(max(0, int(cy - r - 1)), min(h, int(cy + r + 2))):
                for x in range(max(0, int(cx - r - 1)), min(w, int(cx + r + 2))):
                    d = hyp(x - cx, y - cy)
                    cov = _clamp01(r + 0.5 - d)
                    if cov > 0:
                        L.add(x, y, c, a * cov * (1 + 0.5 * _clamp01(1 - abs(d - r + 0.7))))
        # Wet trails: clearer glass, the lights behind look sharper and brighter.
        R, G, B, T = L.r, L.g, L.b, self.trail
        for i in range(w * h):
            tv = T[i]
            if tv:
                k = 1 + tv * 1.2
                R[i] = R[i] * k + 26 * tv
                G[i] = G[i] * k + 36 * tv
                B[i] = B[i] * k + 52 * tv
        for x, y in self.static:
            i = y * w + x
            R[i] = R[i] * 1.8 + 70
            G[i] = G[i] * 1.8 + 85
            B[i] = B[i] * 1.8 + 105
        for r in self.runners:
            L.plot(r[0], r[1], (235, 245, 255), 1.2)
            L.plot(r[0], r[1] - 1.0, (170, 200, 240), 0.5)
        return L.canvas()


@register
class Snowfall(_Base):
    id = "snowfall"
    name = "Snowfall"
    category = "nature"
    icon = "mdi:weather-snowy-heavy"
    description = "Snowflakes drifting down at night and piling up on the ground."
    params = [Param("density", "Snow", "int", 5, 1, 10), Param("wind", "Wind", "int", 0, -5, 5), _speed()]
    fps = 12.0

    def init(self) -> None:
        w, h = self.w, self.h
        self.sky = _rows_bg(w, _vgrad(h, [(0, (0, 0, 10)), (1, (8, 18, 52))]))
        self.flakes = [self._flake(True) for _ in range(int(w * h * (0.012 + 0.0065 * self.p["density"])))]
        self.ground = [0.0] * w
        self.melting = False
        self.clock = _Clock()

    def _flake(self, anywhere: bool) -> list[float]:
        rng = self.rng
        z = rng.random() ** 0.7
        return [rng.uniform(-2, self.w + 2), rng.uniform(-1, self.h) if anywhere else rng.uniform(-3, -0.5), z, rng.random() * TAU, rng.uniform(0.6, 1.4)]

    def render(self, t: float) -> Canvas:
        dt = self.clock.step(t)
        w, h, s = self.w, self.h, self.s
        sp = self.p["speed"] / 5
        wind = self.p["wind"] * 1.2 * s
        L = _Light(w, h, self.sky)
        g = self.ground
        for f in self.flakes:
            x, y, z, p, fr = f
            vy = (3 + 9 * z) * s * sp
            f[1] = y + vy * dt
            f[0] = x + (wind * (0.4 + 0.6 * z) + math.cos(t * fr + p) * 2.2 * s * z) * dt
            if f[0] < -2:
                f[0] += w + 4
            elif f[0] > w + 2:
                f[0] -= w + 4
            xi = int(round(f[0]))
            gy = h - 1 - (g[xi] if 0 <= xi < w else 0)
            if f[1] >= gy:
                if z > 0.45 and 0 <= xi < w and not self.melting:
                    g[xi] += 0.35 * z
                f[:] = self._flake(False)
                continue
            b = 0.4 + 0.6 * z
            c = (235, 240, 255)
            yi = int(f[1] + 0.5)
            L.put(xi, yi, lerp((90, 110, 170), c, z), b)
            if z > 0.85:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    L.add(xi + dx, yi + dy, c, 0.22)
        # Settle: snow slides off steep steps.
        for x in range(w - 1):
            d = g[x] - g[x + 1]
            if abs(d) > 1.2:
                m = d * 0.25
                g[x] -= m
                g[x + 1] += m
        top = max(g)
        if top > h * 0.28:
            self.melting = True
        if self.melting:
            for x in range(w):
                g[x] = max(0.0, g[x] - dt * 0.35 * s)
            if max(g) < 0.3:
                self.melting = False
        for x in range(w):
            depth = g[x]
            if depth <= 0.05:
                continue
            ytop = h - depth
            yi = int(ytop)
            for y in range(max(0, yi + 1), h):
                L.put(x, y, lerp((200, 215, 245), (120, 140, 190), (y - ytop) / max(1.0, depth + 1)))
            if 0 <= yi < h:
                L.put(x, yi, (235, 242, 255), 1 - (ytop - yi))
        return L.canvas()


@register
class Thunderstorm(_Base):
    id = "thunderstorm"
    name = "Thunderstorm"
    category = "nature"
    icon = "mdi:weather-lightning-rainy"
    description = "Rain over a dark city, lightning bolts and flashes."
    params = [Param("intensity", "Intensity", "int", 5, 1, 10)]
    fps = 12.0

    def init(self) -> None:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        self.tex = _noise_tex(rng, 64, 4, 3)
        self.cloud_h = max(3, int(h * 0.42))
        self.sky = _vgrad(h, [(0, (3, 4, 9)), (1, (8, 9, 18))])
        # Skyline.
        self.bld = [h] * w
        x = 0
        while x < w:
            bw = rng.randint(3, 6) * max(1, round(s))
            bh = int(rng.uniform(0.15, 0.38) * h)
            for xx in range(x, min(w, x + bw)):
                self.bld[xx] = h - bh
            x += bw + rng.randint(0, 1)
        self.windows = []
        for x in range(w):
            for y in range(self.bld[x] + 1, h - 1, 2):
                if x % 2 == 1 and rng.random() < 0.3:
                    self.windows.append((x, y, rng.uniform(0.35, 0.8)))
        n = int((6 + 4 * self.p["intensity"]) * w * h / 1024)
        self.drops = [[rng.uniform(0, w), rng.uniform(0, h), rng.uniform(28, 40) * s] for _ in range(n)]
        self.events: list[tuple[float, list[tuple[float, float]], list[list[tuple[float, float]]]]] = []
        self.next = None
        self.clock = _Clock()

    def _bolt(self) -> tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        x = rng.uniform(w * 0.15, w * 0.85)
        y = self.cloud_h * 0.6
        pts = [(x, y)]
        branches = []
        end = h * rng.uniform(0.7, 0.95)
        while y < end:
            y += rng.uniform(1.5, 3.0) * s
            x += rng.uniform(-2.0, 2.0) * s
            pts.append((x, y))
            if rng.random() < 0.18 and len(branches) < 2:
                bx, by = x, y
                br = [(bx, by)]
                d = rng.choice((-1, 1))
                for _ in range(rng.randint(2, 4)):
                    bx += d * rng.uniform(1, 2.5) * s
                    by += rng.uniform(1, 2.5) * s
                    br.append((bx, by))
                branches.append(br)
        return pts, branches

    def _flash(self, age: float) -> float:
        for t0, v0, t1, v1 in ((0, 0, 0.04, 1), (0.04, 1, 0.1, 0.15), (0.1, 0.15, 0.16, 0.85), (0.16, 0.85, 0.55, 0)):
            if t0 <= age < t1:
                return v0 + (v1 - v0) * (age - t0) / (t1 - t0)
        return 0.0

    def render(self, t: float) -> Canvas:
        dt = self.clock.step(t)
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        inten = self.p["intensity"]
        if self.next is None or t < self.next - 30:
            self.next = t + rng.uniform(0.5, 2.0)
        if t >= self.next:
            pts, br = self._bolt()
            self.events.append((t, pts, br))
            gap = (9 - inten * 0.6) * rng.uniform(0.4, 1.3)
            self.next = t + max(1.0, gap)
        self.events = [e for e in self.events if t - e[0] < 0.6]
        flash = 0.0
        for e in self.events:
            flash = max(flash, self._flash(t - e[0]))
        ch = self.cloud_h
        cl = _sample(self.tex, 64, w, ch, t * 1.2, 7.0, 1.1 / max(0.5, self.sa))
        L = _Light(w, h, _rows_bg(w, self.sky))
        R, G, B = L.r, L.g, L.b
        lit = lerp((8, 9, 18), (150, 140, 200), flash)
        for y in range(h):
            for x in range(w):
                i = y * w + x
                if y < ch:
                    n = cl[i] * (1.15 - 0.5 * y / ch)
                    c = _smooth(0.3, 0.8, n)
                    base = lerp((5, 6, 12), (78, 82, 108), c)
                    base = lerp(base, (190, 180, 240), flash * (0.35 + 0.65 * c))
                    R[i], G[i], B[i] = float(base[0]), float(base[1]), float(base[2])
                elif flash > 0:
                    R[i] += lit[0] * 0.35
                    G[i] += lit[1] * 0.35
                    B[i] += lit[2] * 0.35
        for e in self.events:
            age = t - e[0]
            f = self._flash(age)
            if f > 0.2:
                pts, br = e[1], e[2]
                for a, b in zip(pts, pts[1:]):
                    L.line(a[0], a[1], b[0], b[1], (230, 220, 255), 1.6 * f)
                for line in br:
                    for a, b in zip(line, line[1:]):
                        L.line(a[0], a[1], b[0], b[1], (170, 150, 255), 0.9 * f)
        rc = (70, 100, 160)
        for d in self.drops:
            d[1] += d[2] * dt
            d[0] -= d[2] * 0.25 * dt
            if d[1] > h:
                d[1] -= h + rng.uniform(0, 4)
                d[0] = rng.uniform(0, w + h * 0.25)
            if d[0] < 0:
                d[0] += w
            L.line(d[0], d[1], d[0] + 0.6 * s, d[1] - 2.4 * s, rc, 1.1 + flash, 0.25)
        for x in range(w):
            for y in range(self.bld[x], h):
                L.put(x, y, lerp((3, 4, 8), (60, 55, 90), flash * 0.25))
        for x, y, b in self.windows:
            L.put(x, y, (255, 180, 70), b * 0.75)
        return L.canvas()


@register
class Fireflies(_Loop):
    id = "fireflies"
    name = "Fireflies"
    category = "nature"
    icon = "mdi:firefly"
    description = "Fireflies blinking softly above the grass on a summer night."
    params = [Param("color", "Colour", "color", "lime"), _speed(), Param("count", "Fireflies", "int", 10, 2, 20)]
    fps = 12.0
    base_loop = 12.0

    def init(self) -> None:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        self.sky = _rows_bg(w, _vgrad(h, [(0, (0, 0, 6)), (0.75, (0, 6, 18)), (1, (0, 10, 16))]))
        n = max(1, int(self.p["count"] * w * h / 1024))
        self.flies = []
        for _ in range(n):
            self.flies.append(
                (
                    rng.uniform(0.15, 0.85) * w, rng.uniform(0.2, 0.75) * h,
                    rng.uniform(0.1, 0.25) * w, rng.uniform(0.06, 0.15) * h,
                    rng.choice((1, 2)), rng.choice((1, 2, 3)), rng.random() * TAU, rng.random() * TAU,
                    rng.choice((2, 3, 4)), rng.random(),
                )
            )
        self.blades = []
        for x in range(w):
            for _ in range(2):
                self.blades.append((x + rng.uniform(-0.4, 0.4), rng.uniform(2.5, 7.5) * s, rng.random() * TAU, rng.uniform(0.35, 1.0)))
        self.col = solid(self.p["color"], (150, 255, 0))

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h, s = self.w, self.h, self.s
        L = _Light(w, h, self.sky)
        for x0, y0, ax, ay, kx, ky, px, py, kb, ob in self.flies:
            x = x0 + ax * math.sin(kx * A + px) + ax * 0.4 * math.sin(3 * A + py)
            y = y0 + ay * math.sin(ky * A + py)
            b = math.sin(TAU * (kb * ph + ob))
            if b <= 0:
                continue
            b = b**3
            L.glow(x, y, 3.2 * s + 0.6, self.col, 0.55 * b)
            L.plot(x, y, lerp(self.col, WHITE, 0.55), b)
        for bx, bh, p, shade in self.blades:
            sway = math.sin(A * 2 + p + bx * 0.3) * 0.6 * s
            c = (0, int(40 * shade + 12), int(10 * shade + 4))
            n = max(2, int(bh * 1.5))
            for k in range(n + 1):
                f = k / n
                L.put(int(round(bx + sway * f * f)), int(h - 1 - bh * f), c)
        return L.canvas()


@register
class Candles(_Loop):
    id = "candles"
    name = "Candlelight"
    category = "nature"
    icon = "mdi:candle"
    description = "A few candles with softly flickering flames."
    params = [Param("count", "Candles", "int", 3, 1, 5), _speed()]
    fps = 12.0
    base_loop = 12.0
    FLICK = (3, 7, 11, 17, 23, 31)

    def init(self) -> None:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        n = self.p["count"]
        self.candles = []
        cw = max(2, round(3.2 * s))
        for i in range(n):
            x = (i + 0.5) / n * w + rng.uniform(-0.6, 0.6) * s
            top = h - rng.uniform(0.25, 0.5) * h if n > 1 else h * 0.55
            ph = [rng.random() * TAU for _ in self.FLICK]
            self.candles.append((x, top, cw, ph))
        self.fire = [gradient([(0, 0, 0), (160, 20, 0), (255, 90, 0), (255, 170, 30), (255, 235, 150), (255, 255, 230)], i / 63) for i in range(64)]

    def _flick(self, A: float, ph: list[float]) -> float:
        v = 0.0
        for k, p in zip(self.FLICK, ph):
            v += math.sin(k * A + p) / (k**0.45)
        return v / 3.0

    def render(self, t: float) -> Canvas:
        A = TAU * self.phase(t)
        w, h, s = self.w, self.h, self.s
        L = _Light(w, h)
        flames = []
        for x, top, cw, ph in self.candles:
            f = self._flick(A, ph)
            sway = self._flick(A * 1.0 + 1.3, ph[::-1]) * 0.9 * s
            fh = (6.4 + 1.4 * f) * s
            fx = x - 0.5
            L.glow(fx, top - fh * 0.4, 14 * s, (255, 110, 25), 0.2 + 0.05 * f)
            flames.append((fx, top, fh, sway, f))
        for x, top, cw, _ph in self.candles:
            x0 = int(round(x - cw / 2))
            for yy in range(int(top), h):
                depth = max(0.0, (yy - top) / max(1.0, h - top))
                for k in range(cw):
                    side = 1 - abs((k + 0.5) / cw - 0.45) * 1.2
                    lum = (0.95 - 0.75 * depth**0.7) * (0.55 + 0.45 * side)
                    L.put(x0 + k, yy, (int(255 * lum), int(200 * lum), int(140 * lum)))
            L.put(int(round(x - 0.5)), int(top) - 1, (40, 25, 15))
        fire = self.fire
        for fx, top, fh, sway, f in flames:
            wd = 1.7 * s + 0.4
            base = top - 0.8
            for yy in range(max(0, int(base - fh - 1)), int(base) + 1):
                u = (base - yy) / fh
                if u < 0 or u > 1:
                    continue
                prof = wd * (math.sin(math.pi * min(1.0, u * 1.25 + 0.08)) ** 0.8) * (1 - u * 0.55)
                cx = fx + sway * u * u
                for xx in range(int(cx - wd - 1), int(cx + wd + 2)):
                    d = abs(xx - cx) / max(0.3, prof)
                    if d >= 1.2:
                        continue
                    heat = (1 - d / 1.2) * (1.05 - u * 0.75)
                    L.put(xx, yy, fire[max(0, min(63, int(heat * 63)))], _clamp01((1.2 - d) * 1.5))
        return L.canvas()


@register
class Underwater(_Loop):
    id = "underwater"
    name = "Underwater"
    category = "nature"
    icon = "mdi:fishbowl-outline"
    description = "Sunbeams through deep blue water, rising bubbles and swaying weed."
    params = [_speed(), Param("density", "Bubbles", "int", 5, 1, 10)]
    fps = 12.0
    base_loop = 10.0

    def init(self) -> None:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        self.bg = _rows_bg(w, _vgrad(h, [(0, (0, 70, 140)), (0.45, (0, 32, 90)), (1, (0, 8, 34))]))
        self.rays = [(rng.uniform(-0.1, 1.1) * w, rng.uniform(1.5, 3.0) * s, rng.random() * TAU, rng.choice((1, 2))) for _ in range(4)]
        n = max(3, int((4 + self.p["density"] * 1.6) * w / 32))
        srcs = [rng.uniform(0.1, 0.9) * w for _ in range(3)]
        self.bub = [(rng.choice(srcs) + rng.uniform(-1, 1) * s, rng.choice((1, 2, 2, 3)), rng.random(), rng.random() * TAU, rng.uniform(0.5, 1.3) * s) for _ in range(n)]
        self.weed = [(rng.uniform(0.05, 0.95) * w, rng.uniform(0.3, 0.55) * h, rng.random() * TAU, rng.choice(((20, 150, 60), (40, 170, 40), (10, 120, 90)))) for _ in range(max(2, int(4 * w / 32)))]
        self.slope = 0.35

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h, s = self.w, self.h, self.s
        L = _Light(w, h, self.bg)
        R, G, B = L.r, L.g, L.b
        sin = math.sin
        rays = [(x0 + 2.5 * s * sin(k * A + p), wd, 0.55 + 0.45 * sin(k * A * 1 + p * 2)) for x0, wd, p, k in self.rays]
        for y in range(h):
            fy = (1 - y / h) ** 1.3
            row = y * w
            for xr, wd, a in rays:
                c = xr + y * self.slope
                for x in range(max(0, int(c - wd)), min(w, int(c + wd) + 1)):
                    q = 1 - abs(x - c) / wd
                    if q > 0:
                        v = q * q * a * fy * 0.7
                        i = row + x
                        R[i] += 90 * v
                        G[i] += 190 * v
                        B[i] += 220 * v
        for x in range(w):
            v = sin(x * 0.9 + 2 * A) * sin(x * 0.37 - 3 * A + 1)
            L.add(x, 0, (120, 230, 255), 0.35 + 0.35 * v)
            if v > 0.3:
                L.add(x, 1, (120, 230, 255), (v - 0.3) * 0.6)
        for x, y0, p, c in self.weed:
            n = int(y0)
            for k in range(n):
                f = k / max(1, n)
                xx = x + sin(A + p + f * 2.5) * 1.8 * s * f
                L.put(int(round(xx)), h - 1 - k, scale(c, 0.55 + 0.45 * f))
                if self.s >= 1:
                    L.put(int(round(xx)) + 1, h - 1 - k, scale(c, 0.35 + 0.3 * f))
        for x0, k, off, p, r in self.bub:
            u = (ph * k + off) % 1.0
            y = h + 2 - u * (h + 4)
            x = x0 + sin(u * 14 + p) * 1.2 * s
            rr = r * (0.6 + 0.6 * u)
            if rr < 1.1:
                L.plot(x, y, (190, 240, 255), 0.85)
            else:
                for a in range(12):
                    an = a / 12 * TAU
                    L.plot(x + math.cos(an) * rr, y + sin(an) * rr, (170, 230, 255), 0.4)
                L.plot(x - rr * 0.35, y - rr * 0.35, WHITE, 0.6)
        for x in range(w):
            L.put(x, h - 1, (70, 60, 40), 0.7)
        return L.canvas()


# ===================================================================== SPACE
@register
class Starfield(_Loop):
    id = "starfield"
    name = "Warp speed"
    category = "space"
    icon = "mdi:star-shooting-outline"
    description = "Flying through a field of stars at warp speed."
    params = [Param("palette", "Colours", "palette", "ice"), _speed(), Param("density", "Stars", "int", 5, 1, 10)]
    fps = 14.0
    base_loop = 4.0

    def init(self) -> None:
        rng = self.rng
        st = _stops(self.p["palette"])
        n = int((22 + 7 * self.p["density"]) * max(1.0, self.w * self.h / 1024) ** 0.6)
        self.stars = []
        for _ in range(n):
            a = rng.random() * TAU
            r = 0.03 + rng.random() ** 0.8 * 1.15
            self.stars.append((math.cos(a) * r, math.sin(a) * r, rng.random(), rng.choice((1, 1, 2)), lerp(gradient(st, rng.random(), wrap=True), WHITE, 0.45)))
        self.F = max(self.w, self.h) * 0.42

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        w, h = self.w, self.h
        L = _Light(w, h)
        cx, cy, F = self.cx, self.cy, self.F
        for sx, sy, off, k, c in self.stars:
            u = (ph * k + off) % 1.0
            z = 1.0 - u * 0.94
            zp = min(1.0, z + 0.09 * k)
            x, y = cx + sx / z * F, cy + sy / z * F
            if not (-4 < x < w + 4 and -4 < y < h + 4):
                continue
            b = _smooth(0.0, 0.55, u)
            xp, yp = cx + sx / zp * F, cy + sy / zp * F
            if u > 0.3:
                L.line(xp, yp, x, y, c, 0.25 * b, 1.2 * b)
            L.plot(x, y, c, b)
        return L.canvas()


@register
class Galaxy(_Loop):
    id = "galaxy"
    name = "Galaxy"
    category = "space"
    icon = "mdi:creation"
    description = "A spiral galaxy slowly turning, with a bright core."
    params = [Param("palette", "Colours", "palette", "cool"), _speed()]
    fps = 10.0
    base_loop = 20.0

    def init(self) -> None:
        rng = self.rng
        st = _stops(self.p["palette"])
        R = min(self.w, self.h) / 2.0 * 0.95
        self.R = R
        self.parts = []
        n = int(300 * max(1.0, (self.w * self.h / 1024)) ** 0.5)
        for i in range(n):
            arm = i % 2
            u = rng.random() ** 0.8
            r = 0.12 + u * 0.95
            th = arm * math.pi + u * 1.25 * TAU + rng.gauss(0, 0.22 + 0.1 * (1 - u))
            r += rng.gauss(0, 0.04)
            if rng.random() < 0.08:
                c = (255, 90, 170)
            else:
                c = lerp((255, 225, 170), gradient(st, rng.random() * 0.6, wrap=True), _clamp01(u * 1.8))
            self.parts.append((r * R, th, c, (0.3 + 0.7 * u) * (1 - u * 0.5) * rng.uniform(0.4, 0.85)))
        for _ in range(int(n * 0.1)):
            r = abs(rng.gauss(0, 0.12)) * R
            self.parts.append((r, rng.random() * TAU, (255, 210, 140), 0.3))
        self.bgstars = [(rng.randrange(self.w), rng.randrange(self.h), rng.uniform(0.2, 0.5)) for _ in range(int(self.w * self.h * 0.015))]
        self.tilt = 0.5
        self.rot = 0.45

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = -TAU * ph
        w, h = self.w, self.h
        L = _Light(w, h)
        for x, y, b in self.bgstars:
            L.add(x, y, (180, 190, 255), b)
        cx, cy = self.cx, self.cy
        cr, sr = math.cos(self.rot), math.sin(self.rot)
        ti = self.tilt
        L.glow(cx, cy, self.R * 0.45, (255, 190, 120), 0.3)
        for r, th, c, b in self.parts:
            a = th + A
            x, y = r * math.cos(a), r * math.sin(a) * ti
            L.plot(cx + x * cr - y * sr, cy + x * sr + y * cr, c, b)
        L.glow(cx, cy, 1.7 * self.s, (255, 230, 170), 0.55)
        return L.canvas()


@register
class Orbits(_Loop):
    id = "orbits"
    name = "Solar system"
    category = "space"
    icon = "mdi:orbit"
    description = "Planets circling a glowing sun, one with its own moon."
    params = [_speed()]
    fps = 12.0
    base_loop = 16.0
    PLANETS = [
        (0.3, 6, 0.9, (220, 170, 130)),
        (0.48, 4, 1.3, (60, 150, 255)),
        (0.7, 2, 1.8, (255, 150, 60)),
        (0.92, 1, 1.2, (120, 255, 210)),
    ]

    def init(self) -> None:
        w, h = self.w, self.h
        self.ax = w / 2 - 1.2
        self.ay = min(h / 2 - 1.2, self.ax * 0.5)
        self.offs = [self.rng.random() * TAU for _ in self.PLANETS]
        self.rings = []
        for f, *_ in self.PLANETS:
            pts = set()
            n = int(TAU * f * self.ax * 1.2)
            for k in range(n):
                a = k / n * TAU
                pts.add((int(round(self.cx + math.cos(a) * f * self.ax)), int(round(self.cy + math.sin(a) * f * self.ay))))
            self.rings.append(sorted(pts))
        self.bgstars = [(self.rng.randrange(w), self.rng.randrange(h), self.rng.uniform(0.2, 0.45)) for _ in range(int(w * h * 0.015))]

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h = self.w, self.h
        L = _Light(w, h)
        for x, y, b in self.bgstars:
            L.add(x, y, (180, 190, 255), b)
        for pts in self.rings:
            for x, y in pts:
                L.add(x, y, (30, 30, 60), 1.0)
        bodies = []
        for (f, k, size, c), o in zip(self.PLANETS, self.offs):
            a = k * A + o
            x = self.cx + math.cos(a) * f * self.ax
            y = self.cy + math.sin(a) * f * self.ay
            bodies.append((math.sin(a), x, y, size * 1.25 * max(0.7, self.s), c))
            if k == 4:
                ma = 12 * A
                bodies.append((math.sin(a) + 0.01 * math.sin(ma), x + math.cos(ma) * 2.8 * self.s, y + math.sin(ma) * 1.4 * self.s, 0.5 * self.s, (220, 220, 220)))
        bodies.sort(key=lambda b: b[0])
        sun_done = False
        for depth, x, y, size, c in bodies:
            if depth >= 0 and not sun_done:
                self._sun(L)
                sun_done = True
            light = 0.75 + 0.25 * depth
            L.glow(x, y, size + 1.6, c, 0.35 * light)
            L.disc(x, y, size * 0.75, scale(c, light))
            if c == (255, 150, 60):
                L.line(x - size * 1.9, y + 0.2, x + size * 1.9, y - 0.2, (255, 220, 160), 0.35)
        if not sun_done:
            self._sun(L)
        return L.canvas()

    def _sun(self, L: _Light) -> None:
        s = self.s
        L.glow(self.cx, self.cy, 4.8 * s, (255, 120, 20), 0.6)
        L.disc(self.cx, self.cy, 2.2 * s, (255, 235, 120))
        L.glow(self.cx, self.cy, 1.8 * s, (255, 255, 230), 0.6)


@register
class Nebula(_Loop):
    id = "nebula"
    name = "Nebula"
    category = "space"
    icon = "mdi:weather-night-partly-cloudy"
    description = "Glowing clouds of cosmic gas drifting among stars."
    params = [Param("palette", "Colours", "palette", "aurora"), _speed()]
    fps = 10.0
    base_loop = 16.0

    def init(self) -> None:
        rng = self.rng
        self.t1 = _noise_tex(rng, 64, 4, 3)
        self.t2 = _noise_tex(rng, 64, 4, 3)
        self.sh = _shades(_lut(_stops(self.p["palette"])), 24)
        self.sc = 1.1 / max(0.5, self.sa)
        self.stars = [(rng.randrange(self.w), rng.randrange(self.h), rng.uniform(0.4, 1.0), rng.random(), rng.random() < 0.12) for _ in range(int(self.w * self.h * 0.025))]
        self.R = 7.0

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h = self.w, self.h
        R = self.R
        n1 = _sample(self.t1, 64, w, h, 10 + R * math.cos(A), 20 + R * math.sin(A), self.sc)
        n2 = _sample(self.t2, 64, w, h, 30 - R * math.sin(A), 5 + R * math.cos(A), self.sc * 0.8)
        sh = self.sh
        out = []
        ap = out.append
        for a, b in zip(n1, n2):
            d = (b - 0.42) * 2.4
            if d <= 0:
                ap(_BLACK3)
                continue
            lvl = int((d if d < 1 else 1.0) ** 1.4 * 23)
            ap(sh[lvl][int(a * 200 + b * 60) & 255])
        cv = Canvas.from_bytes(w, h, b"".join(out))
        for x, y, b, o, big in self.stars:
            tw = b * (0.65 + 0.35 * math.sin(TAU * (2 * ph + o)))
            cv.add(x, y, (230, 235, 255), tw)
            if big:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cv.add(x + dx, y + dy, (200, 210, 255), tw * 0.3)
        return cv


@register
class Meteors(_Loop):
    id = "meteors"
    name = "Meteor shower"
    category = "space"
    icon = "mdi:meteor"
    description = "Shooting stars streaking across a starry sky."
    params = [Param("palette", "Colours", "palette", "cool"), _speed(), Param("density", "Meteors", "int", 5, 1, 10)]
    fps = 14.0
    base_loop = 6.0

    def init(self) -> None:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        st = _stops(self.p["palette"])
        n = 2 + self.p["density"]
        self.met = []
        ang = rng.uniform(0.45, 0.7)
        for i in range(n):
            a = ang + rng.uniform(-0.08, 0.08)
            self.met.append(
                (
                    (i + rng.uniform(0, 0.8)) / n,
                    rng.uniform(0.15, 0.24),
                    rng.uniform(0.2, 1.25) * w, rng.uniform(-0.15, 0.45) * h,
                    -math.cos(a), math.sin(a), rng.uniform(26, 38) * s,
                    gradient(st, rng.random(), wrap=True),
                )
            )
        self.stars = [(rng.randrange(w), rng.randrange(h), rng.uniform(0.2, 0.6), rng.random()) for _ in range(int(w * h * 0.03))]

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        L = _Light(self.w, self.h)
        s = self.s
        for x, y, b, o in self.stars:
            L.add(x, y, (200, 210, 255), b * (0.7 + 0.3 * math.sin(TAU * (3 * ph + o))))
        for t0, dur, x0, y0, dx, dy, v, c in self.met:
            age = (ph - t0) % 1.0
            if age >= dur:
                continue
            u = age / dur
            env = math.sin(math.pi * u) ** 0.6
            dist = age * self.base_loop * v
            hx, hy = x0 + dx * dist, y0 + dy * dist
            tl = min(dist, 16 * s)
            n = max(2, int(tl * 1.6))
            for k in range(n):
                f = k / n
                L.plot(hx - dx * tl * f, hy - dy * tl * f, lerp(WHITE, c, min(1.0, f * 2.5)), env * (1 - f) ** 1.2 * 1.1)
            L.glow(hx, hy, 1.8 * s, (255, 255, 255), env * 0.9)
        return L.canvas()


@register
class Radar(_Loop):
    id = "radar"
    name = "Radar"
    category = "space"
    icon = "mdi:radar"
    description = "A radar sweep that lights up passing contacts."
    params = [Param("color", "Colour", "color", "green"), _speed(), Param("contacts", "Contacts", "int", 5, 0, 12)]
    fps = 12.0
    base_loop = 4.0

    def init(self) -> None:
        rng = self.rng
        w, h = self.w, self.h
        self.col = solid(self.p["color"], (0, 220, 30))
        R = min(w, h) / 2.0 - 0.5
        self.Rr = R
        grid = []
        self.th = []
        self.inside = []
        dim = scale(self.col, 0.22)
        for y in range(h):
            for x in range(w):
                dx, dy = x - self.cx, y - self.cy
                r = math.hypot(dx, dy)
                self.th.append(math.atan2(dy, dx) % TAU)
                self.inside.append(r <= R + 0.3)
                g = 0.0
                for rr in (R / 3, 2 * R / 3, R):
                    g = max(g, 1 - abs(r - rr) * 1.4)
                if r <= R and (abs(dx) < 0.6 or abs(dy) < 0.6):
                    g = max(g, 0.7)
                grid.append(scale(dim, _clamp01(g)) if r <= R + 0.6 else BLACK)
        self.grid = grid
        self.blips = []
        for _ in range(self.p["contacts"]):
            r = rng.uniform(0.2, 0.92) * R
            a = rng.random() * TAU
            self.blips.append((r, a, rng.choice((-1, 1)) * rng.choice((0, 1)), rng.uniform(0.0, 0.25)))
        self.decay = [math.exp(-i / 64 * 3.2) for i in range(int(TAU * 64) + 2)]

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        sweeps = 1
        phi = (TAU * ph * sweeps) % TAU
        w, h = self.w, self.h
        col = self.col
        hi = lerp(col, WHITE, 0.5)
        dec = self.decay
        out = []
        ap = out.append
        for th, ins, g in zip(self.th, self.inside, self.grid):
            if not ins:
                ap(bytes(g))
                continue
            d = (phi - th) % TAU
            k = dec[int(d * 64)] * 0.75
            if d < 0.12:
                c = lerp(col, hi, 1 - d / 0.12)
                ap(bytes(c))
                continue
            ap(bytes((min(255, g[0] + int(col[0] * k)), min(255, g[1] + int(col[1] * k)), min(255, g[2] + int(col[2] * k)))))
        cv = Canvas.from_bytes(w, h, b"".join(out))
        for r, a, drift, rad in self.blips:
            a2 = a + drift * math.sin(TAU * ph) * rad
            x = self.cx + math.cos(a2) * r
            y = self.cy + math.sin(a2) * r
            d = (phi - (math.atan2(y - self.cy, x - self.cx) % TAU)) % TAU
            b = math.exp(-d * 0.45)
            if d < 0.15:
                b = 1.0
            cv.glow(x, y, 2.2 * self.s, col, b)
            cv.plot_aa(x, y, hi, b * 1.3)
        return cv


# ====================================================================== CALM
@register
class Clouds(_Loop):
    id = "clouds"
    name = "Drifting clouds"
    category = "calm"
    icon = "mdi:weather-partly-cloudy"
    description = "Soft clouds drifting across the sky by day, at dusk or at night."
    params = [
        Param("sky", "Sky", "choice", "day", options=["day", "sunset", "night"]),
        _speed(),
        Param("cover", "Clouds", "int", 5, 1, 10),
    ]
    fps = 10.0
    base_loop = 40.0
    SKIES = {
        "day": ([(0, (10, 70, 230)), (1, (100, 190, 255))], (255, 250, 220), (255, 255, 255), (150, 170, 200), (0.78, 0.25)),
        "sunset": ([(0, (40, 10, 100)), (0.6, (200, 50, 90)), (1, (255, 140, 40))], (255, 200, 80), (255, 190, 150), (110, 50, 100), (0.3, 0.82)),
        "night": ([(0, (0, 0, 8)), (1, (8, 18, 50))], (230, 235, 255), (90, 100, 130), (25, 30, 50), (0.75, 0.22)),
    }

    def init(self) -> None:
        rng = self.rng
        stops, self.sun, self.light, self.dark, sp = self.SKIES[self.p["sky"]]
        self.sky = _rows_bg(self.w, _vgrad(self.h, stops))
        self.tex = _noise_tex(rng, 64, 8, 3)
        self.sc = 0.75 / max(0.5, self.sa)
        self.sx, self.sy = self.w * sp[0], self.h * sp[1]
        self.th = 0.68 - 0.03 * self.p["cover"]
        self.stars = [(rng.randrange(self.w), rng.randrange(self.h), rng.uniform(0.3, 0.8), rng.random()) for _ in range(int(self.w * self.h * 0.03))] if self.p["sky"] == "night" else []

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        w, h, s = self.w, self.h, self.s
        L = _Light(w, h, self.sky)
        for x, y, b, o in self.stars:
            L.add(x, y, (220, 225, 255), b * (0.6 + 0.4 * math.sin(TAU * (4 * ph + o))))
        night = self.p["sky"] == "night"
        if self.p["sky"] == "sunset":
            L.glow(self.sx, self.sy, 9 * s, (255, 120, 40), 0.55)
            L.disc(self.sx, self.sy, 3.4 * s, self.sun)
        else:
            L.glow(self.sx, self.sy, 7 * s, self.sun, 0.3 if night else 0.45)
            L.disc(self.sx, self.sy, 2.3 * s, self.sun)
        n = _sample(self.tex, 64, w, h, -ph * 64, 9.0, self.sc)
        n2 = _sample(self.tex, 64, w, h, -ph * 64, 9.0 + 1.6 * self.sc, self.sc)
        th = self.th
        R, G, B = L.r, L.g, L.b
        lt, dk = self.light, self.dark
        for i in range(w * h):
            v = n[i]
            c = _smooth(th, th + 0.14, v)
            if c <= 0:
                continue
            shade = _clamp01(0.6 + (n2[i] - v) * 6.0)
            cc = lerp(dk, lt, shade)
            R[i] += (cc[0] - R[i]) * c
            G[i] += (cc[1] - G[i]) * c
            B[i] += (cc[2] - B[i]) * c
        return L.canvas()


@register
class StarryNight(_Loop):
    id = "starry_night"
    name = "Starry night"
    category = "calm"
    icon = "mdi:weather-night"
    description = "A crescent moon over quiet hills, twinkling stars and a shooting star."
    params = [_speed()]
    fps = 10.0
    base_loop = 12.0

    def init(self) -> None:
        rng = self.rng
        w, h, s = self.w, self.h, self.s
        self.sky = _rows_bg(w, _vgrad(h, [(0, (0, 0, 8)), (0.55, (4, 10, 42)), (0.85, (18, 34, 92)), (1, (18, 34, 92))]))
        self.far = [h * 0.72 + h * 0.06 * math.sin(x / w * TAU * 1.3 + 1) + h * 0.03 * math.sin(x / w * TAU * 3.1) for x in range(w)]
        self.near = [h * 0.83 + h * 0.07 * math.sin(x / w * TAU * 0.8 + 2.5) for x in range(w)]
        self.stars = []
        for _ in range(int(w * h * 0.045)):
            x, y = rng.randrange(w), rng.randrange(int(h * 0.75))
            self.stars.append((x, y, rng.uniform(0.25, 0.9), rng.choice((1, 2, 3)), rng.random(), rng.random() < 0.1, rng.choice(((255, 255, 255), (200, 220, 255), (255, 230, 190)))))
        self.mx, self.my, self.mr = w * 0.74, h * 0.24, 3.4 * s
        self.hx = int(w * 0.3)
        self.shoot = (rng.uniform(0.3, 0.7), rng.uniform(0.15, 0.6) * w, rng.uniform(0.05, 0.25) * h)

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        w, h, s = self.w, self.h, self.s
        L = _Light(w, h, self.sky)
        for x, y, b, k, o, big, c in self.stars:
            v = b * (0.55 + 0.45 * math.sin(TAU * (k * ph + o)))
            L.add(x, y, c, v)
            if big:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    L.add(x + dx, y + dy, c, v * 0.3)
        # Moon: a lit disc minus an offset dark disc.
        mx, my, mr = self.mx, self.my, self.mr
        L.glow(mx, my, mr * 2.4, (120, 130, 170), 0.22)
        for y in range(max(0, int(my - mr - 1)), min(h, int(my + mr + 2))):
            for x in range(max(0, int(mx - mr - 1)), min(w, int(mx + mr + 2))):
                d1 = math.hypot(x - mx, y - my)
                d2 = math.hypot(x - (mx + mr * 0.55), y - (my - mr * 0.3))
                cov = _clamp01(mr + 0.5 - d1) * _clamp01(d2 - mr * 0.95 + 0.5)
                if cov > 0:
                    L.put(x, y, (255, 240, 200), cov)
        # Shooting star.
        t0, sx, sy = self.shoot
        age = (ph - t0) % 1.0
        dur = 0.09
        if age < dur:
            u = age / dur
            hx, hy = sx + u * 14 * s, sy + u * 7 * s
            env = math.sin(math.pi * u)
            L.line(hx - 5 * s, hy - 2.5 * s, hx, hy, (200, 220, 255), 0.0, env)
            L.plot(hx, hy, WHITE, env)
        for x in range(w):
            for y in range(max(0, int(self.far[x])), h):
                L.put(x, y, (5, 11, 30), _clamp01(y + 1 - self.far[x]))
            for y in range(max(0, int(self.near[x])), h):
                L.put(x, y, (1, 4, 10), _clamp01(y + 1 - self.near[x]))
        # A small house with a warm window on the near hill.
        hx = self.hx
        base = int(self.near[hx]) + 1
        hw = max(3, round(5 * s))
        hh = max(2, round(3 * s))
        for y in range(base - hh, base + 1):
            for x in range(hx, hx + hw):
                L.put(x, y, (1, 3, 8))
        for k in range(hw // 2 + 2):
            for x in range(hx - 1 + k, hx + hw + 1 - k):
                L.put(x, base - hh - 1 - k, (1, 3, 8))
        wx = hx + hw // 2
        wy = base - hh // 2 - (0 if hh < 3 else 0)
        flick = 0.85 + 0.15 * math.sin(TAU * 5 * ph)
        L.put(wx, wy, (255, 190, 80), flick)
        if s >= 1.5:
            L.put(wx + 1, wy, (255, 190, 80), flick)
            L.put(wx, wy - 1, (255, 190, 80), flick)
            L.put(wx + 1, wy - 1, (255, 190, 80), flick)
        L.glow(wx, wy, 2.2 * s, (255, 150, 40), 0.15 * flick)
        return L.canvas()


@register
class Sunrise(_Loop):
    id = "sunrise"
    name = "Sunrise"
    category = "calm"
    icon = "mdi:weather-sunset-up"
    description = "The sky warming from night to day over the sea, or a full day cycle."
    params = [Param("mode", "Show", "choice", "sunrise", options=["sunrise", "sunset", "day_cycle"]), _speed()]
    fps = 8.0
    base_loop = 36.0
    KEYS = [
        (-1.0, (0, 0, 8), (2, 6, 28), (8, 16, 50)),
        (-0.4, (6, 6, 40), (50, 24, 100), (170, 60, 80)),
        (-0.08, (25, 30, 110), (170, 70, 120), (255, 120, 40)),
        (0.25, (20, 80, 210), (110, 150, 240), (255, 190, 110)),
        (1.0, (10, 80, 235), (60, 150, 255), (170, 220, 255)),
    ]

    def init(self) -> None:
        rng = self.rng
        self.hz = max(3, int(self.h * 0.68))
        self.stars = [(rng.randrange(self.w), rng.randrange(max(1, self.hz - 1)), rng.uniform(0.3, 0.8), rng.random()) for _ in range(int(self.w * self.hz * 0.04))]
        self.sx = self.w * 0.5

    def _elev(self, ph: float) -> tuple[float, float]:
        mode = self.p["mode"]
        if mode == "day_cycle":
            return -math.cos(TAU * ph), 1.0
        u = _smooth(0.1, 0.78, ph)
        e = -1.0 + 2.0 * u
        if mode == "sunset":
            e = -e
        dim = 1.0
        if ph > 0.9:
            dim = abs(math.cos((ph - 0.9) / 0.1 * math.pi))
            if ph > 0.95:
                e = -1.0 if mode == "sunrise" else 1.0
        return e, dim

    def _sky(self, e: float) -> tuple[RGB, RGB, RGB]:
        K = self.KEYS
        for k in range(len(K) - 1):
            if e <= K[k + 1][0] or k == len(K) - 2:
                f = _clamp01((e - K[k][0]) / (K[k + 1][0] - K[k][0]))
                return lerp(K[k][1], K[k + 1][1], f), lerp(K[k][2], K[k + 1][2], f), lerp(K[k][3], K[k + 1][3], f)
        return K[0][1], K[0][2], K[0][3]

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        e, dim = self._elev(ph)
        w, h, s, hz = self.w, self.h, self.s, self.hz
        top, mid, hor = self._sky(e)
        rows = _vgrad(hz, [(0, top), (0.55, mid), (1, hor)])
        L = _Light(w, h, _rows_bg(w, rows + [BLACK] * (h - hz)))
        star_a = _clamp01(-e * 1.6 - 0.15)
        if star_a > 0:
            for x, y, b, o in self.stars:
                L.add(x, y, (220, 225, 255), star_a * b * (0.7 + 0.3 * math.sin(TAU * (6 * ph + o))))
        sy = hz - 0.5 - e * (hz * 0.8)
        warm = _clamp01(1 - (e + 0.1) * 1.6)
        sun = lerp((255, 245, 200), (255, 110, 20), warm)
        r = (2.4 + 0.8 * warm) * s
        L.glow(self.sx, sy, r * 4.5, lerp((255, 220, 150), (255, 90, 30), warm), 0.35 + 0.25 * warm)
        L.disc(self.sx, sy, r, sun)
        day = _clamp01(e * 1.5)
        sea_top = lerp(scale(hor, 0.55), (20, 90, 170), day)
        sea_bot = lerp(scale(mid, 0.25), (0, 30, 90), day)
        R, G, B = L.r, L.g, L.b
        sun_vis = _clamp01((e + 0.25) * 3)
        for y in range(hz, h):
            f = (y - hz) / max(1, h - hz - 1)
            c = lerp(sea_top, sea_bot, f)
            for x in range(w):
                i = y * w + x
                R[i], G[i], B[i] = float(c[0]), float(c[1]), float(c[2])
                dx = abs(x - self.sx)
                spread = (1.5 + f * 4.5) * s
                if dx < spread and sun_vis > 0:
                    g = math.sin(x * 2.3 + y * 1.7 + TAU * ph * 18)
                    if g > 0.2:
                        a = (g - 0.2) * (1 - dx / spread) * sun_vis * 0.9
                        R[i] += sun[0] * a
                        G[i] += sun[1] * a
                        B[i] += sun[2] * a
        if dim < 1:
            for arr in (R, G, B):
                for i in range(w * h):
                    arr[i] *= dim
        return L.canvas()


@register
class ColorWash(_Loop):
    id = "color_wash"
    name = "Colour wash"
    category = "calm"
    icon = "mdi:gradient-horizontal"
    description = "Slow, soft gradients washing through the palette."
    params = [Param("palette", "Colours", "palette", "sunset"), _speed()]
    fps = 8.0
    base_loop = 30.0

    def init(self) -> None:
        self.lut = _blut(_lut(_stops(self.p["palette"])))
        D = 32 * self.sa
        self.kx = 70 / D
        self.ky = 45 / D

    def render(self, t: float) -> Canvas:
        ph = self.phase(t)
        A = TAU * ph
        w, h = self.w, self.h
        ca, sa = math.cos(A), math.sin(A)
        sh = ph * 256
        cols = [x * self.kx * ca for x in range(w)]
        out = []
        ap = out.append
        lut = self.lut
        for y in range(h):
            o = y * self.ky * sa + 18 * math.sin(y / h * 2.2 + 2 * A) + sh
            for c in cols:
                ap(lut[int(c + o) & 255])
        return Canvas.from_bytes(w, h, b"".join(out))


@register
class GlowOrbs(_Loop):
    id = "glow_orbs"
    name = "Glow orbs"
    category = "calm"
    icon = "mdi:circle-multiple-outline"
    description = "Soft orbs of light drifting and blending in the dark."
    params = [Param("palette", "Colours", "palette", "aurora"), _speed(), Param("count", "Orbs", "int", 6, 2, 10)]
    fps = 10.0
    base_loop = 20.0

    def init(self) -> None:
        rng = self.rng
        st = _stops(self.p["palette"])
        n = self.p["count"]
        self.orbs = []
        for i in range(n):
            c = gradient(st, (i + 0.5) / n, wrap=True)
            self.orbs.append((rng.choice((1, 2)), rng.choice((1, 2, 3)), rng.random() * TAU, rng.random() * TAU, rng.uniform(6.5, 10.5) * self.s, c, rng.choice((1, 2)), rng.random() * TAU))

    def render(self, t: float) -> Canvas:
        A = TAU * self.phase(t)
        w, h = self.w, self.h
        L = _Light(w, h)
        for kx, ky, px, py, r, c, kp, pp in self.orbs:
            x = self.cx + self.cx * 0.85 * math.sin(kx * A + px)
            y = self.cy + self.cy * 0.85 * math.sin(ky * A + py)
            a = 1.05 + 0.25 * math.sin(kp * A + pp)
            L.glow(x, y, r, c, a)
        # Soft tone curve: overlapping light brightens without hard clipping.
        for arr in (L.r, L.g, L.b):
            for i, v in enumerate(arr):
                if v > 190:
                    arr[i] = 190 + (v - 190) * 0.5
        return L.canvas()
