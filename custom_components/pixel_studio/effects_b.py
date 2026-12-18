"""Effects, part B: party, retro games, fun and seasonal.

Every effect draws from ``t`` (seconds since start). Pure functions of t that
repeat exactly declare ``loop_seconds`` so they can be baked into a GIF; their
random layout is chosen once in setup(), never in render(). Little games
(snake, pong, falling blocks...) keep a simulation that advances in fixed ticks,
so uneven frame steps never change their speed.

Everything scales with the panel: sizes come from self.w / self.h.
"""

from __future__ import annotations

import datetime as _dt
import math

from .canvas import WHITE, Canvas, lerp, palette, palette_color, scale, solid
from .effects import Effect, Param, register

TAU = math.tau

RED = (255, 0, 0)
ORANGE = (255, 100, 0)
GOLD = (255, 190, 20)
YELLOW = (255, 230, 0)
GREEN = (0, 220, 30)
CYAN = (0, 230, 255)
BLUE = (20, 40, 255)
PURPLE = (150, 20, 255)
PINK = (255, 70, 150)


# ------------------------------------------------------------------ helpers
def _h(*keys: int) -> float:
    """Deterministic hash of integers to 0..1 (stateless sparkle, stable layouts)."""
    x = 2166136261
    for k in keys:
        x = ((x ^ (k & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
        x ^= x >> 15
        x = (x * 2246822519) & 0xFFFFFFFF
        x ^= x >> 13
    return (x & 0xFFFFFF) / 16777216.0


def _tri(x: float) -> float:
    """Triangle wave 0..1..0 over one unit."""
    x %= 1.0
    return 2 * x if x < 0.5 else 2 - 2 * x


def _smooth(x: float) -> float:
    x = 0.0 if x <= 0 else 1.0 if x >= 1 else x
    return x * x * (3 - 2 * x)


def _unit(w: int, h: int) -> float:
    """Size unit: 1.0 on a 32 px short side."""
    return max(0.5, min(w, h) / 32.0)


def _soft(cv: Canvas, cx: float, cy: float, r: float, c: tuple, amount: float = 1.0) -> None:
    """Soft round light with a sub-pixel centre (adds light, no square roots)."""
    if r <= 0 or amount <= 0:
        return
    w, h, buf = cv.w, cv.h, cv.buf
    r2 = r * r
    x0, x1 = max(0, int(cx - r)), min(w - 1, int(cx + r) + 1)
    y0, y1 = max(0, int(cy - r)), min(h - 1, int(cy + r) + 1)
    cr, cg, cb = c
    for y in range(y0, y1 + 1):
        dy2 = (y - cy) * (y - cy)
        if dy2 >= r2:
            continue
        i = (y * w + x0) * 3
        for x in range(x0, x1 + 1):
            d2 = (x - cx) * (x - cx) + dy2
            if d2 < r2:
                f = 1.0 - d2 / r2
                f = f * f * amount
                buf[i] = min(255, buf[i] + int(cr * f))
                buf[i + 1] = min(255, buf[i + 1] + int(cg * f))
                buf[i + 2] = min(255, buf[i + 2] + int(cb * f))
            i += 3


def _flip(rows: list[str]) -> list[str]:
    return [r[::-1] for r in rows]


def _vgrad(w: int, h: int, top: tuple, bottom: tuple) -> bytearray:
    """A vertical gradient background as raw bytes."""
    buf = bytearray()
    for y in range(h):
        buf += bytes(lerp(top, bottom, y / max(1, h - 1))) * w
    return buf


# 5x7 digits for big numbers (countdown, year).
FONT57 = {
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": [".###.", "#...#", "....#", "..##.", "....#", "#...#", ".###."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": ["..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."],
}
# 3x5 digits for scores.
FONT35 = {
    "0": ["###", "#.#", "#.#", "#.#", "###"],
    "1": [".#.", "##.", ".#.", ".#.", "###"],
    "2": ["###", "..#", "###", "#..", "###"],
    "3": ["###", "..#", ".##", "..#", "###"],
    "4": ["#.#", "#.#", "###", "..#", "..#"],
    "5": ["###", "#..", "###", "..#", "###"],
    "6": ["###", "#..", "###", "#.#", "###"],
    "7": ["###", "..#", ".#.", ".#.", ".#."],
    "8": ["###", "#.#", "###", "#.#", "###"],
    "9": ["###", "#.#", "###", "..#", "###"],
}


def _digits(cv: Canvas, text: str, x: int, y: int, color: tuple, font: dict, sc: int = 1, gap: int = 1) -> None:
    for ch in text:
        rows = font.get(ch)
        if rows:
            cv.sprite(rows, {"#": color}, x, y, sc)
            x += (len(rows[0]) + gap) * sc


def _digits_width(text: str, font: dict, sc: int = 1, gap: int = 1) -> int:
    cw = len(font["0"][0])
    return max(0, (len(text) * (cw + gap) - gap) * sc)


class _Sim(Effect):
    """An effect with a little simulation that advances in fixed ticks of `tick` seconds."""

    tick = 0.1
    max_catchup = 60

    def setup(self) -> None:
        self._clock: float | None = None
        self.frac = 0.0
        self.prepare()
        self.reset()

    def prepare(self) -> None:
        """Constants and lookup tables."""

    def reset(self) -> None:
        """Start a new game."""

    def step(self) -> None:
        """One tick of the simulation."""

    def advance(self, t: float) -> None:
        if self._clock is None or t < self._clock - 1e-6:
            if self._clock is not None:
                self.reset()
            self._clock = t
            self.frac = 0.0
            return
        n = int((t - self._clock) / self.tick + 1e-9)
        if n > self.max_catchup:
            self._clock = t - self.max_catchup * self.tick
            n = self.max_catchup
        for _ in range(n):
            self.step()
        self._clock += n * self.tick
        self.frac = max(0.0, min(1.0, (t - self._clock) / self.tick))


# =================================================================== PARTY
def _make_burst(rng, pal: list, u: float) -> tuple:
    c1 = palette_color(pal, rng.random())
    c2 = palette_color(pal, rng.random()) if rng.random() < 0.45 else c1
    m = int(rng.uniform(30, 42) * min(1.6, max(0.7, u)))
    sp = rng.uniform(16.0, 21.0) * u
    ring = rng.random() < 0.35
    sparks = []
    for j in range(m):
        a = TAU * j / m + rng.uniform(-0.12, 0.12)
        v = sp * (rng.uniform(0.9, 1.0) if ring else rng.uniform(0.62, 1.0))
        sparks.append((math.cos(a) * v, math.sin(a) * v, c1 if j % 2 else c2, rng.random() * TAU))
    return c1, sparks


def _draw_rocket(cv: Canvas, x: float, y0: float, y1: float, f: float, u: float) -> None:
    for k in range(5):
        fk = f - k * 0.045
        if fk < 0:
            break
        e = 1 - (1 - fk) ** 2
        y = y0 + (y1 - y0) * e
        if k == 0:
            cv.plot_aa(x, y, (255, 230, 170), 1.3)
        else:
            cv.plot_aa(x + (0.4 if k % 2 else -0.4) * u, y, (255, 120, 30), 0.55 / k)


def _draw_burst(cv: Canvas, bx: float, by: float, color: tuple, sparks: list, a: float, life: float, u: float) -> None:
    """Sparks of one burst, `a` seconds after it went off."""
    if a < 0.35:
        f = 1 - a / 0.35
        _soft(cv, bx, by, 7.5 * u, lerp(color, WHITE, 0.5), 0.6 * f * f)
    fade = 1 - (a / life) ** 1.8
    if fade <= 0:
        return
    _soft(cv, bx, by + 0.25 * 4.5 * u * a * a, (6 + 5 * min(1.0, a)) * u, scale(color, 0.5), 0.22 * fade)
    k, g = 1.6, 4.5 * u
    hot = a < 0.18
    big = u >= 1.5
    for dx, dy, c, ph in sparks:
        col = lerp(WHITE, c, a / 0.18) if hot else c
        amt = 1.8 * fade
        if a > life * 0.5:
            amt *= 0.55 + 0.45 * math.sin(ph + a * 37.0)
        for back, part in ((0.0, 1.0), (0.06, 0.5), (0.12, 0.28), (0.18, 0.14)):
            aa = a - back
            if aa < 0:
                break
            d = (1 - math.exp(-k * aa)) / k
            x, y = bx + dx * d, by + dy * d + 0.5 * g * aa * aa
            if big and back == 0.0:
                _soft(cv, x, y, 1.1 * u, col, amt * 0.9)
            cv.plot_aa(x, y, col, amt * part)


@register
class Fireworks(Effect):
    id = "fireworks"
    name = "Fireworks"
    category = "party"
    icon = "mdi:firework"
    description = "Rockets climb and burst into glowing sparks that drift down and fade."
    params = [
        Param("colors", "Colours", "palette", "rainbow"),
        Param("bursts", "Bursts", "int", 6, 2, 9),
        Param("stars", "Stars", "bool", True),
    ]
    fps = 12.0
    loop_seconds = 8.0
    RISE = 0.85
    LIFE = 2.1

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.u = _unit(w, h)
        pal = palette(self.p["colors"])
        n = self.p["bursts"]
        L = self.loop_seconds
        self.bursts = []
        for k in range(n):
            start = (k + rng.uniform(0.0, 0.6)) * L / n
            x = rng.uniform(0.2, 0.8) * w
            y = rng.uniform(0.2, 0.42) * h
            color, sparks = _make_burst(rng, pal, self.u)
            self.bursts.append((start, x, y, color, sparks))
        self.stars = []
        if self.p["stars"]:
            for _ in range(max(4, w * h // 70)):
                self.stars.append((rng.randrange(w), rng.randrange(int(h * 0.7)), rng.random(), rng.choice((1, 2, 3))))

    def render(self, t: float) -> Canvas:
        cv = Canvas(self.w, self.h)
        L = self.loop_seconds
        for x, y, ph, n in self.stars:
            v = 0.5 + 0.5 * math.sin(TAU * (n * t / L + ph))
            b = int(18 + 50 * v * v)
            cv.set(x, y, (b, b, int(b * 1.25)))
        for start, x, y, color, sparks in self.bursts:
            age = (t - start) % L
            if age < self.RISE:
                _draw_rocket(cv, x, self.h + 1, y, age / self.RISE, self.u)
            elif age < self.RISE + self.LIFE:
                _draw_burst(cv, x, y, color, sparks, age - self.RISE, self.LIFE, self.u)
        return cv


@register
class Equalizer(Effect):
    id = "equalizer"
    name = "Equalizer"
    category = "party"
    icon = "mdi:equalizer"
    description = "LED meter bars dance to a made-up beat, with peak caps that float down."
    params = [
        Param("colors", "Colours", "palette", "neon"),
        Param("bars", "Bars", "int", 8, 4, 16),
        Param("style", "Style", "choice", "bars", options=["bars", "mirror", "spectrum"]),
        Param("peaks", "Peak caps", "bool", True),
    ]
    fps = 12.0
    loop_seconds = 4.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        n = max(2, min(self.p["bars"], w // 2))
        self.cols = []
        for i in range(n):
            x0, x1 = round(i * w / n), round((i + 1) * w / n)
            bw = x1 - x0
            self.cols.append((x0, bw - 1 if bw >= 2 else bw))
        pal = palette(self.p["colors"])
        self.colors = [palette_color(pal, i / n) for i in range(n)]
        self.bands = []
        for i in range(n):
            x = i / max(1, n - 1)
            self.bands.append(
                (
                    0.8 * max(0.0, 1 - 1.8 * x),
                    0.5 * max(0.0, 1 - abs(x - 0.5) * 3),
                    0.45 * max(0.0, 1.6 * x - 0.6),
                    rng.choice((1, 2, 3)),
                    rng.random() * TAU,
                    rng.choice((4, 6, 8)),
                    rng.random() * TAU,
                )
            )
        self.seg = 2 if h >= 20 else 1
        mirror = self.p["style"] == "mirror"
        span = h // 2 if mirror else h
        self.segs = max(2, span // self.seg)
        spec = self.p["style"] == "spectrum"
        # Colour of every segment height per bar: bright at the top, deeper at the foot.
        self.seg_colors = []
        for i in range(n):
            row = []
            for j in range(self.segs):
                f = j / max(1, self.segs - 1)
                if spec:
                    c = palette_color(pal, 0.85 * f, wrap=False)
                else:
                    c = scale(self.colors[i], 0.35 + 0.65 * f)
                row.append(c)
            self.seg_colors.append(row)

    def level(self, i: int, t: float) -> float:
        kw, sw, hw, m1, p1, m2, p2 = self.bands[i]
        L = self.loop_seconds
        kick = math.exp(-(t % 0.5) * 5)
        snare = math.exp(-((t - 0.5) % 1.0) * 5)
        hat = math.exp(-(t % 0.25) * 10)
        mel = (0.5 + 0.5 * math.sin(TAU * m1 * t / L + p1)) * (0.6 + 0.4 * math.sin(TAU * m2 * t / L + p2))
        v = 0.14 + kw * kick + sw * snare + hw * hat + 0.5 * mel
        return 1.0 if v > 1 else v

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h)
        seg, segs = self.seg, self.segs
        sh = seg - 1 if seg > 1 else 1
        mirror = self.p["style"] == "mirror"
        mid = h // 2
        for i, (x0, bw) in enumerate(self.cols):
            # Instant attack, quick linear release.
            lv = 0.0
            for k in range(5):
                v = self.level(i, t - k * 0.04) - k * 0.12
                if v > lv:
                    lv = v
            lit = int(lv * segs + 0.5)
            cols = self.seg_colors[i]
            for j in range(lit):
                c = cols[j]
                if j == lit - 1:
                    c = lerp(c, WHITE, 0.25)
                if mirror:
                    cv.fill_rect(x0, mid - (j + 1) * seg, bw, sh, c)
                    cv.fill_rect(x0, mid + j * seg + (1 if seg > 1 else 0), bw, sh, scale(c, 0.55))
                else:
                    cv.fill_rect(x0, h - (j + 1) * seg + (1 if seg > 1 else 0), bw, sh, c)
            if self.p["peaks"]:
                pk = 0.0
                for k in range(16):
                    dt = k * 0.05
                    v = self.level(i, t - dt) - 2.2 * dt * dt
                    if v > pk:
                        pk = v
                pj = min(segs - 1, int(pk * segs + 0.5))
                if pj >= lit and pj > 0:
                    c = lerp(self.colors[i], WHITE, 0.6)
                    if mirror:
                        cv.fill_rect(x0, mid - (pj + 1) * seg, bw, sh, c)
                    else:
                        cv.fill_rect(x0, h - (pj + 1) * seg + (1 if seg > 1 else 0), bw, sh, c)
        return cv


@register
class Disco(Effect):
    id = "disco"
    name = "Disco floor"
    category = "party"
    icon = "mdi:dance-ballroom"
    description = "A glowing dance floor whose tiles pulse to the beat in changing patterns."
    params = [
        Param("colors", "Colours", "palette", "party"),
        Param("bpm", "Tempo", "choice", "120", options=["90", "120", "150"]),
        Param("strobe", "Strobe flash", "bool", False),
    ]
    fps = 10.0
    loop_seconds = 8.0

    def setup(self) -> None:
        w, h = self.w, self.h
        bpm = int(self.p["bpm"])
        # Whole beats per loop: 90 -> 12, 120 -> 16, 150 -> 20 in 8 s.
        self.beats = round(self.loop_seconds * bpm / 60)
        self.beat = self.loop_seconds / self.beats
        self.pitch = max(3, round(min(w, h) / 8))
        self.tx, self.ty = -(-w // self.pitch), -(-h // self.pitch)
        self.cx, self.cy = (self.tx - 1) / 2, (self.ty - 1) / 2
        pal = palette(self.p["colors"])
        self.pal = [palette_color(pal, k / 6) for k in range(6)]

    def lit(self, mode: int, x: int, y: int, b: int) -> bool:
        if mode == 0:
            return (x + y + b) % 2 == 0
        if mode == 1:
            return int(max(abs(x - self.cx), abs(y - self.cy)) + 0.5) % 3 == b % 3
        if mode == 2:
            return (x - y + b) % 4 == 0 or (x + y + b) % 4 == 0
        return _h(x, y, b) < 0.45

    def render(self, t: float) -> Canvas:
        cv = Canvas(self.w, self.h)
        p = self.pitch
        pos = (t % self.loop_seconds) / self.beat
        b = int(pos) % self.beats
        ph = pos - int(pos)
        env = 0.3 + 0.7 * math.exp(-ph * 3.2)
        mode = (b // 4) % 4
        strobe = self.p["strobe"] and ph < 0.12 and b % 4 == 3
        for ty in range(self.ty):
            for tx in range(self.tx):
                c = self.pal[int(_h(tx, ty, b // 2) * 6)]
                if self.lit(mode, tx, ty, b):
                    k = env
                    hi = True
                else:
                    k = 0.09
                    hi = False
                col = scale(c, k)
                if strobe:
                    col = lerp(col, WHITE, 0.7)
                x0, y0 = tx * p, ty * p
                cv.fill_rect(x0, y0, p - 1, p - 1, col)
                if hi and p >= 4:
                    cv.set(x0, y0, lerp(col, WHITE, 0.45))
        return cv


@register
class Confetti(Effect):
    id = "confetti"
    name = "Confetti"
    category = "party"
    icon = "mdi:party-popper"
    description = "Colourful paper flakes flutter down, flashing as they spin."
    params = [Param("colors", "Colours", "palette", "party"), Param("amount", "Amount", "int", 6, 1, 10)]
    fps = 12.0
    loop_seconds = 6.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.u = _unit(w, h)
        self.sz = max(1, round(self.u))
        pal = palette(self.p["colors"])
        n = max(6, int(w * h / 22 * self.p["amount"] / 5 / (self.sz * self.sz)))
        self.span = h + 3 * self.sz
        self.pieces = [
            (
                rng.uniform(0, w),
                rng.uniform(0, self.span),
                rng.choice((2, 3, 3, 4)),
                rng.uniform(0.8, 2.0) * self.u,
                rng.choice((1, 2)),
                rng.random() * TAU,
                rng.choice((3, 4, 5, 6)),
                rng.random() * TAU,
                palette_color(pal, rng.random()),
            )
            for _ in range(n)
        ]

    def render(self, t: float) -> Canvas:
        w = self.w
        cv = Canvas(w, self.h)
        L, sz = self.loop_seconds, self.sz
        f = t / L
        for x0, y0, k, amp, m, ph, q, ph2, c in self.pieces:
            y = (y0 + f * k * self.span) % self.span - 2 * sz
            x = (x0 + amp * math.sin(TAU * m * f + ph)) % w
            s = math.cos(TAU * q * f + ph2)
            a = abs(s)
            col = scale(c, 0.35 + 0.65 * a)
            xi, yi = int(x), int(y)
            if a > 0.6:
                cv.fill_rect(xi, yi, 2 * sz, sz, col)
            elif a > 0.25:
                cv.fill_rect(xi, yi, sz, sz, col)
                cv.fill_rect(xi + (sz if s > 0 else -sz), yi + sz, sz, sz, col)
            else:
                cv.fill_rect(xi, yi, sz, 2 * sz, scale(col, 0.7))
        return cv


def _heart_val(x: float, y: float) -> float:
    """Implicit heart: <= 0 inside. x right, y up, about -1.15..1.15 wide, -1..1.25 tall."""
    a = x * x + y * y - 1
    return a * a * a - x * x * y * y * y


@register
class Heartbeat(Effect):
    id = "heartbeat"
    name = "Heartbeat"
    category = "party"
    icon = "mdi:heart-pulse"
    description = "A big heart beats lub-dub while a monitor draws the pulse below it."
    params = [
        Param("color", "Heart", "color", "red"),
        Param("line", "Pulse line", "color", "lime"),
        Param("bpm", "Beats per minute", "int", 72, 40, 150),
    ]
    fps = 12.0
    loop_seconds = 60 / 72

    def setup(self) -> None:
        w, h = self.w, self.h
        self.loop_seconds = 60.0 / self.p["bpm"]
        self.heart = solid(self.p["color"], RED)
        self.line = solid(self.p["line"], (150, 255, 0))
        self.band = max(4, round(h * 0.3))
        top = h - self.band
        self.R = max(2.0, min(w * 0.34, (top - 1) / 2.75))
        self.hx, self.hy = (w - 1) / 2, max(1.05 * self.R * 1.13, (top - 1) / 2 - 0.08 * self.R)
        # One beat across the screen: the trace height per column (min, max) in 0..1.
        self.trace = []
        for x in range(w):
            vals = [self.ecg((x + s / 4) / w) for s in range(4)]
            self.trace.append((min(vals), max(vals)))
        self.base = h - 1 - self.band * 0.3
        self.amp = self.band * 0.75

    @staticmethod
    def ecg(p: float) -> float:
        def bump(c: float, wd: float) -> float:
            return math.exp(-(((p - c) / wd) ** 2))

        return 0.12 * bump(0.16, 0.035) - 0.15 * bump(0.3, 0.012) + 1.0 * bump(0.33, 0.014) - 0.3 * bump(0.36, 0.014) + 0.22 * bump(0.55, 0.045)

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h)
        P = self.loop_seconds
        head = ((t / P) % 1.0) * w
        # Heart pulse: the R spike sits at 0.33 of the trace.
        ph = (t / P - 0.33) % 1.0
        pulse = math.exp(-((ph / 0.07) ** 2)) + 0.6 * math.exp(-(((ph - 0.2) / 0.07) ** 2)) + math.exp(-(((ph - 1) / 0.07) ** 2))
        R = self.R * (1 + 0.13 * pulse)
        hx, hy = self.hx, self.hy
        col = self.heart
        light = lerp(col, WHITE, 0.45)
        deep = scale(col, 0.45)
        glow = scale(col, 0.18 + 0.25 * pulse)
        x0, x1 = max(0, int(hx - R * 1.6)), min(w - 1, int(hx + R * 1.6) + 1)
        y0, y1 = max(0, int(hy - R * 1.7)), min(h - 1, int(hy + R * 1.5) + 1)
        inv = 1.0 / R
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                hits = 0
                for sx, sy in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
                    X = (x + sx - 0.5 - hx) * inv
                    Y = -(y + sy - 0.5 - hy) * inv + 0.2
                    if _heart_val(X, Y) <= 0:
                        hits += 1
                X = (x - hx) * inv
                Y = -(y - hy) * inv + 0.2
                if hits:
                    f = (Y + 1) / 2.25
                    c = lerp(deep, col, min(1.0, f * 1.6))
                    if X < -0.2 and Y > 0.4:
                        c = lerp(c, light, min(1.0, (Y - 0.4) * 2 * (-X - 0.2) * 3))
                    cv.blend(x, y, c, hits / 4)
                else:
                    if _heart_val(X / 1.22, Y / 1.22) <= 0:
                        cv.add(x, y, glow, 1.0)
                    elif _heart_val(X / 1.42, Y / 1.42) <= 0:
                        cv.add(x, y, glow, 0.4)
        # Monitor trace, written by a moving head and fading behind it.
        lc = self.line
        base, amp = self.base, self.amp
        for x in range(w):
            age = ((head - x - 0.5) % w) / w
            k = (1 - age) ** 1.6
            if k < 0.04:
                continue
            lo, hi = self.trace[x]
            ya, yb = int(base - hi * amp + 0.5), int(base - lo * amp + 0.5)
            c = scale(lc, k)
            for y in range(max(0, ya), min(h, yb + 1)):
                cv.set(x, y, c)
        hxp = int(head) % w
        lo, hi = self.trace[hxp]
        _soft(cv, hxp, base - hi * amp, 2.2, lerp(lc, WHITE, 0.5), 0.8)
        return cv


@register
class NeonTunnel(Effect):
    id = "neon_tunnel"
    name = "Neon tunnel"
    category = "party"
    icon = "mdi:square-circle"
    description = "Glowing neon rings rush out of the centre: a tunnel you fly through."
    params = [
        Param("colors", "Colours", "palette", "neon"),
        Param("shape", "Shape", "choice", "square", options=["square", "round", "diamond"]),
    ]
    fps = 12.0
    loop_seconds = 4.0
    RINGS = 6  # rings that pass per loop

    def setup(self) -> None:
        w, h = self.w, self.h
        cx, cy = (w - 1) / 2, (h - 1) / 2
        shape = self.p["shape"]
        near = max(1.0, min(w, h) * 0.13)
        self.depth = []
        self.fade = []
        k = 1.9
        for y in range(h):
            for x in range(w):
                dx, dy = abs(x - cx), abs(y - cy)
                if shape == "round":
                    r = math.hypot(dx, dy)
                elif shape == "diamond":
                    r = (dx + dy) * 0.72
                else:
                    r = max(dx, dy)
                self.depth.append(math.log(r + 0.7) * k)
                f = min(1.0, (r + 0.3) / near)
                self.fade.append(f * f)
        pal = palette(self.p["colors"])
        cols = [palette_color(pal, i / self.RINGS) for i in range(self.RINGS)]
        lut = []
        for c in cols:
            row = []
            for i in range(32):
                f = (i + 0.5) / 32
                v = math.exp(-(((f - 0.5) / 0.12) ** 2)) * 1.15 + 0.07
                row.append((min(255, int(c[0] * v)), min(255, int(c[1] * v)), min(255, int(c[2] * v))))
            lut.append(row)
        self.lut = lut

    def render(self, t: float) -> Canvas:
        cv = Canvas(self.w, self.h)
        buf = cv.buf
        shift = self.RINGS * (t / self.loop_seconds)
        n = self.RINGS
        lut = self.lut
        i = 0
        for d, fd in zip(self.depth, self.fade):
            u = d - shift
            fl = math.floor(u)
            c = lut[int(fl) % n][int((u - fl) * 32)]
            if fd < 1:
                buf[i] = int(c[0] * fd)
                buf[i + 1] = int(c[1] * fd)
                buf[i + 2] = int(c[2] * fd)
            else:
                buf[i], buf[i + 1], buf[i + 2] = c
            i += 3
        return cv


@register
class Lasers(Effect):
    id = "lasers"
    name = "Laser show"
    category = "party"
    icon = "mdi:laser-pointer"
    description = "Laser beams sweep through the haze from the stage, crossing and blinking."
    params = [Param("colors", "Colours", "palette", "neon"), Param("beams", "Beams", "int", 4, 2, 6)]
    fps = 12.0
    loop_seconds = 4.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        n = self.p["beams"]
        self.pal = palette(self.p["colors"])
        self.u = _unit(w, h)
        self.beams = []
        for i in range(n):
            sx = (i + 0.5) / n * (w - 1)
            self.beams.append((sx, h - 0.5, rng.uniform(0.18, 0.34) * math.pi, rng.choice((1, 2)), rng.random() * TAU, i / n))
        # Intensity by distance from the beam axis (in 1/8 px): hot core and soft haze.
        self.prof = [min(1.6, 1.25 * math.exp(-((d / 8) ** 2) / 0.28) + 0.3 * math.exp(-((d / 8) ** 2) / 2.5)) for d in range(32)]
        self.xs = list(range(w))

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        L = self.loop_seconds
        f = t / L
        acc_r = [0.0] * (w * h)
        acc_g = [0.0] * (w * h)
        acc_b = [0.0] * (w * h)
        beat = int(t / 0.5) % 8
        prof = self.prof
        far = math.hypot(w, h)
        on_beams = []
        for k, (sx, sy, amp, m, ph, hue) in enumerate(self.beams):
            if (beat + k) % 5 == 4:
                continue
            ang = -math.pi / 2 + amp * math.sin(TAU * m * f + ph)
            nx, ny = math.cos(ang), math.sin(ang)
            c = palette_color(self.pal, hue + f)
            on_beams.append((sx, sy, nx, ny, c))
            for y in range(h):
                ry = y - sy
                i = y * w
                for x in self.xs:
                    rx = x - sx
                    along = rx * nx + ry * ny
                    if along < 0:
                        i += 1
                        continue
                    d = rx * ny - ry * nx
                    if d < 0:
                        d = -d
                    if d < 4:
                        v = prof[int(d * 8)] * (1 - 0.55 * along / far)
                        acc_r[i] += c[0] * v
                        acc_g[i] += c[1] * v
                        acc_b[i] += c[2] * v
                    i += 1
        cv = Canvas(w, h)
        buf = cv.buf
        j = 0
        for i in range(w * h):
            r, g, b = acc_r[i], acc_g[i], acc_b[i]
            buf[j] = 255 if r > 255 else int(r)
            buf[j + 1] = 255 if g > 255 else int(g)
            buf[j + 2] = 255 if b > 255 else int(b)
            j += 3
        for sx, sy, _nx, _ny, c in on_beams:
            _soft(cv, sx, sy, 2.5 * self.u, lerp(c, WHITE, 0.5), 0.9)
        return cv


# =================================================================== RETRO
@register
class Life(_Sim):
    id = "life"
    name = "Game of Life"
    category = "retro"
    icon = "mdi:grid"
    description = "Conway's cells live, die and are born; colour shows their age. Reseeds when it settles."
    params = [
        Param("colors", "Colours", "palette", "neon"),
        Param("density", "Start density %", "int", 34, 10, 60),
        Param("speed", "Generations per second", "int", 5, 1, 12),
    ]
    fps = 10.0

    def prepare(self) -> None:
        w, h = self.w, self.h
        self.tick = 1.0 / self.p["speed"]
        self.c = c = max(1, min(w, h) // 32)
        self.cols, self.rows = cols, rows = w // c, h // c
        self.ox, self.oy = (w - cols * c) // 2, (h - rows * c) // 2
        self.nb = [
            tuple(((y + dy) % rows) * cols + (x + dx) % cols for dx, dy in ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)))
            for y in range(rows)
            for x in range(cols)
        ]
        pal = palette(self.p["colors"])
        self.age_colors = [lerp(palette_color(pal, 0.0, wrap=False), WHITE, 0.6)] + [
            palette_color(pal, min(1.0, a / 30), wrap=False) for a in range(1, 41)
        ]
        self.ghost = scale(lerp(palette_color(pal, 0.7, wrap=False), BLUE, 0.4), 0.45)

    def reset(self) -> None:
        n = self.cols * self.rows
        d = self.p["density"] / 100
        self.grid = bytearray(1 if self.rng.random() < d else 0 for _ in range(n))
        self.age = [0] * n
        self.dead_at = [-100] * n
        self.gen = 0
        self.seen: dict[bytes, int] = {}
        self.end: int | None = None
        self.start = 0

    def step(self) -> None:
        if self.start < 3:
            self.start += 1
        if self.end is not None:
            self.end += 1
            if self.end > 10:
                self.reset()
            return
        g, nb, age, dead_at = self.grid, self.nb, self.age, self.dead_at
        n = len(g)
        new = bytearray(n)
        gen = self.gen = self.gen + 1
        pop = 0
        for i in range(n):
            a, b, c, d, e, f, k, m = nb[i]
            s = g[a] + g[b] + g[c] + g[d] + g[e] + g[f] + g[k] + g[m]
            if s == 3 or (s == 2 and g[i]):
                new[i] = 1
                pop += 1
                age[i] = age[i] + 1 if g[i] else 0
            elif g[i]:
                dead_at[i] = gen
        self.grid = new
        key = bytes(new)
        if pop < max(3, n // 60) or (key in self.seen and gen - self.seen[key] <= 30):
            self.end = 0
        self.seen[key] = gen
        if len(self.seen) > 64:
            self.seen = {k: v for k, v in self.seen.items() if gen - v <= 30}

    def render(self, t: float) -> Canvas:
        self.advance(t)
        cv = Canvas(self.w, self.h)
        c, cols = self.c, self.cols
        fade = 1.0
        if self.end is not None:
            fade = max(0.0, 1 - (self.end + self.frac) / 10)
        elif self.start < 3:
            fade = min(1.0, (self.start + self.frac) / 3)
        ac, ghost = self.age_colors, self.ghost
        gen = self.gen + self.frac
        for i, alive in enumerate(self.grid):
            if alive:
                col = ac[min(40, self.age[i])]
            else:
                da = gen - self.dead_at[i]
                if da > 4:
                    continue
                col = scale(ghost, 1 - da / 4)
            if fade < 1:
                col = scale(col, fade)
            x, y = i % cols, i // cols
            if c == 1:
                cv.set(self.ox + x, self.oy + y, col)
            else:
                cv.fill_rect(self.ox + x * c, self.oy + y * c, c, c, col)
        return cv


@register
class Hourglass(_Sim):
    id = "hourglass"
    name = "Sand hourglass"
    category = "retro"
    icon = "mdi:timer-sand"
    description = "Grains of sand pour through the neck of an hourglass, which flips over when it runs out."
    params = [Param("colors", "Sand", "palette", "golden"), Param("glass", "Glass", "color", "sky")]
    fps = 15.0
    tick = 1 / 25
    max_catchup = 75
    FLIP = 1.0

    def prepare(self) -> None:
        w, h = self.w, self.h
        S = self.S = min(w, h)
        self.ox, self.oy = (w - S) // 2, (h - S) // 2
        cap = max(1, S // 16)
        top = cap + 1
        bot = S - 1 - top
        mid = (S - 1) / 2
        half = (bot - top) / 2
        maxw = S * 0.31
        neck = 1.0 if S < 48 else 1.6
        ins = bytearray(S * S)
        for y in range(top, bot + 1):
            u = max(0.0, abs(y - mid) - 0.5) / max(1.0, half - 0.5)
            hw = neck + (maxw - neck) * math.sin(min(1.0, u * 1.2) * math.pi / 2) ** 1.25
            for x in range(S):
                if abs(x - mid) < hw:
                    ins[y * S + x] = 1
        self.ins = ins
        self.top, self.bot = top, bot
        self.neck_y = int(mid)  # the upper neck row (rows int(mid), int(mid)+1 are the neck)
        pal = palette(self.p["colors"])
        self.tints = [palette_color(pal, k * 0.17, wrap=False) for k in range(4)]
        glass = solid(self.p["glass"], (40, 150, 255))
        # Static picture: background, glass, wooden caps and posts.
        bg = (4, 6, 16)
        base = bytearray(bytes(bg) * (S * S))

        def put(x: int, y: int, col: tuple) -> None:
            if 0 <= x < S and 0 <= y < S:
                i = (y * S + x) * 3
                base[i : i + 3] = bytes(col)

        inner = scale(glass, 0.07)
        edge = scale(glass, 0.42)
        for y in range(S):
            for x in range(S):
                i = y * S + x
                if ins[i]:
                    put(x, y, inner)
                elif any(
                    0 <= x + dx < S and 0 <= y + dy < S and ins[(y + dy) * S + x + dx]
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1))
                ):
                    put(x, y, edge)
        wood, wood_hi, wood_lo = (150, 75, 20), (215, 130, 50), (90, 40, 10)
        x0, x1 = round(S * 0.12), S - 1 - round(S * 0.12)
        for y in list(range(cap)) + list(range(S - cap, S)):
            for x in range(x0, x1 + 1):
                put(x, y, wood_hi if y in (0, S - cap) else wood_lo if y in (cap - 1, S - 1) else wood)
        for y in range(cap, S - cap):
            put(x0 + 1, y, wood_lo)
            put(x1 - 1, y, wood_lo)
        # A glint on the glass.
        for y in range(top + 2, top + 2 + max(2, S // 8)):
            for x in range(S):
                if ins[y * S + x]:
                    put(x + 1, y, lerp(inner, WHITE, 0.25))
                    break
        self.base = base

    def reset(self) -> None:
        S = self.S
        self.cell = bytearray(S * S)
        spots = [i for i in range(S * (S // 2)) if self.ins[i]]
        spots.sort(key=lambda i: -(i // S))
        n = int(len(spots) * 0.82)
        for i in spots[:n]:
            self.cell[i] = 1 + self.rng.randrange(4)
        self.flip: float | None = None
        self.still = 0
        self.dir = False

    def step(self) -> None:
        if self.flip is not None:
            self.flip += self.tick
            if self.flip >= self.FLIP:
                self.cell = self.cell[::-1]
                self.flip = None
                self.still = 0
            return
        S, cell, ins, rng = self.S, self.cell, self.ins, self.rng
        self.dir = not self.dir
        xs = range(S) if self.dir else range(S - 1, -1, -1)
        moved = 0
        mid = (S - 1) / 2
        for y in range(self.bot - 1, self.top - 1, -1):
            row = y * S
            below = row + S
            throttle = y + 1 == self.neck_y
            for x in xs:
                v = cell[row + x]
                if not v:
                    continue
                if throttle and rng.random() > 0.45:
                    continue
                j = below + x
                if ins[j] and not cell[j]:
                    cell[j], cell[row + x] = v, 0
                    moved += 1
                    continue
                for dx in (1, -1) if rng.random() < 0.5 else (-1, 1):
                    xx = x + dx
                    if 0 <= xx < S:
                        j = below + xx
                        if ins[j] and not cell[j]:
                            cell[j], cell[row + x] = v, 0
                            moved += 1
                            break
                else:
                    # Resting on the glass wall (not on sand): slide toward the middle.
                    if not ins[below + x]:
                        xx = x + (1 if x < mid else -1)
                        if ins[row + xx] and not cell[row + xx]:
                            cell[row + xx], cell[row + x] = v, 0
                            moved += 1
        if moved:
            self.still = 0
        else:
            self.still += 1
            if self.still > 12:
                self.flip = 0.0

    def render(self, t: float) -> Canvas:
        self.advance(t)
        S = self.S
        sq = bytearray(self.base)
        tints = self.tints
        for i, v in enumerate(self.cell):
            if v:
                sq[i * 3 : i * 3 + 3] = bytes(tints[v - 1])
        if self.flip is not None:
            a = math.pi * _smooth(self.flip / self.FLIP)
            ca, sa = math.cos(a), math.sin(a)
            m = (S - 1) / 2
            bg = bytes((4, 6, 16))
            out = bytearray(bg * (S * S))
            for y in range(S):
                dy = y - m
                for x in range(S):
                    dx = x - m
                    sx = round(ca * dx + sa * dy + m)
                    sy = round(-sa * dx + ca * dy + m)
                    if 0 <= sx < S and 0 <= sy < S:
                        j = (sy * S + sx) * 3
                        i = (y * S + x) * 3
                        out[i : i + 3] = sq[j : j + 3]
            sq = out
        cv = Canvas(self.w, self.h, (4, 6, 16))
        w = self.w
        for y in range(S):
            i = ((self.oy + y) * w + self.ox) * 3
            cv.buf[i : i + S * 3] = sq[y * S * 3 : (y + 1) * S * 3]
        return cv


@register
class Snake(_Sim):
    id = "snake"
    name = "Snake"
    category = "retro"
    icon = "mdi:snake"
    description = "A snake hunts apples and grows longer. It steers itself and starts over when stuck."
    params = [
        Param("colors", "Snake", "palette", "aurora"),
        Param("apple", "Apple", "color", "red"),
        Param("speed", "Speed", "int", 9, 3, 20),
    ]
    fps = 12.0

    def prepare(self) -> None:
        w, h = self.w, self.h
        self.tick = 1.0 / self.p["speed"]
        self.c = c = max(1, min(w, h) // 16)
        self.cols, self.rows = w // c, h // c
        self.ox, self.oy = (w - self.cols * c) // 2, (h - self.rows * c) // 2
        self.pal = palette(self.p["colors"])
        self.apple_c = solid(self.p["apple"], RED)
        cols, rows = self.cols, self.rows
        self.nbr = {
            (x, y): [(x + dx, y + dy) for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)) if 0 <= x + dx < cols and 0 <= y + dy < rows]
            for y in range(rows)
            for x in range(cols)
        }

    def reset(self) -> None:
        cy = self.rows // 2
        self.body = [(min(3, self.cols - 1) - i, cy) for i in range(min(4, self.cols))]
        self.dead = 0
        self._apple()

    def _apple(self) -> None:
        taken = set(self.body)
        free = [p for p in self.nbr if p not in taken]
        self.apple = self.rng.choice(free) if free else None

    def _area(self, start: tuple, blocked: set, limit: int) -> int:
        seen, todo = {start}, [start]
        while todo and len(seen) < limit:
            for n in self.nbr[todo.pop()]:
                if n not in seen and n not in blocked:
                    seen.add(n)
                    todo.append(n)
        return len(seen)

    def _first_step(self, goal: tuple, blocked: set) -> tuple | None:
        head = self.body[0]
        prev: dict = {head: None}
        todo = [head]
        while todo:
            nxt = []
            for c in todo:
                for n in self.nbr[c]:
                    if n in prev or n in blocked:
                        continue
                    prev[n] = c
                    if n == goal:
                        while prev[n] != head:
                            n = prev[n]
                        return n
                    nxt.append(n)
            todo = nxt
        return None

    def step(self) -> None:
        if self.dead:
            self.dead += 1
            if self.dead > 10:
                self.reset()
            return
        if self.apple is None:
            self.dead = 1
            return
        blocked = set(self.body[:-1])
        need = len(self.body) + 2
        move = self._first_step(self.apple, blocked)
        if move is not None and self._area(move, blocked, need) < need:
            move = None
        if move is None:
            options = [n for n in self.nbr[self.body[0]] if n not in blocked]
            if not options:
                self.dead = 1
                return
            move = max(options, key=lambda n: self._area(n, blocked | {self.body[0]}, 4 * need))
        self.body.insert(0, move)
        if move == self.apple:
            self._apple()
        else:
            self.body.pop()

    def render(self, t: float) -> Canvas:
        self.advance(t)
        cv = Canvas(self.w, self.h, (3, 5, 4))
        c, ox, oy = self.c, self.ox, self.oy
        if self.apple:
            ax, ay = self.apple
            _soft(cv, ox + ax * c + (c - 1) / 2, oy + ay * c + (c - 1) / 2, 2.5 * c, self.apple_c, 0.35)
            cv.fill_rect(ox + ax * c, oy + ay * c, c, c, self.apple_c)
            if c >= 2:
                cv.set(ox + ax * c + c - 1, oy + ay * c, (40, 200, 40))
                cv.set(ox + ax * c, oy + ay * c, lerp(self.apple_c, WHITE, 0.5))
        n = len(self.body)
        for i in range(n - 1, -1, -1):
            x, y = self.body[i]
            if self.dead:
                col = (255, 40, 40) if self.dead % 2 else (255, 255, 255)
            else:
                col = palette_color(self.pal, 0.95 - 0.7 * i / max(1, n - 1), wrap=False)
                if i == 0:
                    col = lerp(col, WHITE, 0.35)
                elif i % 2:
                    col = scale(col, 0.82)
            cv.fill_rect(ox + x * c, oy + y * c, c, c, col)
        if c >= 2 and not self.dead and n > 1:
            (hx, hy), (nx, ny) = self.body[0], self.body[1]
            dx, dy = hx - nx, hy - ny
            ex = ox + hx * c + (c - 1 if dx > 0 else 0 if dx < 0 else c // 2)
            ey = oy + hy * c + (c - 1 if dy > 0 else 0 if dy < 0 else 0)
            cv.set(ex, ey, (10, 10, 10))
        return cv


@register
class Pong(_Sim):
    id = "pong"
    name = "Pong"
    category = "retro"
    icon = "mdi:table-tennis"
    description = "Two paddles rally a ball by themselves; now and then one misses and the score goes up."
    params = [
        Param("style", "Style", "choice", "neon", options=["neon", "classic"]),
        Param("speed", "Ball speed", "int", 5, 1, 10),
    ]
    fps = 15.0
    tick = 1 / 60
    max_catchup = 180

    def prepare(self) -> None:
        w, h = self.w, self.h
        self.bs = max(1, round(min(w, h) / 16))
        self.ph = max(3, round(h * 0.22))
        self.pw = max(1, self.bs // 2)
        self.lx, self.rx = 1, w - 1 - self.pw
        self.speed = w * (0.45 + 0.08 * self.p["speed"])
        neon = self.p["style"] == "neon"
        self.lcol = (0, 230, 255) if neon else WHITE
        self.rcol = (255, 0, 200) if neon else WHITE
        self.ballc = (255, 240, 120) if neon else WHITE

    def reset(self) -> None:
        self.score = [0, 0]
        self.py = [(self.h - self.ph) / 2] * 2
        self.flash = 0.0
        self.serve(1 if self.rng.random() < 0.5 else -1)

    def serve(self, d: int) -> None:
        w, h = self.w, self.h
        self.bx, self.by = (w - self.bs) / 2, self.rng.uniform(0.25, 0.75) * (h - self.bs)
        self.vx = d * self.speed
        self.vy = self.rng.uniform(-0.5, 0.5) * self.speed
        self.wait = 0.7
        self.trail: list[tuple[float, float]] = []
        self.k = 0
        self.aim()

    def aim(self) -> None:
        """Where the receiving paddle wants the ball to hit it (sometimes too far: a miss)."""
        ph, bs = self.ph, self.bs
        if self.rng.random() < 0.2:
            self.err = self.rng.choice((-1, 1)) * (ph / 2 + bs + 1.5)
        else:
            self.err = self.rng.uniform(-0.38, 0.38) * ph

    def predict(self, x_at: float) -> float:
        span = self.h - self.bs
        if self.vx == 0:
            return self.by
        y = self.by + self.vy * (x_at - self.bx) / self.vx
        period = 2 * span
        y %= period
        return period - y if y > span else y

    def step(self) -> None:
        dt, h, ph, bs = self.tick, self.h, self.ph, self.bs
        vmax = h * 1.3 * dt
        if self.flash > 0:
            self.flash -= dt
        for side in (0, 1):
            coming = (self.vx < 0) == (side == 0) and self.wait <= 0
            if coming:
                px = self.lx + self.pw if side == 0 else self.rx - bs
                target = self.predict(px) + bs / 2 - ph / 2 + self.err
            else:
                target = (h - ph) / 2
            d = target - self.py[side]
            sp = vmax if coming else vmax * 0.4
            self.py[side] += max(-sp, min(sp, d))
            self.py[side] = max(0.0, min(h - ph, self.py[side]))
        if self.wait > 0:
            self.wait -= dt
            return
        self.bx += self.vx * dt
        self.by += self.vy * dt
        span = h - bs
        if self.by < 0:
            self.by, self.vy = -self.by, -self.vy
        elif self.by > span:
            self.by, self.vy = 2 * span - self.by, -self.vy
        self.k += 1
        if self.k % 3 == 0:
            self.trail.append((self.bx, self.by))
            del self.trail[:-5]
        for side in (0, 1):
            if side == 0 and self.vx < 0 and self.lx + self.pw - 1 <= self.bx <= self.lx + self.pw:
                pass
            elif side == 1 and self.vx > 0 and self.rx - bs <= self.bx <= self.rx - bs + 1:
                pass
            else:
                continue
            py = self.py[side]
            if py - bs < self.by < py + ph:
                off = (self.by + bs / 2 - (py + ph / 2)) / (ph / 2 + bs / 2)
                sp = min(self.speed * 1.6, abs(self.vx) * 1.04)
                self.vx = sp if side == 0 else -sp
                self.vy = off * sp * 0.85
                self.bx = self.lx + self.pw if side == 0 else self.rx - bs
                self.aim()
        if self.bx < -bs * 3 or self.bx > self.w + bs * 2:
            winner = 1 if self.bx < 0 else 0
            self.score[winner] += 1
            self.flash = 0.4
            if self.score[winner] > 9:
                self.score = [0, 0]
            self.serve(-1 if winner == 0 else 1)

    def render(self, t: float) -> Canvas:
        self.advance(t)
        w, h, bs, ph, pw = self.w, self.h, self.bs, self.ph, self.pw
        cv = Canvas(w, h)
        dim = (40, 40, 60)
        sc = max(1, h // 32)
        for y in range(0, h, 2 * sc):
            cv.fill_rect(w // 2 - (sc if sc > 1 else 0), y, sc, sc, dim)
        if h >= 16 and w >= 24:
            s0, s1 = str(self.score[0]), str(self.score[1])
            sy = 1
            _digits(cv, s0, w // 2 - 2 * sc - _digits_width(s0, FONT35, sc), sy, scale(self.lcol, 0.45), FONT35, sc)
            _digits(cv, s1, w // 2 + 2 * sc, sy, scale(self.rcol, 0.45), FONT35, sc)
        cv.fill_rect(self.lx, round(self.py[0]), pw, ph, self.lcol)
        cv.fill_rect(self.rx, round(self.py[1]), pw, ph, self.rcol)
        if self.wait > 0 and int(self.wait * 6) % 2:
            return cv
        for k, (x, y) in enumerate(self.trail):
            cv.fill_rect(round(x), round(y), bs, bs, scale(self.ballc, 0.1 + 0.08 * k))
        bx, by = round(self.bx), round(self.by)
        _soft(cv, self.bx + (bs - 1) / 2, self.by + (bs - 1) / 2, bs * 2.2, self.ballc, 0.3)
        cv.fill_rect(bx, by, bs, bs, WHITE if self.flash > 0 else self.ballc)
        return cv


TETROMINOES = {
    "I": [(0, 0), (1, 0), (2, 0), (3, 0)],
    "O": [(0, 0), (1, 0), (0, 1), (1, 1)],
    "T": [(0, 0), (1, 0), (2, 0), (1, 1)],
    "S": [(1, 0), (2, 0), (0, 1), (1, 1)],
    "Z": [(0, 0), (1, 0), (1, 1), (2, 1)],
    "J": [(0, 0), (0, 1), (1, 1), (2, 1)],
    "L": [(2, 0), (0, 1), (1, 1), (2, 1)],
}
BLOCK_SCHEMES = {
    "classic": [(0, 220, 255), (255, 220, 0), (170, 40, 255), (40, 230, 60), (255, 30, 40), (40, 80, 255), (255, 130, 0)],
    "neon": [(255, 0, 140), (0, 255, 200), (255, 255, 0), (120, 0, 255), (0, 140, 255), (255, 90, 0), (150, 255, 0)],
    "pastel": [(255, 170, 200), (255, 220, 160), (200, 255, 190), (170, 220, 255), (220, 180, 255), (255, 200, 140), (160, 255, 230)],
    "fire": [(255, 40, 0), (255, 110, 0), (255, 180, 0), (255, 230, 60), (220, 20, 0), (255, 150, 40), (255, 80, 20)],
    "ice": [(255, 255, 255), (160, 240, 255), (60, 170, 255), (30, 90, 230), (120, 200, 255), (200, 250, 255), (80, 130, 255)],
}


def _rotations(cells: list) -> list:
    out: list = []
    cur = cells
    for _ in range(4):
        mx, my = min(c[0] for c in cur), min(c[1] for c in cur)
        norm = sorted((x - mx, y - my) for x, y in cur)
        if norm not in out:
            out.append(norm)
        cur = [(y, -x) for x, y in cur]
    return out


ROTS = {k: _rotations(v) for k, v in TETROMINOES.items()}


def _bevel(cv: Canvas, x: int, y: int, c: int, col: tuple) -> None:
    """One block: flat at 1 px, lit edge top-left and shade bottom-right when bigger."""
    if c == 1:
        cv.set(x, y, col)
        return
    cv.fill_rect(x, y, c, c, col)
    hi, lo = lerp(col, WHITE, 0.45), scale(col, 0.55)
    if c == 2:
        cv.set(x, y, hi)
        cv.set(x + 1, y + 1, lo)
        return
    cv.hline(x, x + c - 1, y, hi)
    cv.vline(x, y, y + c - 1, hi)
    cv.hline(x + 1, x + c - 1, y + c - 1, lo)
    cv.vline(x + c - 1, y + 1, y + c - 1, lo)


@register
class Blocks(_Sim):
    id = "blocks"
    name = "Falling blocks"
    category = "retro"
    icon = "mdi:view-grid-plus"
    description = "Blocks fall, slide into place and full rows flash away. It plays by itself."
    params = [
        Param("colors", "Colours", "choice", "classic", options=list(BLOCK_SCHEMES)),
        Param("speed", "Speed", "int", 5, 1, 10),
    ]
    fps = 12.0

    def prepare(self) -> None:
        w, h = self.w, self.h
        self.tick = 0.13 - 0.01 * self.p["speed"]
        self.c = c = max(1, h // 16)
        self.rows = h // c
        self.cols = min(10, max(4, (w - 2) // c))
        side = w - self.cols * c - 2
        self.preview = side >= 4 * c + 2
        if self.preview:
            self.x0 = 1 + max(0, (side - (4 * c + 2)) // 2)
        else:
            self.x0 = 1 + max(0, side // 2)
        self.y0 = h - self.rows * c
        self.colors = dict(zip(TETROMINOES, BLOCK_SCHEMES[self.p["colors"]], strict=False))

    def reset(self) -> None:
        self.board: list[list] = [[None] * self.cols for _ in range(self.rows)]
        self.flash: list[int] = []
        self.flash_t = 0
        self.over = 0
        self.lines = 0
        self.next = self.rng.choice(list(TETROMINOES))
        self._spawn()

    def _fits(self, cells: list, px: int, py: int) -> bool:
        for x, y in cells:
            cx, cy = px + x, py + y
            if not 0 <= cx < self.cols or cy >= self.rows:
                return False
            if cy >= 0 and self.board[cy][cx] is not None:
                return False
        return True

    def _score(self, cells: list, px: int, py: int) -> float:
        b = [row[:] for row in self.board]
        for x, y in cells:
            if py + y < 0:
                return -1e9
            b[py + y][px + x] = 1
        full = [all(c is not None for c in row) for row in b]
        lines = sum(full)
        b = [[None] * self.cols for _ in range(lines)] + [row for row, f in zip(b, full, strict=False) if not f]
        heights, holes = [], 0
        for x in range(self.cols):
            hh, seen = 0, False
            for y in range(self.rows):
                if b[y][x] is not None:
                    if not seen:
                        hh, seen = self.rows - y, True
                elif seen:
                    holes += 1
            heights.append(hh)
        bump = sum(abs(heights[i] - heights[i + 1]) for i in range(self.cols - 1))
        return lines * 0.76 - sum(heights) * 0.51 - holes * 3.6 - bump * 0.18 + self.rng.random() * 0.05

    def _spawn(self) -> None:
        kind, self.next = self.next, self.rng.choice(list(TETROMINOES))
        best = None
        for rot in ROTS[kind]:
            wd = max(c[0] for c in rot) + 1
            for px in range(self.cols - wd + 1):
                py = -2
                if not self._fits(rot, px, py):
                    continue
                while self._fits(rot, px, py + 1):
                    py += 1
                s = self._score(rot, px, py)
                if best is None or s > best[0]:
                    best = (s, rot, px)
        self.kind = kind
        if best is None or best[0] < -1e8:
            self.over = 1
            best = (0, ROTS[kind][0], self.cols // 2 - 1)
        _, self.cells, self.target = best
        wd = max(c[0] for c in self.cells) + 1
        self.px = max(0, min(self.cols - wd, self.cols // 2 - wd // 2))
        self.py = -max(c[1] for c in self.cells) - 1

    def step(self) -> None:
        if self.over:
            self.over += 1
            r = self.rows - self.over + 1
            if 0 <= r < self.rows:
                self.board[r] = [(70, 70, 90)] * self.cols
            if self.over > self.rows + 6:
                self.reset()
            return
        if self.flash:
            self.flash_t += 1
            if self.flash_t > 5:
                keep = [row for y, row in enumerate(self.board) if y not in self.flash]
                self.board = [[None] * self.cols for _ in range(len(self.flash))] + keep
                self.lines += len(self.flash)
                self.flash = []
                self._spawn()
            return
        if self.px != self.target:
            d = 1 if self.target > self.px else -1
            if self._fits(self.cells, self.px + d, self.py):
                self.px += d
        if self._fits(self.cells, self.px, self.py + 1):
            self.py += 1
        else:
            col = self.colors[self.kind]
            for x, y in self.cells:
                if self.py + y >= 0:
                    self.board[self.py + y][self.px + x] = col
            full = [y for y, row in enumerate(self.board) if all(c is not None for c in row)]
            if full:
                self.flash, self.flash_t = full, 0
            else:
                self._spawn()

    def render(self, t: float) -> Canvas:
        self.advance(t)
        w, h, c = self.w, self.h, self.c
        cv = Canvas(w, h)
        x0, y0 = self.x0, self.y0
        wall = (30, 45, 110)
        cv.fill_rect(x0 - 1, 0, 1, h, wall)
        cv.fill_rect(x0 + self.cols * c, 0, 1, h, wall)
        for y, row in enumerate(self.board):
            lit = y in self.flash and self.flash_t % 2 == 0
            for x, col in enumerate(row):
                if col is not None:
                    _bevel(cv, x0 + x * c, y0 + y * c, c, WHITE if lit else col)
        if not self.flash and not self.over:
            col = self.colors[self.kind]
            for x, y in self.cells:
                if self.py + y >= 0:
                    _bevel(cv, x0 + (self.px + x) * c, y0 + (self.py + y) * c, c, col)
        if self.preview:
            px = x0 + self.cols * c + 2
            room = w - px
            cells = ROTS[self.next][0]
            wd = max(q[0] for q in cells) + 1
            nx = px + (room - wd * c) // 2
            for x, y in cells:
                _bevel(cv, nx + x * c, 1 + y * c, c, self.colors[self.next])
            txt = str(self.lines % 1000)
            tw = _digits_width(txt, FONT35, 1)
            if tw <= room and h >= 3 * c + 9:
                _digits(cv, txt, px + (room - tw) // 2, h - 6, (90, 90, 120), FONT35, 1)
        return cv


BUG = [
    ".a...a.",
    "..###..",
    ".#w#w#.",
    "#######",
    ".#####.",
]
BUG_LEGS = ["#.#.#.#", ".#.#.#."]
# The chomper (facing right): open, half open and shut jaws, then two steps of feet.
CHOMP = [
    [
        "...hhhhh....",
        ".hh#####h...",
        "h###wwk###..",
        "####wwk####.",
        "#####tmtmtm.",
        "#####mmmmmm.",
        "#####mmmmmm.",
        "#####mtmtmt.",
        ".d#########.",
        "...ddddddd..",
    ],
    [
        "...hhhhh....",
        ".hh#####h...",
        "h###wwk###..",
        "####wwk####.",
        "#####tmtmtm.",
        "#####mmmmmm.",
        "#####mtmtmt.",
        "###########.",
        ".d#########.",
        "...ddddddd..",
    ],
    [
        "...hhhhh....",
        ".hh#####h...",
        "h###wwk###..",
        "####wwk####.",
        "###########.",
        "#####tttttt.",
        "###########.",
        "###########.",
        ".d#########.",
        "...ddddddd..",
    ],
]
CHOMP_FEET = ["..ff....ff..", "....ff.ff..."]


@register
class Chomper(Effect):
    id = "chomper"
    name = "Chomper chase"
    category = "retro"
    icon = "mdi:emoticon-excited-outline"
    description = "A toothy chomper munches a row of dots, eats the big one and turns the tables on two bugs."
    params = [
        Param("color", "Chomper", "color", "lime"),
        Param("dots", "Dots", "color", "gold"),
        Param("maze", "Walls", "color", "indigo"),
    ]
    fps = 12.0
    loop_seconds = 6.0
    UA = 0.44  # the big dot is eaten here
    UE = 0.9  # the chomper has left the screen

    def setup(self) -> None:
        w, h = self.w, self.h
        self.s = s = max(1, min(w, h) // 32)
        self.r = 5.5 * s
        self.cy = (h - 1) / 2
        self.col = solid(self.p["color"], (150, 255, 0))
        self.dot = solid(self.p["dots"], GOLD)
        self.wall = solid(self.p["maze"], (80, 20, 255))
        self.walls = h >= 2 * self.r + 6 * s
        self.power_x = w - 4 * s - 0.5
        self.dots = [x + 0.5 * (s - 1) for x in range(2 * s, int(self.power_x) - 3 * s, 4 * s)]
        self.x_start = -self.r - 2
        self.x_end = -self.r - 2 - 18 * s
        self.bw = 7 * s
        self.gaps = [self.r + 2 * s + self.bw / 2, self.r + 5 * s + 1.5 * self.bw]
        vc = (self.power_x - self.x_end) / (self.UE - self.UA)
        self.vc = vc
        self.vb = 0.12 * vc
        # When does the chomper catch each bug in the second half?
        self.catch = [self.UA + (g - self.bw * 0.2) / (vc - self.vb) for g in self.gaps]

    def chomper_x(self, u: float) -> tuple[float, int]:
        if u < self.UA:
            return self.x_start + (self.power_x - self.x_start) * u / self.UA, 1
        return self.power_x - self.vc * (u - self.UA), -1

    def draw_chomper(self, cv: Canvas, cx: float, face: int, mouth: float, u: float) -> None:
        s = self.s
        rows = CHOMP[0 if mouth > 0.66 else 1 if mouth > 0.33 else 2]
        rows = rows + [CHOMP_FEET[int(u * 48) % 2]]
        if face < 0:
            rows = _flip(rows)
        col = self.col
        cols = {
            "#": col,
            "h": lerp(col, WHITE, 0.4),
            "d": scale(col, 0.55),
            "w": WHITE,
            "k": (0, 0, 0),
            "m": (120, 0, 30),
            "t": WHITE,
            "f": (255, 140, 0),
        }
        cv.sprite(rows, cols, round(cx - 6 * s), round(self.cy - 5 * s), s)

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h)
        u = (t / self.loop_seconds) % 1.0
        s, r, cy = self.s, self.r, self.cy
        if self.walls:
            for yy in (int(cy - r - 2.5 * s), int(cy + r + 2.5 * s)):
                cv.fill_rect(0, yy, w, s, self.wall)
                cv.fill_rect(0, yy + (-s if yy < cy else s), w, s, scale(self.wall, 0.3))
        cx, face = self.chomper_x(u)
        # Dots: eaten as the chomper passes in the first half, back again at the end.
        if u < self.UA or u > self.UE:
            k = 1.0 if u < self.UA else _smooth((u - self.UE) / (1 - self.UE))
            for x in self.dots:
                if u > self.UE or x > cx + 0.3 * r:
                    cv.fill_rect(round(x - (s - 1) / 2), round(cy - (s - 1) / 2), s, s, scale(self.dot, k))
            pk = (0.6 + 0.4 * math.sin(TAU * 12 * u)) * k
            _soft(cv, self.power_x, cy, 3.2 * s, self.dot, 0.9 * pk)
            cv.disc(self.power_x, cy, 1.3 * s, lerp(scale(self.dot, k), WHITE, 0.4 * k))
        # Bugs: chase in the first half, scared and caught in the second.
        legs = int(u * 48) % 2
        for k, g in enumerate(self.gaps):
            scared = u >= self.UA
            if not scared:
                bx = cx - g
                body = (200, 60, 255) if k == 0 else (255, 120, 0)
            else:
                if u >= self.catch[k]:
                    a = u - self.catch[k]
                    if a < 0.05:
                        bx = self.power_x - g - self.vb * (self.catch[k] - self.UA)
                        _soft(cv, bx, cy, (2 + 60 * a) * s, (255, 255, 255), 1 - a / 0.05)
                    continue
                bx = self.power_x - g - self.vb * (u - self.UA)
                blink = u > self.catch[k] - 0.08 and int(u * 60) % 2
                body = (255, 255, 255) if blink else (40, 60, 255)
            sprite = BUG + [BUG_LEGS[legs]]
            cols = {"#": body, "a": lerp(body, WHITE, 0.4), "w": (255, 200, 200) if scared else (255, 255, 255)}
            jitter = (s if int(u * 90) % 2 else 0) if scared else 0
            cv.sprite(sprite, cols, round(bx - self.bw / 2) + jitter, round(cy - 3 * s), s)
        if -2 * r < cx < w + 2 * r:
            mouth = 0.5 + 0.5 * math.sin(TAU * 18 * u)
            self.draw_chomper(cv, cx, face, mouth, u)
        if self.UA <= u < self.UA + 0.04:
            _soft(cv, self.power_x, cy, 8 * s, self.dot, 1 - (u - self.UA) / 0.04)
        return cv


ALIENS = [
    ([".###.", "#.#.#", "#####", "#...#"], [".###.", "#.#.#", "#####", ".#.#."]),
    (["#...#", ".###.", "##.##", ".#.#."], ["#...#", ".###.", "##.##", "#...#"]),
    (["..#..", ".###.", "#.#.#", "#...#"], ["..#..", ".###.", "#.#.#", ".#.#."]),
]
CANNON = ["..#..", ".###.", "#####"]
BOOM = ["#.#.#", ".#.#.", "#.#.#", ".#.#."]


@register
class Invaders(Effect):
    id = "invaders"
    name = "Alien march"
    category = "retro"
    icon = "mdi:space-invaders"
    description = "Rows of little aliens march side to side while a cannon picks them off; they warp back in."
    params = [Param("colors", "Aliens", "palette", "neon"), Param("cannon", "Cannon", "color", "green")]
    fps = 12.0
    loop_seconds = 8.0
    RESPAWN = 2.6

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.s = s = max(1, min(w, h) // 32)
        self.aw, self.ah = 5 * s, 4 * s
        self.px, self.py = 7 * s, 6 * s
        self.cols = max(2, min(8, (w - 2 * s) // self.px))
        self.rows = max(1, min(3, (h - 9 * s) // self.py))
        gw = self.cols * self.px - 2 * s
        self.travel = max(0, w - gw - 2 * s)
        self.x0, self.y0 = s, 2 * s if h >= 24 else s
        pal = palette(self.p["colors"])
        self.row_colors = [palette_color(pal, r / max(1, self.rows), wrap=True) for r in range(self.rows)]
        self.cannon = solid(self.p["cannon"], GREEN)
        self.cy = h - 4 * s
        L = self.loop_seconds
        k = min(4, self.cols)
        targets = rng.sample(range(self.cols), k)
        self.shots = []
        vb = h * 1.4
        ty = self.y0 + (self.rows - 1) * self.py + self.ah
        flight = (self.cy - ty) / vb
        for i, col in enumerate(targets):
            fire = (i + 0.35) * L / k
            hit = fire + flight
            ax = self.x0 + col * self.px + self.march(hit) + self.aw // 2
            self.shots.append((fire, hit, col, ax))
        self.vb = vb
        self.stars = [(rng.randrange(w), rng.randrange(max(1, h - 5 * s)), rng.random(), rng.choice((1, 2))) for _ in range(w * h // 90)]

    def march(self, t: float) -> int:
        return round(self.travel * _tri(t / (self.loop_seconds / 2)))

    def cannon_x(self, tt: float) -> float:
        """The cannon glides to under the next target and waits there to fire."""
        L = self.loop_seconds
        for i, (fire, _hit, _c, ax) in enumerate(self.shots):
            pf, _ph, _pc, pax = self.shots[i - 1]
            leave = pf + 0.25 - (L if i == 0 else 0)
            for start in (leave, leave + L):
                if start <= tt <= fire + (L if start > leave else 0):
                    arrive = fire + (L if start > leave else 0) - 0.3
                    return pax + (ax - pax) * _smooth((tt - start) / max(0.05, arrive - start))
        return self.shots[0][3]

    def render(self, t: float) -> Canvas:
        w, h, s = self.w, self.h, self.s
        L = self.loop_seconds
        tt = t % L
        cv = Canvas(w, h)
        for x, y, ph, n in self.stars:
            v = int(14 + 22 * (0.5 + 0.5 * math.sin(TAU * (n * tt / L + ph))))
            cv.set(x, y, (v, v, v + 10))
        cv.fill_rect(0, h - s, w, s, scale(self.cannon, 0.35))
        off = self.march(tt)
        frame = int(tt * 4) % 2
        bottom = self.rows - 1
        for r in range(self.rows):
            sprite = ALIENS[r % 3][frame]
            colr = self.row_colors[r]
            for c in range(self.cols):
                x = self.x0 + c * self.px + off
                y = self.y0 + r * self.py
                col = colr
                if r == bottom:
                    state = None
                    for _fire, hit, tc, _ax in self.shots:
                        if tc == c:
                            a = (tt - hit) % L
                            if a < 0.3:
                                state = ("boom", a)
                            elif a < self.RESPAWN:
                                state = ("gone", a)
                            elif a < self.RESPAWN + 0.4:
                                state = ("warp", a - self.RESPAWN)
                    if state is not None:
                        if state[0] == "boom":
                            cv.sprite(BOOM, {"#": lerp((255, 255, 120), (255, 80, 0), state[1] / 0.3)}, x, y, s)
                            continue
                        if state[0] == "gone":
                            continue
                        col = WHITE if int(state[1] * 20) % 2 == 0 else scale(colr, state[1] / 0.4)
                cv.sprite(sprite, {"#": col}, x, y, s)
        for fire, hit, _c, ax in self.shots:
            a = (tt - fire) % L
            if a < hit - fire:
                by = self.cy - 1 - a * self.vb
                cv.fill_rect(int(ax), int(by), s, 2 * s, (255, 255, 200))
                _soft(cv, ax, by, 1.8 * s, (255, 255, 120), 0.35)
        cx = self.cannon_x(tt)
        cv.sprite(CANNON, {"#": self.cannon}, round(cx - 2 * s), self.cy, s)
        for fire, _hit, _c, ax in self.shots:
            a = (tt - fire) % L
            if a < 0.12:
                _soft(cv, ax, self.cy - 0.5, 2.5 * s, (255, 255, 200), 0.8 * (1 - a / 0.12))
        return cv


@register
class Bounce(Effect):
    id = "bounce"
    name = "Bouncing balls"
    category = "retro"
    icon = "mdi:basketball"
    description = "Glowing balls bounce around the box under gravity, leaving light trails."
    params = [
        Param("colors", "Colours", "palette", "party"),
        Param("balls", "Balls", "int", 5, 1, 8),
        Param("trails", "Trails", "bool", True),
    ]
    fps = 15.0
    loop_seconds = 6.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.u = u = _unit(w, h)
        self.r = max(0.8, 1.5 * u)
        pal = palette(self.p["colors"])
        n = self.p["balls"]
        self.floor = h - 1 - self.r
        self.balls = [
            (
                rng.choice((1, 1, 2, 3)),
                rng.random(),
                rng.choice((2, 3, 4, 5)),
                rng.random(),
                rng.uniform(0.45, 0.95),
                palette_color(pal, (i + rng.uniform(0, 0.5)) / n),
            )
            for i in range(n)
        ]

    def pos(self, b: tuple, t: float) -> tuple[float, float, float]:
        nx, px, ny, py, ap, _c = b
        r = self.r
        L = self.loop_seconds
        x = r + (self.w - 1 - 2 * r) * _tri(nx * t / L + px)
        ph = (t / L * ny + py) % 1.0
        y = self.floor - 4 * ap * (self.floor - r) * ph * (1 - ph)
        return x, y, ph

    def render(self, t: float) -> Canvas:
        cv = Canvas(self.w, self.h)
        r = self.r
        if self.p["trails"]:
            for b in self.balls:
                for k in range(8, 0, -1):
                    x, y, _ = self.pos(b, t - k * 0.03)
                    cv.plot_aa(x, y, b[5], 0.5 * (1 - k / 9))
        for b in self.balls:
            x, y, ph = self.pos(b, t)
            c = b[5]
            _soft(cv, x, y, r * 2.6, c, 0.35)
            if ph < 0.04 or ph > 0.96:
                for yy in range(int(y - r * 0.6 + 0.5), int(y + r + 0.5) + 1):
                    for xx in range(int(x - r * 1.3 + 0.5), int(x + r * 1.3 + 0.5) + 1):
                        cv.set(xx, yy, c)
            else:
                cv.disc(x, y, r, c)
            cv.plot_aa(x - r * 0.35, y - r * 0.35, WHITE, 0.8)
        return cv


# ===================================================================== FUN
FISH = [
    # (rows facing right, body, stripe)
    (["#.###.", "####e#", "#.###."], (255, 215, 0), (255, 255, 160)),
    (["...##...", "#.#s###.", "###s##e#", "#.#s###.", "...##..."], (255, 100, 0), (255, 255, 255)),
    (["..#....", "..##...", "#.#s##.", "###s#e#", "#.#s##.", "..##...", "..#...."], (0, 170, 255), (255, 230, 60)),
    (["#.###.", "####e#", "#.###."], (255, 70, 160), (255, 200, 230)),
    (["...##...", "#.#s###.", "###s##e#", "#.#s###.", "...##..."], (120, 255, 80), (0, 120, 60)),
]


@register
class Aquarium(Effect):
    id = "aquarium"
    name = "Aquarium"
    category = "fun"
    icon = "mdi:fishbowl-outline"
    description = "Little fish swim past swaying seaweed while bubbles rise through rays of light."
    params = [Param("fish", "Fish", "int", 4, 1, 5), Param("rays", "Light rays", "bool", True)]
    fps = 10.0
    loop_seconds = 8.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.s = s = max(1, min(w, h) // 32)
        self.sand = max(2, h // 10)
        floor = h - self.sand
        bg = _vgrad(w, h, (0, 45, 90), (0, 10, 40))
        cv = Canvas.from_bytes(w, h, bg)
        for y in range(floor, h):
            for x in range(w):
                k = _h(x, y, 7)
                c = (150, 115, 60) if k < 0.7 else (110, 80, 40) if k < 0.9 else (200, 170, 110)
                cv.set(x, y, scale(c, 0.85 - 0.25 * (y - floor) / max(1, self.sand)))
        # A rock and its bubbler.
        rx = int(w * 0.72)
        cv.disc(rx, floor, max(2.0, 2.6 * s), (70, 70, 85))
        cv.disc(rx - 0.8 * s, floor - 1.0 * s, max(1.0, 1.1 * s), (100, 100, 115))
        self.base = bytes(cv.buf)
        self.bubbler = rx
        self.floor = floor
        n = self.p["fish"]
        L = self.loop_seconds
        self.fish = []
        for i in range(n):
            rows, body, stripe = FISH[i % len(FISH)]
            fw = len(rows[0]) * s
            fh = len(rows) * s
            d = 1 if i % 2 == 0 else -1
            laps = 1 if i % 3 else 2
            band = (floor - fh - 3) / max(1, n)
            y = 2 + band * i + rng.uniform(0, max(0.0, band - fh * 0.5))
            self.fish.append((rows, body, stripe, fw, fh, d, laps, rng.random(), y, rng.random() * TAU))
        self.weeds = []
        for k in range(max(2, w // 10)):
            x = int((k + 0.3 + rng.uniform(-0.2, 0.2)) * w / max(2, w // 10))
            hgt = int(rng.uniform(0.3, 0.6) * floor)
            self.weeds.append((x, hgt, rng.random() * TAU))
        self.bubbles = []
        for k in range(max(4, w // 5)):
            from_rock = k % 2 == 0
            x = self.bubbler + rng.uniform(-1, 1) if from_rock else rng.uniform(1, w - 2)
            self.bubbles.append((x, rng.choice((1, 2)), rng.random(), rng.random() * TAU, 1 if rng.random() < 0.7 else 2))
        self.L = L

    def render(self, t: float) -> Canvas:
        w, h, s, L = self.w, self.h, self.s, self.L
        cv = Canvas.from_bytes(w, h, self.base)
        f = t / L
        if self.p["rays"]:
            buf = cv.buf
            ph = TAU * 2 * f
            top = int(self.floor * 0.85)
            for y in range(top):
                fall = 1 - y / top
                i = y * w * 3
                for x in range(w):
                    v = math.sin(x * 0.42 + y * 0.22 - ph)
                    if v > 0.55:
                        k = (v - 0.55) * 2.2 * fall
                        buf[i + 1] = min(255, buf[i + 1] + int(60 * k))
                        buf[i + 2] = min(255, buf[i + 2] + int(70 * k))
                    i += 3
        for x0, hgt, ph in self.weeds:
            for j in range(hgt):
                sway = 1.6 * s * math.sin(TAU * f + j * 0.35 + ph) * (j / max(1, hgt))
                c = (20, 170, 60) if (j // 2) % 2 else (40, 220, 90)
                cv.fill_rect(int(x0 + sway), self.floor - 1 - j, s, 1, scale(c, 0.6 + 0.4 * j / max(1, hgt)))
        for rows, body, stripe, fw, fh, d, laps, x0, y, ph in self.fish:
            track = w + 2 * fw + 4
            pos = (x0 * track + d * laps * track * f) % track - fw - 2
            yy = round(y + 1.2 * s * math.sin(TAU * 2 * f + ph))
            spr = rows if d > 0 else _flip(rows)
            cv.sprite(spr, {"#": body, "s": stripe, "e": (0, 0, 0)}, round(pos), yy, s)
        for x, k, ph, wph, size in self.bubbles:
            p = (k * f + ph) % 1.0
            y = self.floor - 1 - p * (self.floor + 2)
            bx = x + 0.8 * math.sin(TAU * 3 * f + wph)
            c = (150, 220, 255)
            if size == 1 or s == 1:
                cv.plot_aa(bx, y, c, 0.9)
            else:
                cv.circle(bx, y, s, c)
        return cv


@register
class Loading(Effect):
    id = "loading"
    name = "Loading"
    category = "fun"
    icon = "mdi:loading"
    description = "A glowing comet spinner with a progress bar that fills, flashes and starts again."
    params = [
        Param("colors", "Colours", "palette", "cool"),
        Param("style", "Spinner", "choice", "comet", options=["comet", "dots"]),
        Param("bar", "Progress bar", "bool", True),
    ]
    fps = 15.0
    loop_seconds = 4.0

    def setup(self) -> None:
        w, h = self.w, self.h
        self.pal = palette(self.p["colors"])
        self.u = u = _unit(w, h)
        self.bar = self.p["bar"] and h >= 20
        bar_h = max(2, round(2 * u))
        space = bar_h + round(4 * u) if self.bar else 0
        area = h - space
        self.cx, self.cy = (w - 1) / 2, (area - 1) / 2 + (0.5 if self.bar else 0)
        self.R = max(2.5, min(w, area) * 0.34)
        self.bar_h = bar_h
        self.bar_y = h - bar_h - round(2 * u)
        self.bar_x0 = round(w * 0.15)
        self.bar_x1 = w - 1 - round(w * 0.15)

    def head(self, t: float) -> float:
        f = 2 * t / self.loop_seconds
        return TAU * (f + 0.08 * math.sin(TAU * f))

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h)
        hd = self.head(t)
        R, cx, cy = self.R, self.cx, self.cy
        if self.p["style"] == "dots":
            n = 8
            for k in range(n):
                a = TAU * k / n
                behind = ((hd - a) % TAU) / TAU
                v = max(0.12, (1 - behind) ** 2.2)
                c = palette_color(self.pal, behind * 0.7, wrap=False)
                x, y = cx + R * math.cos(a - math.pi / 2), cy + R * math.sin(a - math.pi / 2)
                _soft(cv, x, y, 1.9 * self.u, c, 1.1 * v)
                cv.plot_aa(x, y, lerp(c, WHITE, 0.4), 0.7 * v)
        else:
            n = max(24, int(TAU * R * 3))
            for k in range(n):
                a = TAU * k / n
                behind = ((hd - a) % TAU) / TAU
                x, y = cx + R * math.cos(a - math.pi / 2), cy + R * math.sin(a - math.pi / 2)
                if behind < 0.75:
                    v = (1 - behind / 0.75) ** 1.8
                    c = palette_color(self.pal, behind * 0.9, wrap=False)
                    cv.plot_aa(x, y, c, 0.75 * v + 0.06)
                else:
                    cv.plot_aa(x, y, (60, 60, 90), 0.12)
            hx, hy = cx + R * math.cos(hd - math.pi / 2), cy + R * math.sin(hd - math.pi / 2)
            _soft(cv, hx, hy, 2.4 * self.u, lerp(self.pal[0], WHITE, 0.5), 0.9)
        if self.bar:
            f = (t / self.loop_seconds) % 1.0
            x0, x1, y, bh = self.bar_x0, self.bar_x1, self.bar_y, self.bar_h
            length = x1 - x0 + 1
            cv.fill_rect(x0, y, length, bh, (25, 25, 40))
            p = _smooth(min(1.0, f / 0.85))
            fill = int(round(length * p))
            flash = f > 0.85 and int((f - 0.85) * 40) % 2 == 0
            for x in range(fill):
                c = palette_color(self.pal, 0.8 * x / length, wrap=False)
                sh = math.exp(-(((x - fill + 3) / 2.5) ** 2))
                c = lerp(c, WHITE, 0.6 if flash else 0.5 * sh)
                cv.fill_rect(x0 + x, y, 1, bh, c)
        return cv


def _cube() -> tuple[list, list]:
    v = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    e = [(i, j) for i in range(8) for j in range(i + 1, 8) if sum(a != b for a, b in zip(v[i], v[j], strict=False)) == 1]
    return v, e


def _octa() -> tuple[list, list]:
    k = 1.35
    v = [(k, 0, 0), (-k, 0, 0), (0, k, 0), (0, -k, 0), (0, 0, k), (0, 0, -k)]
    e = [(i, j) for i in range(6) for j in range(i + 1, 6) if i // 2 != j // 2]
    return v, e


def _tess() -> tuple[list, list]:
    v = [(x, y, z, q) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1) for q in (-1, 1)]
    e = [(i, j) for i in range(16) for j in range(i + 1, 16) if sum(a != b for a, b in zip(v[i], v[j], strict=False)) == 1]
    return v, e


@register
class Cube(Effect):
    id = "cube"
    name = "Wireframe cube"
    category = "fun"
    icon = "mdi:cube-outline"
    description = "A glowing wireframe shape turns in 3D: cube, octahedron or a four-dimensional tesseract."
    params = [
        Param("colors", "Colours", "palette", "neon"),
        Param("shape", "Shape", "choice", "cube", options=["cube", "octahedron", "tesseract"]),
    ]
    fps = 15.0
    loop_seconds = 8.0

    def setup(self) -> None:
        shape = self.p["shape"]
        self.verts, self.edges = _tess() if shape == "tesseract" else _octa() if shape == "octahedron" else _cube()
        self.four = shape == "tesseract"
        self.pal = palette(self.p["colors"])
        self.size = min(self.w, self.h) * (0.24 if self.four else 0.27)
        self.u = _unit(self.w, self.h)

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h)
        f = t / self.loop_seconds
        ay, ax = TAU * f, TAU * f * 2
        tilt = 0.45
        cy_, sy_ = math.cos(ay), math.sin(ay)
        cx_, sx_ = math.cos(ax * 0.5 + tilt), math.sin(ax * 0.5 + tilt)
        cw, sw = math.cos(TAU * f), math.sin(TAU * f)
        pts = []
        for v in self.verts:
            if self.four:
                x, y, z, q = v
                x, q = x * cw - q * sw, x * sw + q * cw
                k = 1.0 / (2.6 - q * 0.9)
                x, y, z = x * k * 2.0, y * k * 2.0, z * k * 2.0
            else:
                x, y, z = v
            x, z = x * cy_ + z * sy_, -x * sy_ + z * cy_
            y, z = y * cx_ - z * sx_, y * sx_ + z * cx_
            p = 3.6 / (3.6 + z)
            pts.append(((w - 1) / 2 + x * self.size * p, (h - 1) / 2 + y * self.size * p, z))
        n = len(self.edges)
        for k, (i, j) in enumerate(self.edges):
            (x0, y0, z0), (x1, y1, z1) = pts[i], pts[j]
            depth = 0.5 - (z0 + z1) / 5.2
            c = palette_color(self.pal, k / n + f)
            cv.line_aa(x0, y0, x1, y1, c, 0.55 + 0.75 * max(0.0, min(1.0, depth)))
        for x, y, z in pts:
            cv.plot_aa(x, y, WHITE, 0.45 + 0.35 * max(0.0, -z))
        return cv


@register
class Eyes(Effect):
    id = "eyes"
    name = "Googly eyes"
    category = "fun"
    icon = "mdi:eye-outline"
    description = "A pair of big cartoon eyes look around the room and blink now and then."
    params = [Param("color", "Iris", "color", "sky")]
    fps = 12.0
    loop_seconds = 8.0
    # (time, gaze x, gaze y): held, then a quick glance to the next.
    GAZE = [(0.0, 0.0, 0.0), (1.1, -1.0, 0.0), (2.2, 1.0, 0.1), (3.4, 0.7, -0.8), (4.6, -0.6, 0.6), (5.6, 0.0, 0.9), (6.8, 0.0, 0.0)]
    BLINKS = (3.0, 6.3, 6.7)

    def setup(self) -> None:
        w, h = self.w, self.h
        self.iris = solid(self.p["color"], (40, 150, 255))
        self.rx = min(w * 0.205, h * 0.34)
        self.ry = min(h * 0.42, self.rx * 1.3)
        self.cs = [((w - 1) * 0.27, (h - 1) / 2), ((w - 1) * 0.73, (h - 1) / 2)]

    def gaze(self, t: float) -> tuple[float, float]:
        tt = t % self.loop_seconds
        g = self.GAZE
        for k in range(len(g)):
            t0, x0, y0 = g[k]
            t1, x1, y1 = g[(k + 1) % len(g)] if k + 1 < len(g) else (self.loop_seconds, g[0][1], g[0][2])
            if t0 <= tt < t1:
                a = _smooth((tt - (t1 - 0.25)) / 0.25)
                return x0 + (x1 - x0) * a, y0 + (y1 - y0) * a
        return g[0][1], g[0][2]

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h)
        tt = t % self.loop_seconds
        lid = 0.0
        for b in self.BLINKS:
            a = (tt - b) / 0.24
            if 0 <= a < 1:
                lid = max(lid, 1 - abs(a * 2 - 1))
        gx, gy = self.gaze(t)
        rx, ry = self.rx, self.ry
        ri = rx * 0.58
        rp = ri * 0.42
        iris = lerp(self.iris, WHITE, 0.15)
        iris_dark = scale(self.iris, 0.5)
        white, rim = (225, 225, 238), (110, 110, 145)
        top_lid = -1 + 2.05 * lid * 0.55
        bot_lid = 1 - 2.05 * lid * 0.45
        for cx, cy in self.cs:
            ix, iy = cx + gx * rx * 0.42, cy + gy * ry * 0.4
            for y in range(max(0, int(cy - ry - 1)), min(h, int(cy + ry + 2))):
                ny = (y - cy) / ry
                if ny < top_lid or ny > bot_lid:
                    continue
                for x in range(max(0, int(cx - rx - 1)), min(w, int(cx + rx + 2))):
                    nx = (x - cx) / rx
                    q = nx * nx + ny * ny
                    if q > 1.0:
                        continue
                    edge = min(1.0, (1 - math.sqrt(q)) * min(rx, ry) * 1.3)
                    c = lerp(white, rim, max(0.0, q - 0.5) * 1.7)
                    d = math.hypot(x - ix, y - iy)
                    if d < rp:
                        c = (0, 0, 0)
                    elif d < ri:
                        c = lerp(iris, iris_dark, ((d - rp) / (ri - rp)) ** 2.5)
                    if ny - top_lid < 0.12 or bot_lid - ny < 0.12:
                        if lid > 0:
                            c = (60, 30, 40)
                    cv.blend(x, y, c, edge)
            if lid < 0.5:
                cv.set(round(ix - ri * 0.4), round(iy - ri * 0.45), WHITE)
        return cv


SMILEY_BASE = ["..YYYY..", ".YYYYYY.", "YYYYYYYY", "YYYYYYYY", "YYYYYYYY", "YYYYYYYY", ".YYYYYY.", "..YYYY.."]
# Features drawn over the round face: (row, column, char).
SMILEYS = {
    "happy": "2,2k 3,2k 2,5k 3,5k 5,1k 5,6k 6,2k 6,3k 6,4k 6,5k",
    "wink": "2,2k 3,2k 3,4k 3,5k 3,6k 5,1k 5,6k 6,2k 6,3k 6,4k 6,5k",
    "love": "2,1r 2,3r 3,2r 2,4r 2,6r 3,5r 5,1k 5,6k 6,2k 6,3k 6,4k 6,5k",
    "laugh": "2,2k 3,1k 2,5k 3,6k 5,1k 5,2k 5,3k 5,4k 5,5k 5,6k 6,2w 6,3r 6,4r 6,5w",
    "cool": "2,0g 2,1g 2,2g 2,3g 2,4g 2,5g 2,6g 2,7g 3,1g 3,2g 3,5g 3,6g 5,5k 6,3k 6,4k",
    "wow": "2,2k 3,2k 2,5k 3,5k 5,3k 5,4k 6,3k 6,4k",
    "blush": "2,2k 3,2k 2,5k 3,5k 4,1p 4,6p 5,2k 5,5k 6,3k 6,4k",
}


def _smiley_rows(kind: str) -> list[str]:
    rows = [list(r) for r in SMILEY_BASE]
    for y, r in enumerate(rows):
        for x, ch in enumerate(r):
            if ch == "Y" and (x + y >= 10 or (y == 7) or (x == 7)):
                rows[y][x] = "O"
    rows[1][2] = "h"
    for item in SMILEYS[kind].split():
        pos, ch = item[:-1], item[-1]
        y, x = (int(v) for v in pos.split(","))
        rows[y][x] = ch
    return ["".join(r) for r in rows]


SMILEY_COLORS = {
    "Y": (255, 210, 0),
    "O": (230, 140, 0),
    "h": (255, 250, 170),
    "k": (60, 25, 0),
    "r": (255, 20, 60),
    "w": (255, 255, 255),
    "g": (20, 20, 40),
    "p": (255, 90, 120),
}


@register
class Smileys(Effect):
    id = "smileys"
    name = "Smiley rain"
    category = "fun"
    icon = "mdi:emoticon-cool-outline"
    description = "Happy faces tumble down the screen: winking, laughing, in love and very cool."
    params = [Param("amount", "Amount", "int", 4, 1, 8)]
    fps = 10.0
    loop_seconds = 6.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.s = s = max(1, min(w, h) // 32)
        kinds = list(SMILEYS)
        self.sprites = {k: _smiley_rows(k) for k in kinds}
        n = max(2, round(self.p["amount"] * w * h / 1024 * 0.9 / (s * s)))
        self.span = h + 9 * s
        cols = max(1, (w - 8 * s) // max(1, 6 * s))
        self.items = []
        for i in range(n):
            x = (i % (cols + 1)) * (w - 8 * s) / max(1, cols) + rng.uniform(-1, 1) * s
            self.items.append((x, (i * 0.37 + rng.uniform(0, 0.2)) * self.span, rng.choice((1, 1, 2)), rng.random() * TAU, kinds[i % len(kinds)]))
        self.items.sort(key=lambda it: it[2])

    def render(self, t: float) -> Canvas:
        cv = Canvas(self.w, self.h)
        f = t / self.loop_seconds
        s = self.s
        for x, y0, k, ph, kind in self.items:
            y = (y0 + k * f * self.span) % self.span - 9 * s
            xx = x + 1.2 * s * math.sin(TAU * 2 * f + ph)
            cv.sprite(self.sprites[kind], SMILEY_COLORS, round(xx), round(y), s)
        return cv


# ================================================================ SEASONAL
def _snowflakes(rng, w: int, h: int, count: int, speeds: tuple = (1, 1, 2)) -> list:
    return [(rng.uniform(0, w), rng.uniform(0, h + 2), rng.choice(speeds), rng.random() * TAU, rng.uniform(0.5, 1.0)) for _ in range(count)]


def _draw_snow(cv: Canvas, flakes: list, f: float, sky: bytes | None = None, size: int = 1) -> None:
    """Periodic snowfall (f = t / loop). With `sky`, flakes only show where sky[i] is set."""
    w, h = cv.w, cv.h
    span = h + 2
    for x0, y0, k, ph, b in flakes:
        y = (y0 + k * f * span) % span - 1
        x = (x0 + 1.2 * math.sin(TAU * 2 * f + ph)) % w
        xi, yi = int(x), int(y)
        if not 0 <= yi < h:
            continue
        if sky is not None and not sky[yi * w + xi]:
            continue
        v = int(255 * b)
        if size > 1:
            cv.fill_rect(xi, yi, size, size, (v, v, v))
        else:
            cv.set(xi, yi, (v, v, min(255, v + 20)))


STAR5 = ["..#..", "#####", ".###.", ".#.#."]


@register
class XmasTree(Effect):
    id = "xmas_tree"
    name = "Christmas tree"
    category = "seasonal"
    icon = "mdi:pine-tree"
    description = "A pixel Christmas tree with twinkling lights, a shining star, presents and gentle snow."
    params = [
        Param("colors", "Lights", "palette", "christmas"),
        Param("snow", "Snow", "bool", True),
        Param("gifts", "Presents", "bool", True),
    ]
    fps = 10.0
    loop_seconds = 8.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.s = s = max(1, min(w, h) // 32)
        cv = Canvas.from_bytes(w, h, _vgrad(w, h, (2, 3, 18), (12, 16, 46)))
        g = max(2, h // 12)
        ground = h - g
        for y in range(ground, h):
            cv.hline(0, w - 1, y, (200, 215, 245) if y == ground else (130, 150, 200))
        trunk_h = max(2, h // 12)
        top = 4 * s + max(1, h // 32)
        bottom = ground - trunk_h
        height = bottom - top
        half = min(w * 0.42, height * 0.5)
        cx = (w - 1) / 2
        tiers = 3 if height >= 14 else 2
        self.tree: set[int] = set()
        lights = []
        for y in range(top, bottom):
            p = (y - top) / max(1, height - 1)
            k = min(tiers - 1, int(p * tiers))
            q = p * tiers - k
            hw = max(0.6, half * p * (0.55 + 0.45 * q) + 0.6)
            for x in range(w):
                d = x - cx
                if abs(d) <= hw:
                    shade = 0.75 + 0.45 * (-d / max(1.0, hw)) * 0.5 - 0.15 * _h(x, y)
                    col = scale((10, 130, 45), shade)
                    if q > 0.85 and _h(x, y, 3) < 0.45:
                        col = (190, 215, 250)
                    cv.set(x, y, col)
                    self.tree.add(y * w + x)
                    if abs(d) < hw - 0.8 and y > top + 1:
                        lights.append((x, y))
        # Trunk.
        tw = max(2, round(half * 0.28))
        cv.fill_rect(round(cx - tw / 2 + 0.5), bottom, tw, trunk_h, (110, 55, 20))
        cv.fill_rect(round(cx - tw / 2 + 0.5), bottom, 1, trunk_h, (150, 80, 30))
        # Presents.
        if self.p["gifts"] and w >= 20:
            bs = max(3, round(4 * s))
            for gx, box, rib in ((round(cx - tw / 2 - bs - 1.5 * s), (210, 20, 40), (255, 200, 40)), (round(cx + tw / 2 + 1.5 * s), (30, 80, 230), (240, 240, 255))):
                gy = ground - bs + 1
                cv.fill_rect(gx, gy, bs, bs, box)
                cv.fill_rect(gx + bs // 2, gy, max(1, s), bs, rib)
                cv.fill_rect(gx, gy + bs // 2, bs, max(1, s), rib)
                cv.set(gx + bs // 2 - 1, gy - 1, rib)
                cv.set(gx + bs // 2 + 1, gy - 1, rib)
        self.base = bytes(cv.buf)
        # Lights spaced so they never touch.
        pal = palette(self.p["colors"])
        rng.shuffle(lights)
        taken: set = set()
        self.lights = []
        want = max(6, len(lights) // 5)
        for x, y in lights:
            if len(self.lights) >= want:
                break
            if any((x + dx, y + dy) in taken for dx in (-2, -1, 0, 1, 2) for dy in (-1, 0, 1)):
                continue
            taken.add((x, y))
            c = palette_color(pal, len(self.lights) / 4.0 % 1.0) if len(pal) > 1 else pal[0]
            self.lights.append((x, y, c, rng.choice((1, 2, 3)), rng.random()))
        self.star = (round(cx - 2.5 * s + 0.5), top - 4 * s)
        self.star_c = (cx, top - 2.5 * s)
        self.sky = bytes(0 if (i in self.tree or i >= ground * w) else 1 for i in range(w * h))
        self.flakes = _snowflakes(rng, w, h, max(6, w * h // 45)) if self.p["snow"] else []

    def render(self, t: float) -> Canvas:
        cv = Canvas.from_bytes(self.w, self.h, self.base)
        f = t / self.loop_seconds
        _draw_snow(cv, self.flakes, f, self.sky, self.s)
        for x, y, c, n, ph in self.lights:
            v = 0.5 + 0.5 * math.sin(TAU * (n * 2 * f + ph))
            col = scale(c, 0.45 + 0.55 * v)
            cv.set(x, y, lerp(col, WHITE, 0.3 * v))
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                cv.add(x + dx, y + dy, c, 0.35 * v)
        sx, sy = self.star_c
        pulse = 0.5 + 0.5 * math.sin(TAU * 2 * f)
        _soft(cv, sx, sy, 5.5 * self.s, (255, 190, 40), 0.35 + 0.35 * pulse)
        cv.sprite(STAR5, {"#": lerp((255, 200, 30), (255, 255, 210), pulse)}, self.star[0], self.star[1], self.s)
        return cv


@register
class Baubles(Effect):
    id = "baubles"
    name = "Baubles"
    category = "seasonal"
    icon = "mdi:ornament"
    description = "Shiny Christmas baubles swing gently on their strings under a pine garland."
    params = [Param("colors", "Colours", "palette", "christmas"), Param("count", "Baubles", "int", 3, 1, 6)]
    fps = 12.0
    loop_seconds = 4.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.u = _unit(w, h)
        cv = Canvas.from_bytes(w, h, _vgrad(w, h, (4, 6, 16), (14, 6, 26)))
        gh = max(3, round(h / 8))
        for x in range(w):
            depth = gh + round(1.2 * math.sin(x * 0.7) + _h(x, 1) * 1.5)
            for y in range(depth):
                k = _h(x, y, 11)
                col = (20, 120, 50) if k < 0.5 else (10, 85, 35) if k < 0.85 else (60, 170, 80)
                cv.set(x, y, col)
        self.garland = gh
        self.base = bytes(cv.buf)
        pal = palette(self.p["colors"])
        n = max(1, min(self.p["count"], max(1, w // 8)))
        rmax = min(w / (2.2 * n), h * 0.17)
        self.balls = []
        for i in range(n):
            px = (i + 0.5) * w / n + rng.uniform(-0.08, 0.08) * w / n
            r = rmax * rng.uniform(0.85, 1.0)
            length = rng.uniform(0.3, 0.62) * (h - gh - 2 * r - 2) + 1
            c = pal[i % len(pal)] if len(pal) > 1 else pal[0]
            if c == (255, 255, 255):
                c = (220, 230, 255)
            self.balls.append((px, length, r, c, rng.random() * TAU, i % 2 == 1, rng.choice((1, 2))))
        self.lights = [(rng.randrange(w), rng.randrange(max(1, gh - 1)), rng.random(), rng.choice((1, 2))) for _ in range(max(3, w // 6))]
        self.flakes = _snowflakes(rng, w, h, max(4, w * h // 90))

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas.from_bytes(w, h, self.base)
        f = t / self.loop_seconds
        _draw_snow(cv, self.flakes, f)
        for x, y, ph, n in self.lights:
            v = 0.5 + 0.5 * math.sin(TAU * (n * f + ph))
            cv.set(x, y, lerp((90, 60, 10), (255, 220, 120), v))
        top = self.garland - 1
        for px, length, r, c, ph, band, m in self.balls:
            a = 0.16 * math.sin(TAU * f + ph)
            sa, ca = math.sin(a), math.cos(a)
            bx, by = px + length * sa, top + length * ca + r
            capx, capy = px + (length - 0.5) * sa, top + (length - 0.5) * ca
            cv.line_aa(px, top, capx, capy, (160, 150, 120), 0.9)
            self.ball(cv, bx, by, r, c, band, a)
            cv.fill_rect(round(capx - 0.5 * max(1, r / 3)), round(capy - 0.5), max(2, round(r / 2)), max(1, round(r / 5)), (220, 170, 40))
            tw = 0.5 + 0.5 * math.sin(TAU * (m * f) + ph * 2)
            if tw > 0.8:
                sx, sy = bx - r * 0.42, by - r * 0.45
                k = (tw - 0.8) * 5
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cv.add(round(sx) + dx, round(sy) + dy, WHITE, 0.7 * k)
        return cv

    def ball(self, cv: Canvas, cx: float, cy: float, r: float, c: tuple, band: bool, a: float) -> None:
        w, h = cv.w, cv.h
        gold = (255, 190, 40)
        for y in range(max(0, int(cy - r - 1)), min(h, int(cy + r + 2))):
            for x in range(max(0, int(cx - r - 1)), min(w, int(cx + r + 2))):
                nx, ny = (x - cx) / r, (y - cy) / r
                q = nx * nx + ny * ny
                if q > 1:
                    continue
                z = math.sqrt(1 - q)
                lam = max(0.0, -0.45 * nx - 0.55 * ny + 0.7 * z)
                rx = nx * math.cos(a) + ny * math.sin(a)
                ry = -nx * math.sin(a) + ny * math.cos(a)
                base = gold if band and abs(ry) < 0.16 else c
                if band and abs(abs(ry) - 0.42) < 0.08 and int((rx + 1) * 4) % 2 == 0:
                    base = WHITE
                col = scale(base, 0.18 + 0.95 * lam)
                spec = lam**14
                if spec > 0.02:
                    col = lerp(col, WHITE, min(1.0, spec * 1.2))
                cv.blend(x, y, col, min(1.0, (1 - math.sqrt(q)) * r * 1.4))


HOUSE_WALLS = [(110, 45, 35), (60, 70, 110), (120, 85, 40), (80, 50, 90), (50, 90, 80)]


@register
class SnowVillage(Effect):
    id = "snow_village"
    name = "Snowy village"
    category = "seasonal"
    icon = "mdi:home-group"
    description = "Snow falls over a little village at night: warm windows, smoking chimneys and a bright moon."
    params = [Param("snow", "Snow", "int", 5, 1, 10), Param("moon", "Moon", "bool", True)]
    fps = 10.0
    loop_seconds = 8.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.s = s = max(1, min(w, h) // 32)
        cv = Canvas.from_bytes(w, h, _vgrad(w, h, (2, 4, 20), (30, 22, 70)))
        self.stars = [(rng.randrange(w), rng.randrange(max(1, int(h * 0.5))), rng.random(), rng.choice((1, 2))) for _ in range(w * h // 60)]
        if self.p["moon"]:
            mx, my, mr = w - 6.5 * s, 5.5 * s, 2.8 * s
            _soft(cv, mx, my, mr * 3, (90, 90, 70), 0.5)
            cv.disc(mx, my, mr, (245, 240, 205))
            cv.set(round(mx + 0.6 * s), round(my - 0.4 * s), (210, 205, 175))
            cv.set(round(mx - 0.8 * s), round(my + 0.8 * s), (215, 210, 180))
            self.stars = [st for st in self.stars if math.hypot(st[0] - mx, st[1] - my) > mr * 2.5]
        gh = max(3, round(h * 0.16))
        ground = [h - gh + round(0.9 * s * math.sin(x * 0.18 + 1.0)) for x in range(w)]
        for x in range(w):
            for y in range(ground[x], h):
                cv.set(x, y, lerp((215, 228, 255), (120, 140, 205), (y - ground[x]) / max(1, gh)))
        # Houses and little pines along the ground.
        self.windows = []
        self.chimneys = []
        x = rng.randrange(0, 3 * s + 1)
        k = 0
        while x < w - 3 * s:
            if k % 3 == 2:
                th = round(rng.uniform(6, 9) * s)
                base = ground[min(w - 1, x + 2 * s)]
                for j in range(th):
                    hw = (j / th) * 2.6 * s
                    for xx in range(round(x + 2.5 * s - hw), round(x + 2.5 * s + hw) + 1):
                        cv.set(xx, base - th + j, (220, 235, 255) if j % 3 == 0 and _h(xx, j) < 0.6 else (10, 70, 40))
                x += 6 * s
                k += 1
                continue
            hw = round(rng.uniform(7, 10) * s)
            if x + hw > w:
                break
            wall_h = round(rng.uniform(4.5, 7) * s)
            base = min(ground[min(w - 1, x + i)] for i in range(hw)) + s
            wall = HOUSE_WALLS[rng.randrange(len(HOUSE_WALLS))]
            wy = base - wall_h
            cv.fill_rect(x, wy, hw, wall_h, wall)
            cv.fill_rect(x + hw - max(1, s), wy, max(1, s), wall_h, scale(wall, 0.65))
            rh = (hw + 1) // 2
            for j in range(rh + 1):
                y = wy - rh + j
                cv.hline(x - 1 + rh - j, x + hw - rh + j, y, (235, 242, 255) if j < rh else (150, 170, 220))
            if rng.random() < 0.7:
                chx = x + hw - max(2, hw // 4) - s
                chy = wy - rh + max(1, (hw - (chx - x)) // 2) - 2 * s
                cv.fill_rect(chx, chy, max(1, s) + (1 if s > 1 else 0), 3 * s, (70, 40, 30))
                cv.fill_rect(chx, chy, max(1, s) + (1 if s > 1 else 0), max(1, s // 2 or 1), (235, 242, 255))
                self.chimneys.append((chx + 0.5 * s, chy - 1, rng.random()))
            door = x + 1 if rng.random() < 0.5 else x + hw - 2 * s - 1
            cv.fill_rect(door, base - 3 * s, 2 * s if s > 1 else 1, 3 * s, (40, 20, 10))
            for wx in range(x + 1, x + hw - 2 * s, 3 * s + 1):
                if abs(wx - door) < 2 * s + 1:
                    continue
                self.windows.append((wx, wy + max(1, wall_h // 4), 2 * s if s > 1 else 2, 2 * s if s > 1 else 2, rng.random()))
            x += hw + rng.randrange(1, 3 * s + 2)
            k += 1
        for wx, wy, ww, wh, _ph in self.windows:
            cv.fill_rect(wx, wy, ww, wh, (255, 190, 70))
            _soft(cv, wx + ww / 2 - 0.5, wy + wh / 2 - 0.5, 3.2 * s, (120, 70, 0), 0.5)
        self.base = bytes(cv.buf)
        amount = self.p["snow"]
        self.far = _snowflakes(rng, w, h, max(3, w * h * amount // 400), (1,))
        self.near = _snowflakes(rng, w, h, max(2, w * h * amount // 700), (2, 3))

    def render(self, t: float) -> Canvas:
        w, h, s = self.w, self.h, self.s
        cv = Canvas.from_bytes(w, h, self.base)
        f = t / self.loop_seconds
        for x, y, ph, n in self.stars:
            v = 0.5 + 0.5 * math.sin(TAU * (n * f + ph))
            cv.add(x, y, (120, 120, 150), 0.25 + 0.6 * v * v)
        for wx, wy, ww, wh, ph in self.windows:
            v = 0.85 + 0.15 * math.sin(TAU * (3 * f + ph))
            cv.fill_rect(wx, wy, ww, wh, lerp((200, 120, 30), (255, 210, 110), v))
        for cx, cy, ph in self.chimneys:
            for k in range(3):
                a = (f * 2 + ph + k / 3) % 1.0
                x = cx + 2.2 * s * a + 0.8 * math.sin(TAU * (a * 2 + ph))
                y = cy - a * 7 * s
                cv.plot_aa(x, y, (150, 150, 170), 0.55 * (1 - a))
                if s > 1:
                    _soft(cv, x, y, 1.5 * s * (0.6 + a), (110, 110, 130), 0.4 * (1 - a))
        _draw_snow(cv, self.far, f)
        _draw_snow(cv, self.near, f, None, s)
        return cv


def _advent_lit(today: _dt.date) -> int:
    """Candles lit on `today`: one more each Sunday of Advent; all four outside the season."""
    year = today.year if today.month >= 6 else today.year - 1
    xmas = _dt.date(year, 12, 25)
    back = (xmas.weekday() - 6) % 7 or 7
    fourth = xmas - _dt.timedelta(days=back)
    first = fourth - _dt.timedelta(days=21)
    if first <= today <= xmas - _dt.timedelta(days=1):
        return min(4, 1 + (today - first).days // 7)
    return 4


@register
class Advent(Effect):
    id = "advent"
    name = "Advent wreath"
    category = "seasonal"
    icon = "mdi:candle"
    description = "A green wreath with four candles: one more is lit each Sunday of Advent."
    params = [
        Param("lit", "Lit", "choice", "auto", options=["auto", "0", "1", "2", "3", "4"]),
        Param("candles", "Candles", "choice", "purple", options=["purple", "red", "white", "gold"]),
    ]
    fps = 10.0
    loop_seconds = 4.0
    WAX = {
        "purple": [(130, 30, 200), (130, 30, 200), (255, 80, 170), (130, 30, 200)],
        "red": [(220, 20, 30)] * 4,
        "white": [(235, 230, 215)] * 4,
        "gold": [(230, 170, 40)] * 4,
    }

    def setup(self) -> None:
        w, h = self.w, self.h
        self.lit = _advent_lit(_dt.date.today()) if self.p["lit"] == "auto" else int(self.p["lit"])
        self.u = _unit(w, h)
        wax = self.WAX[self.p["candles"]]
        cx, cy = (w - 1) / 2, h * 0.74
        rx, ry = w * 0.46, max(3.0, h * 0.17)
        bg = Canvas.from_bytes(w, h, _vgrad(w, h, (4, 2, 2), (14, 7, 3)))
        back: list = []
        front: list = []
        for y in range(h):
            for x in range(w):
                nx, ny = (x - cx) / rx, (y - cy) / ry
                q = nx * nx + ny * ny
                inner = (nx / 0.6) ** 2 + (ny / 0.42) ** 2
                if q <= 1.0 and inner > 1.0:
                    k = _h(x, y, 5)
                    col = (20, 120, 40) if k < 0.45 else (10, 80, 30) if k < 0.8 else (70, 170, 70)
                    if _h(x, y, 9) < 0.07:
                        col = (230, 20, 30)
                    col = scale(col, 0.7 + 0.35 * (ny + 1) / 2)
                    (front if ny > 0 else back).append((x, y, col))
        # Bow at the front.
        bx, by = round(cx), round(cy + ry * 0.82)
        for dx, dy in ((0, 0), (-1, -1), (-2, -1), (-1, 0), (1, -1), (2, -1), (1, 0), (-1, 1), (1, 1)):
            front.append((bx + dx, by + dy, (230, 30, 40) if (dx, dy) != (0, 0) else (255, 210, 60)))
        ch = max(5.0, h * 0.3)
        cw = max(2, round(w * 0.085))
        rxm, rym = rx * 0.8, ry * 0.71
        # Two candles at the back of the ring (inner), two at the front (outer).
        spots = [(-0.36, -1, 1), (0.36, -1, 2), (-0.88, 1, 0), (0.88, 1, 3)]
        self.candles = []
        for c, side, idx in spots:
            x = cx + rxm * c
            yb = cy + side * rym * math.sqrt(1 - c * c) + 0.5
            hgt = ch * (0.9 if side < 0 else 1.0)
            self.candles.append((x, yb, hgt, idx, side < 0))
        self.cw = cw
        self.wax = wax
        self.bg, self.back, self.front = bg, back, front

    def draw_candle(self, cv: Canvas, x: float, yb: float, hgt: float, idx: int, lit: bool) -> tuple[float, float]:
        cw = self.cw
        c = self.wax[idx]
        x0 = round(x - cw / 2)
        y0 = round(yb - hgt)
        cv.fill_rect(x0, y0, cw, round(hgt), c)
        cv.fill_rect(x0, y0, 1, round(hgt), lerp(c, WHITE, 0.3))
        if cw > 2:
            cv.fill_rect(x0 + cw - 1, y0, 1, round(hgt), scale(c, 0.6))
        cv.hline(x0, x0 + cw - 1, y0, lerp(c, WHITE, 0.45))
        wx = x0 + cw // 2 - (0 if cw % 2 else 1)
        cv.set(wx, y0 - 1, (40, 30, 20))
        return wx + (0.5 if cw % 2 == 0 else 0), y0 - 1

    def flame(self, cv: Canvas, fx: float, fy: float, t: float, k: int) -> None:
        f = t / self.loop_seconds
        fl = 0.8 + 0.12 * math.sin(TAU * (3 * f + k * 0.37)) + 0.08 * math.sin(TAU * (7 * f + k * 0.71))
        sway = 0.35 * math.sin(TAU * (2 * f + k * 0.5))
        u = self.u
        _soft(cv, fx, fy - 1.5 * u, 6.5 * u, (150, 70, 0), 0.55 * fl)
        cv.plot_aa(fx, fy - 0.6 * u, (255, 140, 20), 1.0 * fl)
        cv.plot_aa(fx + sway * 0.5, fy - 1.6 * u, (255, 230, 150), 1.2 * fl)
        cv.plot_aa(fx + sway, fy - 2.6 * u * fl, (255, 160, 30), 0.85 * fl)
        if u > 1:
            cv.plot_aa(fx + sway * 1.3, fy - 3.4 * u * fl, (255, 100, 0), 0.5 * fl)

    def render(self, t: float) -> Canvas:
        cv = self.bg.copy()
        for x, y, c in self.back:
            cv.set(x, y, c)
        flames = []
        for x, yb, hgt, idx, is_back in self.candles:
            if is_back:
                flames.append((self.draw_candle(cv, x, yb, hgt, idx, idx < self.lit), idx))
        for x, y, c in self.front:
            cv.set(x, y, c)
        for x, yb, hgt, idx, is_back in self.candles:
            if not is_back:
                flames.append((self.draw_candle(cv, x, yb, hgt, idx, idx < self.lit), idx))
        for (fx, fy), idx in flames:
            if idx < self.lit:
                self.flame(cv, fx, fy, t, idx)
        return cv


@register
class Icicles(Effect):
    id = "icicles"
    name = "Icicles"
    category = "seasonal"
    icon = "mdi:snowflake-melt"
    description = "Icicles hang from a snowy roof edge; light glints down them and drops fall and splash."
    params = [Param("color", "Glint", "color", "cyan"), Param("drips", "Drips", "bool", True)]
    fps = 12.0
    loop_seconds = 4.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.s = s = max(1, min(w, h) // 32)
        cv = Canvas.from_bytes(w, h, _vgrad(w, h, (2, 4, 16), (8, 12, 34)))
        for _ in range(w * h // 70):
            v = rng.randrange(25, 70)
            cv.set(rng.randrange(w), rng.randrange(h), (v, v, v + 15))
        rh = max(2, h // 10)
        cv.fill_rect(0, 0, w, rh, (225, 238, 255))
        cv.hline(0, w - 1, rh - 1, (150, 175, 225))
        cv.hline(0, w - 1, rh, (70, 40, 25))
        self.top = top = rh + 1
        snow_y = h - max(1, h // 16)
        cv.fill_rect(0, snow_y, w, h - snow_y, (120, 140, 200))
        self.floor = snow_y - 1
        self.icicles = []
        x = 0
        while x < w:
            big = rng.random() < 0.5
            wd = (3 if rng.random() < 0.3 else 2) * s if big else s
            length = rng.uniform(0.25, 0.65) * (snow_y - top) if big else rng.uniform(1, 4) * s
            self.icicles.append((x, wd, length, rng.random(), big and rng.random() < 0.75))
            x += wd + rng.choice((1, 1, 2, 3)) * s
        self.pix = []
        for x0, wd, length, ph, _drip in self.icicles:
            pts = []
            for j in range(int(length) + 1):
                frac = j / max(1.0, length)
                half = wd / 2 * (1 - frac) + 0.5
                for xx in range(x0, x0 + wd):
                    if abs(xx + 0.5 - (x0 + wd / 2)) <= half:
                        y = top + j
                        col = lerp((50, 90, 170), (170, 215, 255), frac)
                        if xx == x0 and wd > 1:
                            col = lerp(col, WHITE, 0.3)
                        elif xx == x0 + wd - 1 and wd > 1:
                            col = scale(col, 0.7)
                        cv.set(xx, y, col)
                        pts.append((xx, y, j))
            self.pix.append(pts)
        self.base = bytes(cv.buf)
        self.glint = solid(self.p["color"], CYAN)

    def render(self, t: float) -> Canvas:
        w, h, s = self.w, self.h, self.s
        cv = Canvas.from_bytes(w, h, self.base)
        f = t / self.loop_seconds
        g = self.glint
        for (x0, wd, length, ph, drip), pts in zip(self.icicles, self.pix, strict=False):
            if length < 3:
                continue
            pos = ((f + ph) % 1.0) * (length * 1.6) - length * 0.3
            for xx, y, j in pts:
                k = math.exp(-(((j - pos) / 1.6) ** 2))
                if k > 0.05:
                    cv.add(xx, y, g, 0.8 * k)
            if not (drip and self.p["drips"]):
                continue
            tip_x = x0 + (wd - 1) / 2
            tip_y = self.top + length + 0.5
            a = (f + ph * 0.5) % 1.0
            if a < 0.55:
                cv.plot_aa(tip_x, tip_y, (200, 235, 255), 0.25 + 0.95 * a / 0.55)
            else:
                b = (a - 0.55) / 0.45
                y = tip_y + (self.floor - tip_y) * b * b * 1.15
                if y < self.floor:
                    cv.plot_aa(tip_x, y, (230, 250, 255), 1.3)
                    cv.plot_aa(tip_x, y - 1, (120, 180, 255), 0.45)
                    _soft(cv, tip_x, y, 2.0 * s, (40, 80, 140), 0.6)
                else:
                    k = 1 - min(1.0, (y - self.floor) / 4)
                    for dx in (-1.5 * s, 1.5 * s):
                        cv.plot_aa(tip_x + dx * (1.4 - k), self.floor - 1 + (1 - k), (200, 235, 255), 0.8 * k)
        return cv


@register
class WarmStar(Effect):
    id = "warm_star"
    name = "Golden star"
    category = "seasonal"
    icon = "mdi:star-four-points"
    description = "A big warm golden star glows and shimmers, with slow rays and twinkles around it."
    params = [Param("color", "Star", "color", "gold"), Param("rays", "Rays", "bool", True)]
    fps = 12.0
    loop_seconds = 4.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        col = solid(self.p["color"], GOLD)
        self.col = col
        self.cx, self.cy = (w - 1) / 2, (h - 1) / 2 + min(w, h) * 0.04
        R = min(w, h) * 0.44
        self.R = R
        poly = []
        for k in range(10):
            a = -math.pi / 2 + k * math.pi / 5
            r = R if k % 2 == 0 else R * 0.45
            poly.append((self.cx + r * math.cos(a), self.cy + r * math.sin(a)))

        def inside(px: float, py: float) -> bool:
            c = False
            j = len(poly) - 1
            for i in range(len(poly)):
                xi, yi = poly[i]
                xj, yj = poly[j]
                if (yi > py) != (yj > py) and px < (xj - xi) * (py - yi) / (yj - yi) + xi:
                    c = not c
                j = i
            return c

        core = lerp(col, WHITE, 0.75)
        edge = scale(lerp(col, (255, 90, 0), 0.4), 0.85)
        self.star = []
        self.ray_px = []
        for y in range(h):
            for x in range(w):
                hits = sum(inside(x + (sx + 0.5) / 3 - 0.5, y + (sy + 0.5) / 3 - 0.5) for sx in range(3) for sy in range(3))
                d = math.hypot(x - self.cx, y - self.cy)
                if hits:
                    c = lerp(core, col, min(1.0, d / (R * 0.55)))
                    if d > R * 0.55:
                        c = lerp(col, edge, min(1.0, (d - R * 0.55) / (R * 0.45)))
                    self.star.append((x, y, c, hits / 9, x + y))
                elif d < R * 2.2:
                    a = math.atan2(y - self.cy, x - self.cx)
                    self.ray_px.append((x, y, a, max(0.0, 1 - d / (R * 2.2)) ** 1.5))
        self.sparkles = []
        for _ in range(max(3, min(w, h) // 6)):
            a, r = rng.random() * TAU, rng.uniform(0.75, 1.15) * R
            sx, sy = self.cx + r * math.cos(a) * w / min(w, h), self.cy + r * math.sin(a)
            if 0 <= sx < w and 0 <= sy < h:
                self.sparkles.append((sx, sy, rng.random()))

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h)
        f = t / self.loop_seconds
        col = self.col
        pulse = 0.5 + 0.5 * math.sin(TAU * f)
        if self.p["rays"]:
            rot = TAU * f / 10
            warm = scale(col, 0.55)
            for x, y, a, fall in self.ray_px:
                v = math.cos(10 * (a - rot))
                if v > 0.3:
                    k = ((v - 0.3) / 0.7) ** 2 * fall * (0.55 + 0.3 * pulse)
                    cv.add(x, y, warm, k)
        _soft(cv, self.cx, self.cy, self.R * 1.5, scale(col, 0.5), 0.35 + 0.2 * pulse)
        sweep = ((f * 1.0) % 1.0) * (w + h) * 2.0 - (w + h) * 0.3
        bright = 0.88 + 0.12 * pulse
        for x, y, c, a, diag in self.star:
            sh = math.exp(-(((diag - sweep) / 2.2) ** 2))
            cc = scale(c, bright)
            if sh > 0.03:
                cc = lerp(cc, WHITE, 0.65 * sh)
            cv.blend(x, y, cc, a)
        for sx, sy, ph in self.sparkles:
            v = math.sin(TAU * (f + ph))
            if v > 0.6:
                k = (v - 0.6) / 0.4
                cv.add(round(sx), round(sy), WHITE, k)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cv.add(round(sx) + dx, round(sy) + dy, (255, 230, 150), 0.5 * k)
        return cv


BAT = (["#.....#", ".##.##.", "..###..", "...#..."], ["...#...", "..###..", ".##.##.", "#.....#"])


@register
class Pumpkin(Effect):
    id = "pumpkin"
    name = "Jack-o'-lantern"
    category = "seasonal"
    icon = "mdi:halloween"
    description = "A carved pumpkin glows with a flickering candle while bats flap past the moon."
    params = [Param("color", "Glow", "color", "amber"), Param("bats", "Bats", "bool", True)]
    fps = 10.0
    loop_seconds = 4.0

    def setup(self) -> None:
        w, h = self.w, self.h
        self.s = max(1, min(w, h) // 32)
        self.glow = solid(self.p["color"], (255, 150, 0))
        cv = Canvas.from_bytes(w, h, _vgrad(w, h, (6, 0, 16), (24, 6, 30)))
        self.moon = (w * 0.2, h * 0.2, max(2.0, min(w, h) * 0.12))
        mx, my, mr = self.moon
        _soft(cv, mx, my, mr * 2.5, (70, 60, 30), 0.5)
        cv.disc(mx, my, mr, (240, 225, 160))
        cv.fill_rect(0, h - max(1, h // 16), w, max(1, h // 16), (14, 8, 6))
        rx = min(w * 0.41, h * 0.47)
        ry = rx * 0.78
        self.cx, self.cy = (w - 1) / 2, h - 1 - max(1, h // 16) - ry + 0.5
        cx, cy = self.cx, self.cy
        self.body = []
        self.face = []
        for y in range(h):
            for x in range(w):
                nx, ny = (x - cx) / rx, (y - cy) / ry
                q = nx * nx + ny * ny
                if q > 1:
                    continue
                if self.carved(nx, ny):
                    self.face.append((x, y, math.hypot(nx, ny * 1.4)))
                    continue
                lobe = abs(math.cos(nx * math.pi * 1.6))
                shade = (0.35 + 0.65 * lobe**0.6) * (1.0 - 0.45 * (ny + 1) / 2) * (1 - 0.45 * q * q)
                c = scale((240, 95, 0), shade)
                if ny < -0.45 and -0.6 < nx < -0.1:
                    c = lerp(c, (255, 150, 50), 0.3)
                self.body.append((y * w + x, c, q))
        # Stem and a curly vine.
        sw = max(2, round(rx * 0.18))
        sh = max(2, round(ry * 0.35))
        top = round(cy - ry)
        cv_stem = [(round(cx - sw / 2) + i, top - sh + j, (60, 110, 30) if i else (90, 150, 40)) for i in range(sw) for j in range(sh + 1)]
        cv_stem += [(round(cx + sw / 2) + k, top - sh + 1 - (1 if k in (1, 2) else 0) + (1 if k > 2 else 0), (50, 160, 40)) for k in range(min(4, max(2, sw + 1)))]
        self.stem = cv_stem
        self.base = bytes(cv.buf)
        self.bats = []
        if self.p["bats"] and w >= 16:
            self.bats = [(0.0, h * 0.18, 1), (0.5, h * 0.3, 2)]

    @staticmethod
    def carved(nx: float, ny: float) -> bool:
        # Eyes: triangles pointing up.
        for ex in (-0.4, 0.4):
            top, bot = -0.58, -0.1
            if top <= ny <= bot:
                half = 0.22 * (ny - top) / (bot - top)
                if abs(nx - ex) <= half + 0.02:
                    return True
        # Nose: small triangle.
        if -0.02 <= ny <= 0.18 and abs(nx) <= 0.11 * (ny + 0.02) / 0.2 + 0.03:
            return True
        # Mouth: a wide grin with teeth.
        if abs(nx) < 0.66:
            top = 0.3 - 0.18 * (nx / 0.66) ** 2
            bot = 0.5 + 0.15 * (1 - (nx / 0.66) ** 2)
            if top <= ny <= bot:
                if abs(abs(nx) - 0.28) < 0.08 and ny < top + 0.12:
                    return False
                if abs(nx) < 0.08 and ny > bot - 0.12:
                    return False
                return True
        return False

    def render(self, t: float) -> Canvas:
        w, h, s = self.w, self.h, self.s
        cv = Canvas.from_bytes(w, h, self.base)
        f = t / self.loop_seconds
        fl = 0.78 + 0.12 * math.sin(TAU * 3 * f) + 0.1 * math.sin(TAU * 7 * f + 1.3)
        buf = cv.buf
        warm = 0.9 + 0.1 * fl
        for i, c, _q in self.body:
            j = i * 3
            buf[j] = min(255, int(c[0] * warm))
            buf[j + 1] = min(255, int(c[1] * warm))
            buf[j + 2] = min(255, int(c[2] * warm))
        g = self.glow
        hot = lerp(g, (255, 255, 190), 0.7)
        for x, y, d in self.face:
            cv.set(x, y, scale(lerp(hot, g, min(1.0, d * 1.1)), 0.75 + 0.3 * fl))
        for x, y, c in self.stem:
            cv.set(x, y, c)
        _soft(cv, self.cx, self.cy, min(w, h) * 0.55, scale(g, 0.35), 0.35 * fl)
        for ph, y, n in self.bats:
            a = (f * n + ph) % 1.0
            x = -8 * s + a * (w + 16 * s)
            yy = y + 2 * s * math.sin(TAU * a * 2)
            frame = BAT[int(t * 8) % 2]
            cv.sprite(frame, {"#": (90, 50, 140)}, round(x), round(yy), s)
        return cv


@register
class EasterEggs(Effect):
    id = "easter_eggs"
    name = "Easter eggs"
    category = "seasonal"
    icon = "mdi:egg-easter"
    description = "Painted Easter eggs with stripes, dots and zigzags rock gently on the spring grass."
    params = [Param("colors", "Colours", "palette", "party")]
    fps = 10.0
    loop_seconds = 4.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        cv = Canvas.from_bytes(w, h, _vgrad(w, h, (4, 8, 26), (8, 22, 24)))
        gh = max(3, h // 7)
        ground = h - gh
        for x in range(w):
            blade = ground - int(_h(x, 3) * 3)
            for y in range(blade, h):
                cv.set(x, y, scale((40, 170, 50), 0.55 + 0.45 * _h(x, y, 4)) if y < h - 1 else (20, 90, 30))
        for _ in range(max(3, w // 6)):
            fx, fy = rng.randrange(w), rng.randrange(ground - 1, h - 1)
            c = rng.choice([(255, 255, 255), (255, 230, 0), (255, 120, 200), (170, 120, 255)])
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                cv.set(fx + dx, fy + dy, c)
            cv.set(fx, fy, (255, 200, 0))
        self.base = bytes(cv.buf)
        pal = palette(self.p["colors"])
        eh = min(h * 0.46, (ground + 1) * 0.9)
        ew = eh * 0.74
        n = max(1, min(5, round(w / (ew * 1.05))))
        ew = min(ew, w / n * 0.92)
        eh = ew / 0.74
        self.eggs = []
        for i in range(n):
            cx = (i + 0.5) * w / n
            cols = [pal[(i * 2 + k * 3) % len(pal)] for k in range(3)] if len(pal) >= 3 else [pal[0], WHITE, pal[0]]
            self.eggs.append((cx, ground + 1, ew / 2, eh / 2, i % 3, cols, i * TAU / n))

    @staticmethod
    def pattern(kind: int, u: float, v: float, cols: list) -> tuple:
        if kind == 0:
            if abs(v - 0.05 - 0.3 * (_tri(u * 2.2 + 0.25) - 0.5)) < 0.13:
                return WHITE
            if abs(abs(v - 0.05) - 0.45) < 0.1:
                return cols[1]
            return cols[0]
        if kind == 1:
            gu, gv = u * 2.6, v * 3.0 + 0.5
            du, dv = gu - round(gu), gv - round(gv)
            if (round(gv) % 2 == 0) and du * du + dv * dv < 0.11:
                return WHITE
            if round(gv) % 2 and (gu + 0.5 - round(gu + 0.5)) ** 2 + dv * dv < 0.11:
                return cols[1]
            return cols[0]
        z = v + 0.3 * (_tri(u * 2.5) - 0.5)
        band = int((z + 1.2) * 3.0)
        return (cols[0], WHITE, cols[1], WHITE)[band % 4]

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas.from_bytes(w, h, self.base)
        f = t / self.loop_seconds
        for cx, base, a, b, kind, cols, ph in self.eggs:
            ang = 0.2 * math.sin(TAU * f + ph) * max(0.0, math.sin(TAU * f + ph))
            ca, sa = math.cos(ang), math.sin(ang)
            px, py = cx, base
            for y in range(max(0, int(base - 2 * b - 2)), min(h, int(base + 1))):
                for x in range(max(0, int(cx - a - 3)), min(w, int(cx + a + 4))):
                    dx, dy = x - px, y - py
                    rx = dx * ca + dy * sa
                    ry = -dx * sa + dy * ca
                    u = rx / a
                    v = (ry + b) / b
                    if not -1 <= v <= 1:
                        continue
                    hw = math.sqrt(max(0.0, 1 - v * v)) * (0.86 + 0.14 * v)
                    if abs(u) > hw:
                        continue
                    col = self.pattern(kind, u / max(0.2, hw) * 0.9, v, cols)
                    light = 0.85 + 0.45 * max(-0.7, min(0.4, -0.55 * u - 0.45 * v))
                    col = scale(col, light)
                    if (u + 0.42) ** 2 + (v + 0.45) ** 2 < 0.03:
                        col = lerp(col, WHITE, 0.6)
                    edge = min(1.0, (hw - abs(u)) * a * 1.5, (1 - abs(v)) * b * 1.5)
                    cv.blend(x, y, col, edge)
        return cv


HEARTS = [
    [".#.#.", "#h###", ".###.", "..#.."],
    [".##.##.", "#h#####", "#######", ".#####.", "..###..", "...#..."],
    [".##...##.", "#hh#.####", "#h#######", "#########", ".#######.", "..#####..", "...###...", "....#...."],
]


@register
class Valentine(Effect):
    id = "valentine"
    name = "Valentine hearts"
    category = "seasonal"
    icon = "mdi:heart-multiple"
    description = "Glowing hearts float up the screen, big ones in front, small ones far away."
    params = [
        Param("colors", "Colours", "palette", "love"),
        Param("direction", "Direction", "choice", "up", options=["up", "down"]),
        Param("amount", "Amount", "int", 5, 1, 10),
    ]
    fps = 10.0
    loop_seconds = 6.0

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.s = s = max(1, min(w, h) // 32)
        pal = palette(self.p["colors"])
        n = max(3, round(self.p["amount"] * w * h / 1024 * 1.2 / (s * s)))
        self.span = h + 9 * s
        self.hearts = []
        for i in range(n):
            layer = (0, 1, 2, 1, 0, 2)[i % 6]
            c = palette_color(pal, rng.random())
            k = (1, 2, 2)[layer]
            self.hearts.append((layer, rng.uniform(-2 * s, w - 4 * s), rng.uniform(0, self.span), k, rng.random() * TAU, c))
        self.hearts.sort(key=lambda hh: hh[0])
        self.dir = -1 if self.p["direction"] == "up" else 1

    def render(self, t: float) -> Canvas:
        w, h, s = self.w, self.h, self.s
        cv = Canvas(w, h, (4, 0, 3))
        f = t / self.loop_seconds
        for layer, x0, y0, k, ph, c in self.hearts:
            rows = HEARTS[layer]
            y = (y0 + self.dir * k * f * self.span) % self.span - 9 * s
            x = x0 + 1.5 * s * math.sin(TAU * 2 * f + ph) * (layer + 1) / 2
            beat = 0.88 + 0.12 * math.sin(TAU * 3 * f + ph)
            col = scale(c, (0.4, 0.75, 1.0)[layer] * beat)
            if layer == 2:
                _soft(cv, x + 4.5 * s, y + 3.5 * s, 7 * s, scale(c, 0.5), 0.45 * beat)
            cv.sprite(rows, {"#": col, "h": lerp(col, WHITE, 0.55)}, round(x), round(y), s)
        return cv


@register
class NewYear(Effect):
    id = "new_year"
    name = "New Year countdown"
    category = "seasonal"
    icon = "mdi:party-popper"
    description = "Three, two, one... then fireworks burst around the new year's number."
    params = [Param("colors", "Colours", "palette", "rainbow"), Param("year", "Year (0 = next)", "int", 0, 0, 2999)]
    fps = 12.0
    loop_seconds = 8.0
    COUNT = 3.0
    LIFE = 1.7

    def setup(self) -> None:
        w, h, rng = self.w, self.h, self.rng
        self.u = u = _unit(w, h)
        pal = palette(self.p["colors"])
        self.pal = pal
        today = _dt.date.today()
        year = self.p["year"] or (today.year + 1 if today.month == 12 else today.year)
        self.year = str(year)
        self.dsc = max(1, min((h - 4) // 7, (w - 4) // 5))
        self.ysc = max(1, min((w - 2) // _digits_width(self.year, FONT57), (h - 2) // 7))
        self.bursts = []
        for k, start in enumerate((3.05, 3.7, 4.5, 5.3, 6.1)):
            x = (0.25 + 0.5 * ((k * 0.618) % 1.0)) * w
            y = (0.22 + 0.25 * ((k * 0.382) % 1.0)) * h
            color, sparks = _make_burst(rng, pal, u)
            self.bursts.append((start, x, y, color, sparks))

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h)
        tt = t % self.loop_seconds
        if tt < self.COUNT:
            n = 3 - int(tt)
            a = tt - int(tt)
            c = palette_color(self.pal, (3 - n) / 3)
            txt = str(n)
            sc = self.dsc
            dw, dh = _digits_width(txt, FONT57, sc), 7 * sc
            x0, y0 = (w - dw) // 2, (h - dh) // 2
            rr = (0.3 + a * 1.2) * max(w, h) * 0.5
            cv.circle((w - 1) / 2, (h - 1) / 2, rr, scale(c, 0.6 * (1 - a)))
            cv.circle((w - 1) / 2, (h - 1) / 2, rr * 0.8, scale(c, 0.3 * (1 - a)))
            k = 1.0 if a < 0.6 else 1 - (a - 0.6) / 0.4 * 0.75
            _digits(cv, txt, x0, y0, scale(lerp(c, WHITE, 0.3 * (1 - a)), k), FONT57, sc)
            return cv
        if tt < self.COUNT + 0.3:
            v = 1 - (tt - self.COUNT) / 0.3
            cv.clear(scale((255, 240, 200), 0.6 * v * v))
        for start, x, y, color, sparks in self.bursts:
            a = tt - start
            if 0 <= a < self.LIFE:
                _draw_burst(cv, x, y, color, sparks, a, self.LIFE, self.u)
        ta = tt - (self.COUNT + 0.2)
        if 0 <= ta < 4.6:
            k = min(1.0, ta / 0.4, (4.6 - ta) / 0.5)
            sc = self.ysc
            yw = _digits_width(self.year, FONT57, sc)
            x0, y0 = (w - yw) // 2, (h - 7 * sc) // 2
            sweep = (ta / 1.2 % 1.0) * (yw + 10) - 5
            for i, ch in enumerate(self.year):
                rows = FONT57[ch]
                for ry, row in enumerate(rows):
                    for rx, cch in enumerate(row):
                        if cch != "#":
                            continue
                        px = x0 + (i * 6 + rx) * sc
                        py = y0 + ry * sc
                        sh = math.exp(-((((px - x0) - sweep) / 3.0) ** 2))
                        col = lerp((255, 190, 30), WHITE, 0.25 + 0.75 * sh)
                        cv.fill_rect(px, py, sc, sc, scale(col, k))
        return cv


def _flag_color(kind: str, u: float, v: float, fw: int = 32, fh: int = 20) -> tuple:
    """Colour of a flag at u (0..1 left to right), v (0..1 top to bottom). Simplified designs."""
    if kind == "poland":
        return (255, 255, 255) if v < 0.5 else (230, 0, 40)
    if kind == "ukraine":
        return (0, 90, 220) if v < 0.5 else (255, 215, 0)
    if kind == "germany":
        return (35, 35, 35) if v < 1 / 3 else (230, 0, 20) if v < 2 / 3 else (255, 200, 0)
    if kind == "france":
        return (0, 50, 200) if u < 1 / 3 else (255, 255, 255) if u < 2 / 3 else (240, 20, 40)
    if kind == "italy":
        return (0, 160, 70) if u < 1 / 3 else (255, 255, 255) if u < 2 / 3 else (230, 20, 40)
    if kind == "sweden":
        if abs(v - 0.5) < 0.1 or abs(u - 0.375) < 0.065:
            return (255, 205, 0)
        return (0, 90, 190)
    if kind == "rainbow":
        return [(230, 0, 0), (255, 130, 0), (255, 230, 0), (0, 170, 40), (0, 70, 255), (130, 0, 190)][min(5, int(v * 6))]
    if kind == "eu":
        dx, dy = (u - 0.5) * 1.5, v - 0.5
        r = math.hypot(dx, dy)
        if abs(r - 0.33) < 0.075:
            a = (math.atan2(dy, dx) / TAU * 12) % 1.0
            if abs(a - 0.5) < 0.24:
                return (255, 220, 0)
        return (0, 50, 160)
    if kind == "uk":
        x, y = (u - 0.5) * 2, (v - 0.5) * 2
        if abs(y) < 0.2 or abs(x) < 0.12:
            return (220, 20, 40)
        if abs(y) < 0.34 or abs(x) < 0.21:
            return (255, 255, 255)
        d1, d2 = abs(x * 0.6 - y), abs(x * 0.6 + y)
        if min(d1, d2) < 0.1:
            return (220, 20, 40)
        if min(d1, d2) < 0.24:
            return (255, 255, 255)
        return (10, 40, 140)
    if kind == "usa":
        n = 13 if fh >= 26 else 7
        if u < 0.4 and v < (n // 2 + 1) / n:
            px, py = int(u * fw), int(v * fh)
            if px % 2 == 1 and py % 2 == 1:
                return (255, 255, 255)
            return (20, 40, 140)
        return (220, 20, 40) if int(v * n) % 2 == 0 else (255, 255, 255)
    return (255, 255, 255)


@register
class Flag(Effect):
    id = "flag"
    name = "Waving flag"
    category = "seasonal"
    icon = "mdi:flag-variant"
    description = "A flag waves in the wind on its pole: Poland, Ukraine, the EU and more."
    params = [
        Param(
            "flag",
            "Flag",
            "choice",
            "poland",
            options=["poland", "ukraine", "eu", "germany", "france", "italy", "uk", "usa", "sweden", "rainbow"],
        ),
        Param("pole", "Pole", "bool", True),
    ]
    fps = 12.0
    loop_seconds = 2.0
    SUB = 4  # vertical samples per pixel of the flag texture

    def setup(self) -> None:
        w, h = self.w, self.h
        pole = self.p["pole"]
        self.px = 1 if pole else -1
        x0 = self.px + 1 if pole else 0
        fw = w - x0
        fh = min(h - 4, round(fw * 0.62))
        if fh < 4:
            fh = max(2, h - 2)
        self.x0, self.fw, self.fh = x0, fw, fh
        self.y0 = (h - fh) / 2
        self.amp = max(0.6, fh * 0.09)
        kind = self.p["flag"]
        sub = self.SUB
        self.tex = [[_flag_color(kind, (x + 0.5) / fw, (j + 0.5) / (fh * sub), fw, fh) for j in range(fh * sub)] for x in range(fw)]

    def render(self, t: float) -> Canvas:
        w, h = self.w, self.h
        cv = Canvas(w, h, (3, 4, 12))
        f = t / self.loop_seconds
        if self.px >= 0:
            cv.vline(self.px, 1, h - 1, (150, 150, 165))
            cv.set(self.px, 0, (255, 210, 60))
        fw, fh, sub = self.fw, self.fh, self.SUB
        for x in range(fw):
            k = x / max(1, fw - 1)
            ph = TAU * f - x * 0.33
            dy = self.amp * math.sin(ph) * (0.25 + 0.75 * k)
            shade = 0.78 + 0.27 * math.cos(ph)
            top = self.y0 + dy
            col_tex = self.tex[x]
            for y in range(max(0, int(top) - 1), min(h, int(top + fh) + 2)):
                v = y - top
                if v < -1 or v > fh:
                    continue
                cover = 1.0
                if v < 0:
                    cover = 1 + v
                    v = 0.0
                elif v > fh - 1:
                    cover = fh - v
                    v = fh - 1.0
                if cover <= 0:
                    continue
                c = col_tex[min(fh * sub - 1, int(v * sub + sub / 2))]
                cv.blend(self.x0 + x, y, scale(c, shade), min(1.0, cover))
        return cv
