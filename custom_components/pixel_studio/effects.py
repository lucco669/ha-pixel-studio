"""Animated effects: the framework. The effects themselves live in effects_*.py.

An effect draws one Canvas per call of ``render(t)``, t being seconds since it
started. The engine streams the frames to the panel ("stream" playback). An
effect that repeats exactly after ``loop_seconds`` can also be baked into a GIF
that the panel loops by itself ("native" playback): perfectly smooth, no
Bluetooth traffic after the upload.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from .canvas import NAMED, PALETTES, Canvas, parse_color

COLOR_CHOICES = [n for n in NAMED if n not in ("off", "black", "none")]
PALETTE_CHOICES = list(PALETTES)

CATEGORIES: list[dict[str, str]] = [
    {"id": "classic", "name": "Classic", "icon": "mdi:auto-fix"},
    {"id": "nature", "name": "Nature", "icon": "mdi:leaf"},
    {"id": "space", "name": "Space", "icon": "mdi:rocket-launch"},
    {"id": "calm", "name": "Calm", "icon": "mdi:weather-night"},
    {"id": "party", "name": "Party", "icon": "mdi:party-popper"},
    {"id": "retro", "name": "Retro games", "icon": "mdi:gamepad-variant"},
    {"id": "fun", "name": "Fun", "icon": "mdi:emoticon-happy"},
    {"id": "seasonal", "name": "Seasonal", "icon": "mdi:pine-tree"},
]
CATEGORY_IDS = {c["id"] for c in CATEGORIES}


@dataclass
class Param:
    key: str
    label: str
    kind: str  # "palette" | "color" | "int" | "choice" | "bool"
    default: Any
    min: int | None = None
    max: int | None = None
    options: list[str] | None = None

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"key": self.key, "label": self.label, "kind": self.kind, "default": self.default}
        if self.min is not None:
            d["min"] = self.min
            d["max"] = self.max
        if self.kind == "palette":
            d["options"] = PALETTE_CHOICES + COLOR_CHOICES
        elif self.kind == "color":
            d["options"] = COLOR_CHOICES
        elif self.options:
            d["options"] = list(self.options)
        return d

    def clean(self, value: Any) -> Any:
        """A safe value for this setting: anything unexpected becomes the default."""
        if self.kind == "int":
            try:
                v = int(float(value))
            except (TypeError, ValueError):
                v = int(self.default)
            lo = self.min if self.min is not None else v
            hi = self.max if self.max is not None else v
            return max(lo, min(hi, v))
        if self.kind == "bool":
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            return bool(value)
        if self.kind == "choice":
            return value if value in (self.options or []) else self.default
        if self.kind in ("palette", "color"):
            if self.kind == "palette" and isinstance(value, str) and value in PALETTES:
                return value
            if isinstance(value, str) and value in COLOR_CHOICES:
                return value
            if self.kind == "palette" and value in ("rainbow", "multi"):
                return "rainbow"
            try:
                c = parse_color(value, None)  # type: ignore[arg-type]
            except ValueError:
                return self.default
            if c is None or isinstance(c, str):
                return self.default
            # Custom colours are stored as #rrggbb (strings only: safe to show on the page).
            return f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"
        return self.default


class Effect:
    id = ""
    name = ""
    category = "classic"
    icon = "mdi:creation"
    description = ""
    params: list[Param] = []
    # Frames per second the effect would like; the link may deliver fewer.
    fps = 8.0
    # Seconds after which the animation repeats exactly (bakeable to a GIF); None if it never does.
    loop_seconds: float | None = None

    def __init__(self, w: int = 32, h: int = 32, seed: int | None = None, **values: Any) -> None:
        self.w = int(w)
        self.h = int(h)
        self.rng = random.Random(seed)
        self.p: dict[str, Any] = {p.key: p.clean(values.get(p.key, p.default)) for p in self.params}
        # The cleaned values before setup() adds anything: this is what gets stored.
        self.settings: dict[str, Any] = dict(self.p)
        self.setup()

    def setup(self) -> None:
        """Prepare state and lookup tables (called once, after self.p is set)."""

    def render(self, t: float) -> Canvas:
        raise NotImplementedError

    @classmethod
    def describe(cls) -> dict[str, Any]:
        return {
            "id": cls.id,
            "name": cls.name,
            "category": cls.category,
            "icon": cls.icon,
            "description": cls.description,
            "params": [p.as_dict() for p in cls.params],
            "fps": cls.fps,
            "loopable": cls.loop_seconds is not None,
        }


EFFECTS: dict[str, type[Effect]] = {}


def register(cls: type[Effect]) -> type[Effect]:
    if not cls.id or cls.id in EFFECTS:
        raise ValueError(f"effect id {cls.id!r} is empty or taken")
    if cls.category not in CATEGORY_IDS:
        raise ValueError(f"effect {cls.id}: unknown category {cls.category!r}")
    EFFECTS[cls.id] = cls
    return cls


def make_effect(
    effect_id: str, params: dict[str, Any] | None = None, w: int = 32, h: int = 32, seed: int | None = None
) -> Effect:
    try:
        cls = EFFECTS[effect_id]
    except KeyError as err:
        raise ValueError(f"unknown effect {effect_id!r}") from err
    return cls(w, h, seed=seed, **(params or {}))


def effect_list() -> list[dict[str, Any]]:
    return [cls.describe() for cls in EFFECTS.values()]


def preview_frames(effect: Effect, count: int = 36, fps: float | None = None) -> list[bytes]:
    step = 1.0 / (fps or effect.fps or 8.0)
    return [effect.render(i * step).to_bytes() for i in range(count)]


def bake(effect: Effect, max_frames: int = 60) -> tuple[list[bytes], list[int]]:
    """One full loop of the effect for a GIF: frames and their durations (ms)."""
    period = effect.loop_seconds
    if not period:
        # Not periodic: a few seconds that loop with a visible but acceptable jump.
        period = min(6.0, max_frames / max(effect.fps, 1.0))
    count = max(2, min(max_frames, round(period * max(effect.fps, 10.0))))
    step = period / count
    frames = [effect.render(i * step).to_bytes() for i in range(count)]
    return frames, [max(20, round(step * 1000))] * count


# The effects register themselves on import.
from . import effects_a, effects_b  # noqa: E402,F401
