"""Home screens: Home Assistant entities drawn as small dashboards on the panel.

Action:
  {"type": "home", "seconds": 10, "background": "black", "screens": [
      {"entity": "sensor.outdoor_temperature",
       "attribute": "",          # optional: show an attribute instead of the state
       "style": "value",         # value | graph | icon | gauge | bar
       "label": "OUT",           # short text; "" = the unit
       "icon": "auto",           # auto | none | a name from icons.py
       "color": "auto",          # auto | temperature | humidity | battery | co2 | scale | <colour>
       "min": null, "max": null, # range for bars, gauges, graphs and "scale"
       "bar": false,             # value style: a level bar under the number
       "decimals": "auto",       # auto | 0 | 1 | 2
       "unit": null,             # override the unit; "" hides it
       "hours": 24}]}            # graph style: how much history
One screen stays up while the entity changes (redrawn on every state change,
at most every MIN_GAP seconds); several screens take turns, each for `seconds`.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import AsyncIterator
from datetime import timedelta
from time import monotonic
from typing import Any

import voluptuous as vol

from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .canvas import BLACK, RAINBOW, RGB, WHITE, Canvas, lerp, parse_color, scale as cscale, solid
from .font import FONTS, text_width
from .icons import ICON_NAMES, WEATHER_ICONS, draw_icon
from .render import (
    TEMP_STOPS,
    _draw_stack,
    _k,
    _Line,
    _options,
    _Stack,
    _stack_in,
    _wide,
    draw_text,
    stops_color,
)
from .show import Show

_LOGGER = logging.getLogger(__name__)

STYLES = ("value", "graph", "icon", "gauge", "bar")
COLOR_MODES = ("auto", "temperature", "humidity", "battery", "co2", "scale")
MAX_SCREENS = 12
MIN_GAP = 2.0  # seconds between redraws caused by state changes

LABEL: RGB = (235, 235, 240)
TRACK: RGB = (38, 40, 50)

GRADIENTS: dict[str, list[tuple[float, RGB]]] = {
    "temperature": TEMP_STOPS,
    "humidity": [(0, (255, 110, 0)), (25, (255, 190, 0)), (38, (120, 230, 60)), (55, (0, 225, 150)), (68, (0, 190, 255)), (85, (50, 90, 255))],
    "battery": [(0, (255, 25, 25)), (12, (255, 70, 0)), (28, (255, 160, 0)), (45, (220, 225, 0)), (65, (90, 230, 50)), (100, (0, 220, 90))],
    "co2": [(400, (0, 220, 100)), (750, (130, 230, 40)), (1000, (255, 210, 0)), (1400, (255, 120, 0)), (2000, (255, 30, 30)), (3000, (210, 0, 140))],
    "scale": [(0.0, (40, 110, 255)), (0.25, (0, 215, 235)), (0.5, (60, 230, 90)), (0.75, (255, 200, 0)), (1.0, (255, 40, 30))],
}

ON_COLOR: RGB = (255, 150, 0)
OFF_COLOR: RGB = (0, 210, 100)
SOLAR: RGB = (255, 200, 0)

BINARY_WORDS = {
    "door": ("OPEN", "SHUT"), "garage_door": ("OPEN", "SHUT"), "opening": ("OPEN", "SHUT"), "window": ("OPEN", "SHUT"),
    "lock": ("OPEN", "LOCK"), "motion": ("MOVE", "CALM"), "occupancy": ("HOME", "AWAY"), "presence": ("HOME", "AWAY"),
    "moisture": ("WET", "DRY"), "smoke": ("ALERT", "OK"), "gas": ("ALERT", "OK"), "problem": ("ALERT", "OK"),
    "safety": ("ALERT", "OK"), "plug": ("ON", "OFF"), "power": ("ON", "OFF"), "light": ("ON", "OFF"),
}


# ------------------------------------------------------------------ validation
def validate_home(action: dict[str, Any]) -> dict[str, Any]:
    screens = action.get("screens")
    if not isinstance(screens, list) or not 1 <= len(screens) <= MAX_SCREENS:
        raise ValueError(f"a home screen needs 1 to {MAX_SCREENS} entities")
    for s in screens:
        if not isinstance(s, dict) or "." not in str(s.get("entity", "")):
            raise ValueError("every home screen needs an entity, e.g. sensor.outdoor_temperature")
        if s.get("style", "value") not in STYLES:
            raise ValueError(f"style must be one of {', '.join(STYLES)}")
        if s.get("icon", "auto") not in ("auto", "none", "", None, *ICON_NAMES):
            raise ValueError(f"unknown icon {s.get('icon')!r}")
        color = s.get("color") or "auto"
        if color not in COLOR_MODES:
            try:
                parse_color(color)
            except ValueError as err:
                raise ValueError(f"screen colour: {err}") from err
    return action


# ------------------------------------------------------------------ values
def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def read(hass: HomeAssistant | None, screen: dict[str, Any]) -> dict[str, Any]:
    """What a screen shows right now: value, text, unit, device class, icon hint."""
    eid = screen["entity"]
    st: State | None = hass.states.get(eid) if hass is not None else None
    domain = eid.split(".", 1)[0]
    out: dict[str, Any] = {"domain": domain, "available": st is not None and st.state not in ("unavailable", "unknown")}
    if st is None:
        out.update(value=None, text="--", unit="", device_class="", condition="", name=eid)
        return out
    attrs = st.attributes
    out["name"] = attrs.get("friendly_name", eid)
    out["device_class"] = str(attrs.get("device_class") or "")
    unit = str(attrs.get("unit_of_measurement") or "")
    attr = screen.get("attribute") or ""
    if domain == "weather":
        out["condition"] = st.state
        attr = attr or "temperature"
        unit = str(attrs.get("temperature_unit") or "°C") if attr == "temperature" else unit
        out["device_class"] = out["device_class"] or ("temperature" if attr == "temperature" else "")
    elif domain == "climate":
        attr = attr or "current_temperature"
        unit = unit or "°C"
        out["device_class"] = "temperature"
        out["target"] = attrs.get("temperature")
        out["action"] = attrs.get("hvac_action") or st.state
    raw = attrs.get(attr) if attr else st.state
    out["raw"] = raw
    out["value"] = _num(raw)
    out["unit"] = unit
    if domain == "binary_sensor" or (out["value"] is None and str(raw) in ("on", "off")):
        on = str(raw) == "on"
        words = BINARY_WORDS.get(out["device_class"], ("ON", "OFF"))
        out["on"] = on
        out["text"] = words[0 if on else 1]
    elif domain == "lock" and out["value"] is None:
        out["on"] = str(raw) != "locked"
        out["text"] = "LOCK" if str(raw) == "locked" else "OPEN"
        out["device_class"] = out["device_class"] or "lock"
    elif out["value"] is None:
        out["text"] = str(raw if raw is not None else "--").upper()[:8]
    return out


def _scale_unit(value: float, unit: str) -> tuple[float, str]:
    if unit in ("W", "Wh") and abs(value) >= 1000:
        return value / 1000, "k" + unit
    if unit in ("kW", "kWh") and abs(value) >= 1000:
        return value / 1000, "M" + unit[1:]
    return value, unit


def format_value(value: float, unit: str, decimals: Any = "auto", device_class: str = "") -> tuple[str, str]:
    value, unit = _scale_unit(value, unit)
    if decimals in (0, 1, 2, "0", "1", "2"):
        d = int(decimals)
    elif device_class == "temperature" and abs(value) < 100:
        d = 1
    elif unit.startswith(("k", "M")) and abs(value) < 100:
        d = 1
    else:
        d = 1 if abs(value) < 10 and value != int(value) else 0
    text = f"{value:.{d}f}"
    if text in ("-0", "-0.0"):
        text = text[1:]
    if abs(value) >= 100000:
        text = f"{value / 1000:.0f}K"
    return text, unit


def _mode(screen: dict[str, Any], info: dict[str, Any]) -> str | RGB:
    """The colour mode a screen uses: a gradient name, or a fixed colour."""
    mode = screen.get("color") or "auto"
    if mode in GRADIENTS:
        return mode
    if mode != "auto":
        c = parse_color(mode, WHITE) if mode not in (RAINBOW, "multi") else RAINBOW
        return c if not isinstance(c, str) else "scale"
    if info.get("on") is not None:
        return ON_COLOR if info["on"] else OFF_COLOR
    dc = info.get("device_class", "")
    if dc == "temperature" or info.get("unit") in ("°C", "°F"):
        return "temperature"
    if dc in ("humidity", "moisture"):
        return "humidity"
    if dc == "battery":
        return "battery"
    if dc in ("carbon_dioxide", "co2"):
        return "co2"
    if dc in ("power", "energy") or info.get("unit", "").endswith(("W", "Wh")):
        if _is_solar(screen):
            return SOLAR
        return (60, 230, 90) if (info.get("value") or 0) >= 0 else (255, 60, 40)
    return WHITE


def _celsius(v: float, info: dict[str, Any]) -> float:
    return (v - 32) / 1.8 if info.get("unit") == "°F" else v


def value_color(screen: dict[str, Any], info: dict[str, Any], value: float | None = None, rng: tuple[float, float] | None = None) -> RGB:
    """The colour for a value (smooth gradients for the colour modes)."""
    mode = _mode(screen, info)
    if not isinstance(mode, str):
        return mode
    v = info.get("value") if value is None else value
    if v is None:
        return WHITE
    if mode == "temperature":
        return stops_color(GRADIENTS["temperature"], _celsius(v, info))
    if mode == "scale":
        lo, hi = rng if rng else (_num(screen.get("min")), _num(screen.get("max")))
        if lo is None or hi is None or hi == lo:
            return WHITE
        return stops_color(GRADIENTS["scale"], max(0.0, min(1.0, (v - lo) / (hi - lo))))
    return stops_color(GRADIENTS[mode], v)


def _is_solar(screen: dict[str, Any]) -> bool:
    eid = screen.get("entity", "").lower()
    return any(k in eid for k in ("pv", "solar", "sun", "slon", "fotow", "inverter", "falown"))


def pick_icon(screen: dict[str, Any], info: dict[str, Any]) -> str | None:
    icon = screen.get("icon") or "auto"
    if icon == "none":
        return None
    if icon != "auto":
        return icon
    dc, domain = info.get("device_class", ""), info.get("domain", "")
    if info.get("condition"):
        return WEATHER_ICONS.get(info["condition"], "cloud")
    if domain == "climate":
        return "fire" if info.get("action") == "heating" else "thermometer"
    if domain == "lock" or dc == "lock":
        return "lock_open" if info.get("on") else "lock"
    if domain == "media_player":
        return "music"
    if domain == "fan":
        return "fan"
    if domain == "light":
        return "bulb"
    if info.get("on") is not None:
        if dc in ("door", "garage_door", "opening"):
            return "door_open" if info["on"] else "door"
        if dc == "window":
            return "window_open" if info["on"] else "window"
        if dc in ("motion", "occupancy", "presence"):
            return "person"
        if dc == "moisture":
            return "drop"
        if dc in ("smoke", "gas", "heat"):
            return "fire"
        if dc in ("light",):
            return "bulb"
        if dc in ("plug", "power", "outlet"):
            return "plug"
        return "dot"
    unit = info.get("unit", "")
    return {
        "temperature": "thermometer", "humidity": "drop", "moisture": "drop", "battery": "battery",
        "carbon_dioxide": "leaf", "co2": "leaf", "illuminance": "sun", "pressure": "gauge", "atmospheric_pressure": "gauge",
        "wind_speed": "wind", "precipitation": "rain", "precipitation_intensity": "rain", "water": "water",
        "voltage": "bolt", "current": "bolt", "gas": "fire",
    }.get(dc) or (("solar" if _is_solar(screen) else "bolt") if dc in ("power", "energy") or unit.endswith(("W", "Wh")) else "dot")


def _range(screen: dict[str, Any], info: dict[str, Any], history: list[float | None] | None) -> tuple[float, float] | None:
    lo, hi = _num(screen.get("min")), _num(screen.get("max"))
    if lo is not None and hi is not None and hi > lo:
        return lo, hi
    if info.get("device_class") in ("battery", "humidity", "moisture") or info.get("unit") == "%":
        return 0.0, 100.0
    if info.get("device_class") in ("carbon_dioxide", "co2") and lo is None and hi is None:
        return 400.0, 2000.0
    vals = [v for v in (history or []) if v is not None]
    if info.get("value") is not None:
        vals.append(info["value"])
    if not vals:
        return None
    lo2, hi2 = min(vals), max(vals)
    if lo is not None:
        lo2 = lo
    if hi is not None:
        hi2 = hi
    if info.get("device_class") in ("power", "energy") or info.get("unit", "").endswith(("W", "Wh")):
        lo2 = min(0.0, lo2)
    if hi2 - lo2 < 1e-6:
        hi2 = lo2 + 1
    return lo2, hi2


# ------------------------------------------------------------------ drawing helpers
def _value_parts(screen: dict[str, Any], info: dict[str, Any]) -> tuple[str, str, str]:
    """(number text, short suffix kept in the number's font, unit shown separately)."""
    value = info.get("value")
    if value is None:
        return str(info.get("text", "--")), "", ""
    text, unit = format_value(value, info.get("unit", ""), screen.get("decimals", "auto"), info.get("device_class", ""))
    if screen.get("unit") is not None:
        unit = str(screen.get("unit"))
    if unit in ("°C", "°F", "°"):
        return text, "°", ""
    if unit == "%":
        return text, "%", ""
    return text, "", unit


def _fit_value(c: Canvas, text: str, suffix: str, unit: str, color: RGB, box: tuple[int, int, int, int], k: int, *, unit_color: RGB = LABEL, max_font: str = "big") -> None:
    """Draw the number as large as it fits in the box, the unit in small type after it."""
    x0, y0, bw, bh = box
    order = ("big", "normal", "small", "tiny")
    fonts = order[order.index(max_font):]
    best = None
    for with_suffix in (True, False):
        full = text + (suffix if with_suffix else "")
        for name, sc in _options(fonts, k, full):
            f = FONTS[name]
            tw = text_width(full, f, sc)
            uw = 0
            if unit and name in ("big", "normal"):
                uf = FONTS["small"]
                usc = max(1, sc if name == "normal" else sc)
                uw = text_width(unit.upper(), uf, usc) + max(1, sc)
            if f.cap * sc > bh:
                continue
            if tw + uw <= bw:
                best = (full, name, sc, tw, uw)
                break
            if tw <= bw:
                best = (full, name, sc, tw, 0)
                break
        if best:
            break
    if best is None:
        return
    full, name, sc, tw, uw = best
    f = FONTS[name]
    total = tw + uw
    x = x0 + (bw - total) // 2
    y = y0 + (bh - f.cap * sc) // 2
    draw_text(c, full, f, x, y, color, scale=sc)
    if uw:
        uf = FONTS["small"]
        draw_text(c, unit.upper(), uf, x + tw + max(1, sc), y + (f.cap - uf.cap) * sc, unit_color, scale=sc)


def _small_text(c: Canvas, text: str, box: tuple[int, int, int, int], color: RGB, k: int, align: str = "center") -> None:
    if text:
        _stack_in(c, [_Line([(text, color)], _options(("small", "tiny"), k, text))], box, align=align)


def _level_bar(c: Canvas, x0: int, y0: int, bw: int, bh: int, level: float, color_at: Any) -> None:
    """A rounded bar: the filled part coloured along the scale, the rest a dark track."""
    level = max(0.0, min(1.0, level))
    fill = level * bw
    for x in range(bw):
        pos = (x + 0.5) / bw
        for y in range(bh):
            corner = bh >= 3 and bw >= 6 and (x in (0, bw - 1)) and (y in (0, bh - 1))
            if corner:
                continue
            if x < int(fill):
                col = color_at(pos)
            elif x == int(fill) and fill - int(fill) > 0.05:
                col = lerp(TRACK, color_at(pos), fill - int(fill))
            else:
                col = TRACK
            c.set(x0 + x, y0 + y, col)


def _color_at(screen: dict[str, Any], info: dict[str, Any], rng: tuple[float, float] | None, fixed: RGB) -> Any:
    mode = _mode(screen, info)
    if isinstance(mode, str) and rng:
        lo, hi = rng
        return lambda pos: value_color(screen, info, lo + (hi - lo) * pos, rng)
    return lambda pos: lerp(cscale(fixed, 0.75), fixed, pos)


# ------------------------------------------------------------------ styles
def _draw_value(c: Canvas, screen: dict[str, Any], info: dict[str, Any], color: RGB, icon: str | None, label: str, level: float | None, rng: Any) -> None:
    w, h = c.w, c.h
    k = _k(w, h)
    text, suffix, unit = _value_parts(screen, info)
    has_bar = bool(screen.get("bar")) and level is not None
    if label and unit:
        corner = label
    else:
        corner = label or unit.upper()
    if _wide(w, h):
        big_icon = h >= 14
        isz = 12 if big_icon else 7
        x = 1
        if icon:
            sc = max(1, (h - 2) // isz) if h >= 2 * isz + 2 else 1
            draw_icon(c, icon, x, (h - isz * sc) // 2, color, scale=sc, level=level, big=big_icon)
            x += isz * sc + 2
        right = w - x - 1
        bar_h = 3 if has_bar and h >= 16 else 0
        side_w = 0
        if corner and h >= 12:
            side = _Stack([_Line([(corner, LABEL)], _options(("small", "tiny"), k, corner))])
            side.fit(right // 2, h, 1)
            side_w = side.measure()[0]
            _draw_stack(c, side, w - side_w - 1, 0, side_w, h - bar_h, max_gap=1)
            right -= side_w + 2
        _fit_value(c, text, suffix, "" if corner == unit.upper() else unit, color, (x, 0, right, h - bar_h - (1 if bar_h else 0)), k)
        if bar_h:
            _level_bar(c, x, h - bar_h, w - x - 1, bar_h, level or 0, _color_at(screen, info, rng, color))
        return
    # Square / tall: header (icon + label or unit), the number, optional bar.
    pad = max(1, k)
    head_h = 0
    if h >= 20:
        ih = 0
        if icon:
            ih = draw_icon(c, icon, pad, pad, color, scale=k, level=level)
        if corner:
            room = w - 2 * pad - (ih + pad if icon else 0)
            _small_text(c, corner, (w - pad - room, pad, room, 7 * k), LABEL, k, align="right" if icon else "center")
        head_h = pad + 7 * k if (icon or corner) else 0
    bar_h = 0
    if has_bar:
        bar_h = max(3, h // 10)
        _level_bar(c, pad, h - pad - bar_h, w - 2 * pad, bar_h, level or 0, _color_at(screen, info, rng, color))
        bar_h += pad
    top = head_h + (1 if head_h else 0)
    _fit_value(c, text, suffix, "" if corner == unit.upper() else unit, color, (0, top, w, h - top - bar_h), k)


def _draw_icon_style(c: Canvas, screen: dict[str, Any], info: dict[str, Any], color: RGB, icon: str | None, label: str, level: float | None) -> None:
    w, h = c.w, c.h
    k = _k(w, h)
    text, suffix, _unit = _value_parts(screen, info)
    if _wide(w, h):
        x = 1
        if icon:
            isz = 12 if h >= 13 else 7
            sc = max(1, h // isz) if h >= 2 * isz else 1
            draw_icon(c, icon, x, (h - isz * sc) // 2, color, scale=sc, level=level, big=isz == 12)
            x += isz * sc + 3
        if label:
            st = _Stack([_Line([(label, LABEL)], _options(("small", "tiny"), k, label)), _Line([(text + suffix, color)], _options(("big", "normal", "small"), k, text + suffix))])
            st.fit(w - x - 1, h - 2, 1)
            sw, _ = st.measure()
            _draw_stack(c, st, x + (w - x - sw) // 2, 1, sw, h - 2, max_gap=3)
        else:
            _fit_value(c, text, suffix, "", color, (x, 0, w - x, h), k)
        return
    if not icon:
        _fit_value(c, text, suffix, "", color, (0, 0, w, h), k)
        return
    # The value under the largest icon that leaves room for it (12x12 drawings preferred).
    text_h = 5 if h < 40 else 7 * k
    room = h - text_h - 3
    s12 = max(0, min(room, w - 2) // 12)
    s7 = max(1, min(room, w - 2) // 7)
    isz, sc = (12, s12) if s12 and 7 * s7 <= 12 * s12 * 1.3 else (7, s7)
    ih = isz * sc
    show_label = bool(label) and h >= 48
    rest = h - ih - 2
    lines_h = (rest - (6 * k if show_label else 0))
    y = max(0, (h - ih - min(lines_h, 11 * k + 2) - (6 * k if show_label else 0) - 1) // 2)
    draw_icon(c, icon, (w - ih) // 2, y, color, scale=sc, level=level, big=isz == 12)
    by = y + ih + 2
    if show_label:
        _small_text(c, label, (0, by, w, 5 * k), LABEL, k)
        by += 5 * k + 2
    _fit_value(c, text, suffix, "", color, (0, by, w, h - by), k)


def _draw_graph(c: Canvas, screen: dict[str, Any], info: dict[str, Any], color: RGB, label: str, history: list[float | None] | None, rng: Any) -> None:
    w, h = c.w, c.h
    k = _k(w, h)
    text, suffix, unit = _value_parts(screen, info)
    value = info.get("value")
    if _wide(w, h):
        # Number on the left, the graph fills the rest.
        st_lines = [_Line([(text + suffix, color)], _options(("big", "normal", "small"), k, text + suffix))]
        if label and h >= 14:
            st_lines.insert(0, _Line([(label, LABEL)], _options(("small", "tiny"), k, label)))
        st = _Stack(st_lines)
        st.fit(w // 2, h - 2, 1)
        sw, _ = st.measure()
        _draw_stack(c, st, 1, 1, sw, h - 2, max_gap=2)
        gx = sw + 3
        area = (gx, 0, w - gx, h)
    else:
        head = 5 * k + 2 * k
        top = text + suffix if not unit or text_width(text + suffix + unit, FONTS["small"], k) > w - 2 else text + suffix + unit
        if label and text_width(f"{label} {top}", FONTS["small"], k) <= w - 2:
            _small_text(c, label, (k, k, w - 2 * k, 5 * k), LABEL, k, align="left")
            _small_text(c, top, (k, k, w - 2 * k, 5 * k), color, k, align="right")
        else:
            _small_text(c, top, (0, k, w, 5 * k), color, k)
        area = (0, head, w, h - head)
    ax, ay, aw, ah = area
    data = list(history or [])
    if value is not None:
        data = data[1:] + [value] if data else [value]
    data = data[-aw:]
    if not rng or not data or ah <= 0:
        return
    lo, hi = rng
    row_colors = [value_color(screen, info, lo + (hi - lo) * i / max(1, ah - 1), rng) for i in range(max(1, ah))]
    # Faint guide line at the middle.
    for x in range(ax, ax + aw, 2):
        c.set(x, ay + ah // 2, (28, 30, 38))
    prev_top = None
    for i, v in enumerate(data):
        if v is None:
            continue
        x = ax + aw - len(data) + i
        f = max(0.0, min(1.0, (v - lo) / (hi - lo)))
        hgt = max(1, int(round(f * (ah - 1))) + 1)
        col = value_color(screen, info, v, rng)
        top_y = ay + ah - hgt
        for yy in range(top_y, ay + ah):
            # Each row takes the colour of the value at its height: a soft heat map under the line.
            rf = (ay + ah - 1 - yy) / max(1, ah - 1)
            depth = (yy - top_y) / max(1, ah)
            c.set(x, yy, cscale(row_colors[min(len(row_colors) - 1, int(rf * (len(row_colors) - 1) + 0.5))], 0.78 - 0.38 * depth))
        # A bright line on top, joined to the previous column.
        y1 = top_y
        ya, yb = (y1, y1) if prev_top is None else (min(y1, prev_top), max(y1, prev_top))
        for yy in range(ya, yb + 1):
            if yy == y1 or prev_top is not None:
                c.set(x, yy, lerp(col, WHITE, 0.25))
        prev_top = y1


def _draw_gauge(c: Canvas, screen: dict[str, Any], info: dict[str, Any], color: RGB, label: str, level: float | None, rng: Any) -> None:
    w, h = c.w, c.h
    k = _k(w, h)
    text, suffix, unit = _value_parts(screen, info)
    side = min(w, h)
    wide = _wide(w, h)
    gx = 0 if wide else (w - side) // 2
    cx, cy = gx + (side - 1) / 2, (h - 1) / 2 + (0 if wide else side * 0.04)
    r = side / 2 - 0.5
    th = max(2.0, r * 0.24)
    sweep = math.radians(135)
    lv = -1.0 if level is None else max(0.0, min(1.0, level))
    color_at = _color_at(screen, info, rng, color)
    for y in range(max(0, int(cy - r - 1)), min(h, int(cy + r + 2))):
        for x in range(max(0, int(cx - r - 1)), min(w, int(cx + r + 2))):
            dx, dy = x - cx, y - cy
            d = math.hypot(dx, dy)
            cov = min(d - (r - th) + 0.5, r + 0.5 - d)
            if cov <= 0:
                continue
            a = math.atan2(dx, -dy)
            if abs(a) > sweep + 0.04:
                continue
            pos = (a + sweep) / (2 * sweep)
            # Soft round ends.
            end = (sweep - abs(a)) * d
            cov = min(cov, end + 0.6, 1.0)
            if cov <= 0:
                continue
            col = color_at(pos) if pos <= lv else TRACK
            c.blend(x, y, col, cov)
    inner = int(2 * (r - th)) - 3
    if wide:
        st_lines = [_Line([(text + suffix, color)], _options(("big", "normal", "small"), k, text + suffix))]
        cap = label or unit.upper()
        if cap and h >= 12:
            st_lines.append(_Line([(cap, LABEL)], _options(("small", "tiny"), k, cap)))
        st = _Stack(st_lines)
        st.fit(w - side - 3, h - 2, 1)
        sw, _ = st.measure()
        x = side + 2 + (w - side - 2 - sw) // 2
        _draw_stack(c, st, x, 1, sw, h - 2, max_gap=3)
        return
    box_h = int(r)
    _fit_value(c, text, suffix, "", color, (int(cx - inner / 2), int(cy - box_h / 2), inner, box_h), k, max_font="big")
    cap = label or unit.upper()
    if cap and side >= 24:
        # The opening at the bottom of the arc holds the caption.
        open_w = int(2 * r * math.sin(math.pi - sweep)) + 4
        cap_h = 5 * k
        _small_text(c, cap, (int(cx - open_w / 2), h - cap_h - max(0, k - 1), open_w, cap_h), LABEL, k)


def _draw_bar(c: Canvas, screen: dict[str, Any], info: dict[str, Any], color: RGB, icon: str | None, label: str, level: float | None, rng: Any) -> None:
    w, h = c.w, c.h
    k = _k(w, h)
    text, suffix, unit = _value_parts(screen, info)
    lv = level if level is not None else 0.0
    color_at = _color_at(screen, info, rng, color)
    if _wide(w, h):
        bar_h = max(3, h // 4)
        st = _Stack([_Line([(text + suffix, color)], _options(("big", "normal", "small"), k, text + suffix))])
        st.fit(w // 3, h - 2, 1)
        sw, _ = st.measure()
        _draw_stack(c, st, 1, 0, sw, h, max_gap=1)
        bx = sw + 4
        cap = label or unit.upper()
        if cap and h >= 14:
            _small_text(c, cap, (bx, 1, w - bx - 1, 5 * k), LABEL, k, align="left")
            _level_bar(c, bx, h - bar_h - 2, w - bx - 1, bar_h, lv, color_at)
        else:
            _level_bar(c, bx, (h - bar_h) // 2, w - bx - 1, bar_h, lv, color_at)
        return
    pad = max(1, k)
    bar_h = max(4, h // 6)
    cap = label or unit.upper()
    head = 0
    if h >= 20:
        x = pad
        if icon:
            x += draw_icon(c, icon, pad, pad, color, scale=k, level=level) + pad
        if cap:
            _small_text(c, cap, (x, pad, w - x - pad, 7 * k), LABEL, k, align="right" if icon else "center")
        head = pad + 7 * k if (icon or cap) else 0
    by = h - pad - bar_h - (2 * k if h >= 24 else 0)
    _level_bar(c, pad, by, w - 2 * pad, bar_h, lv, color_at)
    # Tick marks under the bar at 0, 50 and 100 %.
    if h >= 24:
        for f in (0.0, 0.5, 1.0):
            tx = pad + round(f * (w - 2 * pad - 1))
            c.fill_rect(tx, by + bar_h + 1, 1, k, (90, 95, 110))
    top = head + (1 if head else 0)
    _fit_value(c, text, suffix, "" if cap == unit.upper() else unit, color, (0, top, w, by - top - 1), k)


def render_screen(
    hass: HomeAssistant | None,
    screen: dict[str, Any],
    w: int = 32,
    h: int = 32,
    *,
    history: list[float | None] | None = None,
    bg: RGB = BLACK,
) -> Canvas:
    """One Home screen as a canvas."""
    info = read(hass, screen)
    c = Canvas(w, h, solid(bg, BLACK))
    style = screen.get("style", "value")
    label = str(screen.get("label") or "").upper()
    icon = pick_icon(screen, info)
    rng = _range(screen, info, history)
    value = info.get("value")
    level = None
    if value is not None and rng:
        level = max(0.0, min(1.0, (value - rng[0]) / (rng[1] - rng[0])))
    elif info.get("on") is not None:
        level = 1.0 if info["on"] else 0.0
    color = value_color(screen, info, rng=rng)
    if not info.get("available", True) and info.get("value") is None and info.get("on") is None:
        color = (120, 120, 130)
    if style == "icon":
        _draw_icon_style(c, screen, info, color, icon, label, level)
    elif style == "graph":
        _draw_graph(c, screen, info, color, label, history, rng)
    elif style == "gauge":
        _draw_gauge(c, screen, info, color, label, level, rng)
    elif style == "bar":
        _draw_bar(c, screen, info, color, icon, label, level, rng)
    else:
        _draw_value(c, screen, info, color, icon, label, level, rng)
    return c


# ------------------------------------------------------------------ history
async def history_buckets(hass: HomeAssistant, screen: dict[str, Any], buckets: int = 32) -> list[float | None]:
    """Mean value per time slot over the last `hours` (oldest first); [] without the recorder."""
    if "recorder" not in hass.config.components:
        return []
    try:
        from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415
    except ImportError:
        return []
    buckets = max(4, int(buckets))
    hours = max(1.0, min(168.0, float(screen.get("hours", 24) or 24)))
    end = dt_util.utcnow()
    start = end - timedelta(hours=hours)
    eid = screen["entity"]
    attr = screen.get("attribute") or {"weather": "temperature", "climate": "current_temperature"}.get(eid.split(".")[0], "")
    try:
        result = await get_instance(hass).async_add_executor_job(
            lambda: history.state_changes_during_period(
                hass, start, end, eid, no_attributes=not attr, include_start_time_state=True
            )
        )
    except Exception as err:  # noqa: BLE001 - a graph is optional
        _LOGGER.debug("history for %s failed: %s", eid, err)
        return []
    states = result.get(eid, [])
    width = (end - start) / buckets
    sums = [0.0] * buckets
    counts = [0] * buckets
    last: float | None = None
    for st in states:
        v = _num(st.attributes.get(attr) if attr else st.state)
        if v is None:
            continue
        i = int((max(st.last_updated, start) - start) / width)
        if 0 <= i < buckets:
            sums[i] += v
            counts[i] += 1
    out: list[float | None] = []
    for i in range(buckets):
        if counts[i]:
            last = sums[i] / counts[i]
        out.append(last)
    return out


def _needs_history(screen: dict[str, Any]) -> bool:
    return screen.get("style") in ("graph", "gauge", "bar") or bool(screen.get("bar")) or screen.get("color") == "scale"


def _graph_width(screen: dict[str, Any], w: int, h: int) -> int:
    return w if not _wide(w, h) else max(8, w - w // 3)


# ------------------------------------------------------------------ source
async def home_source(hass: HomeAssistant, action: dict[str, Any], w: int = 32, h: int = 32) -> AsyncIterator[Show]:
    """Frames for a home action: redraw on state changes, rotate screens every `seconds`."""
    from homeassistant.helpers.event import async_track_state_change_event  # noqa: PLC0415

    screens = validate_home(action)["screens"]
    per = max(3.0, float(action.get("seconds", 10) or 10))
    bg = solid(action.get("background"), BLACK)
    wake = asyncio.Event()
    current = {"entity": screens[0]["entity"]}

    @callback
    def changed(event: Event) -> None:
        if event.data.get("entity_id") == current["entity"]:
            wake.set()

    unsub = async_track_state_change_event(hass, list({s["entity"] for s in screens}), changed)
    cache: dict[int, tuple[float, list[float | None]]] = {}
    try:
        idx = 0
        shown_at = monotonic()
        last_frame_at = 0.0
        while True:
            screen = screens[idx]
            current["entity"] = screen["entity"]
            history = None
            if _needs_history(screen):
                hours = float(screen.get("hours", 24) or 24)
                buckets = _graph_width(screen, w, h)
                fresh = cache.get(idx)
                if fresh is None or monotonic() - fresh[0] > max(120.0, hours * 3600 / buckets / 2):
                    cache[idx] = (monotonic(), await history_buckets(hass, screen, buckets))
                history = cache[idx][1]
            since = monotonic() - last_frame_at
            if since < MIN_GAP:
                await asyncio.sleep(MIN_GAP - since)
            frame = render_screen(hass, screen, w, h, history=history, bg=bg).to_bytes()
            wake.clear()
            last_frame_at = monotonic()
            if len(screens) > 1:
                hold = max(0.5, per - (monotonic() - shown_at))
            else:
                hold = 60.0 if history is not None else 300.0
            yield Show(frame, hold, wake)
            if len(screens) > 1 and monotonic() - shown_at >= per - 0.05:
                idx = (idx + 1) % len(screens)
                shown_at = monotonic()
    finally:
        unsub()


async def preview_home(hass: HomeAssistant, action: dict[str, Any], w: int = 32, h: int = 32) -> list[bytes]:
    """One frame per screen (with history where the screen uses it)."""
    bg = solid(action.get("background"), BLACK)
    frames: list[bytes] = []
    for screen in validate_home(action)["screens"]:
        history = await history_buckets(hass, screen, _graph_width(screen, w, h)) if _needs_history(screen) else None
        frames.append(render_screen(hass, screen, w, h, history=history, bg=bg).to_bytes())
    return frames


# ------------------------------------------------------------------ service
HOME_SCHEMA = vol.Schema(
    {
        vol.Optional("panel"): cv.string,
        vol.Required("entity"): cv.entity_ids,
        vol.Optional("style", default="value"): vol.In(list(STYLES)),
        vol.Optional("label"): cv.string,
        vol.Optional("icon", default="auto"): vol.In(["auto", "none", *ICON_NAMES]),
        vol.Optional("color", default="auto"): cv.string,
        vol.Optional("min"): vol.Coerce(float),
        vol.Optional("max"): vol.Coerce(float),
        vol.Optional("bar", default=False): cv.boolean,
        vol.Optional("hours", default=24): vol.All(vol.Coerce(float), vol.Range(1, 168)),
        vol.Optional("seconds", default=10): vol.All(vol.Coerce(float), vol.Range(3, 3600)),
        vol.Optional("background"): cv.string,
        vol.Optional("duration"): vol.All(vol.Coerce(float), vol.Range(1, 7 * 86400)),
    },
    extra=vol.ALLOW_EXTRA,
)


def action_from_service(data: dict[str, Any]) -> dict[str, Any]:
    screens = []
    entities = data["entity"] if isinstance(data["entity"], list) else [data["entity"]]
    for eid in entities:
        s = {k: data[k] for k in ("style", "icon", "color", "bar", "hours") if k in data}
        s["entity"] = eid
        for k in ("min", "max", "label"):
            if k in data:
                s[k] = data[k]
        screens.append(s)
    action: dict[str, Any] = {"type": "home", "screens": screens, "seconds": data.get("seconds", 10)}
    if data.get("background"):
        action["background"] = data["background"]
    return validate_home(action)


__all__ = [
    "HOME_SCHEMA",
    "STYLES",
    "action_from_service",
    "home_source",
    "preview_home",
    "render_screen",
    "validate_home",
    "value_color",
]
