"""AI usage screens: Claude and Codex plan limits (from Agent Cube) and API spend.

Agent Cube on the PC publishes sensor.agent_cube_claude / sensor.agent_cube_codex
(state = 5-hour limit %, attributes five_hour_pct, week_pct, *_reset, status).
API spend comes from a sensor in USD whose attributes list `sources` with
`kind: "api"`, `month` and `today` / `today_est` (the Hosting dashboard's cost sensor).

  {"type": "ai", "pages": ["claude", "codex", "both", "spend"], "seconds": 8}
  "both" = Claude and Codex on one screen: 5-hour bar over weekly bar for each.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from time import monotonic
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .canvas import BLACK, RGB, Canvas, lerp, solid
from .font import text_width
from .render import draw_text
from .show import Show

PAGES = ("claude", "codex", "both", "spend")
DEFAULT_PAGES = ("claude", "codex", "spend")
DEFAULT_ENTITIES = {
    "claude": "sensor.agent_cube_claude",
    "codex": "sensor.agent_cube_codex",
    "spend": "sensor.koszty_api_w_tym_miesiacu",
}
TITLES = {"claude": "CLAUDE", "codex": "CODEX", "spend": "API"}
ACCENT: dict[str, RGB] = {"claude": (230, 120, 80), "codex": (110, 190, 255), "spend": (255, 200, 60)}
GREY: RGB = (120, 124, 140)
LABEL: RGB = (200, 202, 212)
TRACK: RGB = (34, 36, 46)
STATUS: dict[str, RGB] = {"working": (40, 220, 90), "waiting": (255, 170, 0), "idle": (90, 95, 110), "off": (50, 52, 62)}
USAGE_STOPS: list[tuple[float, RGB]] = [(0, (40, 210, 90)), (50, (170, 220, 40)), (70, (255, 200, 0)), (85, (255, 110, 0)), (100, (255, 30, 30))]
SWAP_S = 4.0  # labels alternate between the limit name and the time to its reset
MIN_GAP = 1.0


def validate_ai(action: dict[str, Any]) -> dict[str, Any]:
    pages = action.get("pages") or list(DEFAULT_PAGES)
    if not isinstance(pages, list) or not pages or any(p not in PAGES for p in pages):
        raise ValueError(f"AI pages must be some of {', '.join(PAGES)}")
    action["pages"] = list(dict.fromkeys(pages))
    for key in DEFAULT_ENTITIES:
        eid = action.get(f"{key}_entity")
        if eid is not None and "." not in str(eid):
            raise ValueError(f"{key}_entity must be an entity id")
    return action


def _entity(action: dict[str, Any], page: str) -> str:
    return str(action.get(f"{page}_entity") or DEFAULT_ENTITIES[page])


def _entities(action: dict[str, Any], page: str) -> list[str]:
    return [_entity(action, "claude"), _entity(action, "codex")] if page == "both" else [_entity(action, page)]


def _usage_color(pct: float) -> RGB:
    stops = USAGE_STOPS
    if pct <= stops[0][0]:
        return stops[0][1]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if pct <= b:
            return lerp(ca, cb, (pct - a) / (b - a))
    return stops[-1][1]


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def _until(iso: Any, now: datetime) -> str:
    """Time left to a reset: 2:14, 45M, 3D 4H."""
    if not iso:
        return ""
    when = dt_util.parse_datetime(str(iso))
    if when is None:
        return ""
    s = (when - now).total_seconds()
    if s <= 0:
        return "NOW"
    if s >= 86400:
        d, hrs = int(s // 86400), int(s % 86400 // 3600)
        return f"{d}D {hrs}H" if hrs and d < 10 else f"{d}D"
    if s >= 3600:
        return f"{int(s // 3600)}:{int(s % 3600 // 60):02d}"
    return f"{max(1, int(s // 60))}M"


def _bar(c: Canvas, x0: int, y0: int, bw: int, bh: int, pct: float) -> None:
    fill = max(0.0, min(100.0, pct)) / 100.0 * bw
    for x in range(bw):
        col = _usage_color((x + 0.5) / bw * 100.0) if x < int(fill) else TRACK
        if x == int(fill) and fill - int(fill) > 0.05:
            col = lerp(TRACK, _usage_color((x + 0.5) / bw * 100.0), fill - int(fill))
        for y in range(bh):
            if bh >= 3 and (x in (0, bw - 1)) and (y in (0, bh - 1)):
                continue
            c.set(x0 + x, y0 + y, col)


def _right(c: Canvas, text: str, font: str, x_end: int, y: int, color: RGB, k: int) -> int:
    w = text_width(text, font, k)
    draw_text(c, text, font, x_end - w, y, color, scale=k)
    return w


def _header(c: Canvas, page: str, k: int, status: str | None = None, extra: str = "") -> None:
    draw_text(c, TITLES[page], "small", 0, 0, ACCENT[page], scale=k)
    if status:
        col = STATUS.get(status, STATUS["off"])
        c.fill_rect(c.w - 3 * k, k, 3 * k, 3 * k, col)
    elif extra and text_width(TITLES[page], "small", k) + text_width(extra, "small", k) + 2 * k <= c.w:
        _right(c, extra, "small", c.w, 0, GREY, k)


def _limit_page(c: Canvas, page: str, attrs: dict[str, Any] | None, k: int, now: datetime, swap: bool) -> None:
    status = (attrs or {}).get("status")
    _header(c, page, k, status or "off")
    rows = []
    if attrs:
        for label, key in (("5H", "five_hour"), ("WK", "week")):
            pct = _num(attrs.get(f"{key}_pct"))
            if pct is not None:
                rows.append((label, pct, _until(attrs.get(f"{key}_reset"), now)))
    if len(rows) == 1:
        # Weekly limit only (the 5-hour window is gone on current plans): one big number.
        _label, pct, reset = rows[0]
        val = f"{round(pct):d}%"
        font = next(f for f in ("big", "normal", "small") if text_width(val, f, k) <= c.w)
        draw_text(c, val, font, (c.w - text_width(val, font, k)) // 2, 7 * k, _usage_color(pct), scale=k)
        _bar(c, 0, 20 * k, c.w, 4 * k, pct)
        line = f"WK {reset}" if reset and text_width(f"WK {reset}", "small", k) <= c.w else (reset or "WEEK")
        draw_text(c, line, "small", (c.w - text_width(line, "small", k)) // 2, 26 * k, GREY, scale=k)
        return
    if not rows:
        draw_text(c, "NO DATA", "small", 0, 12 * k, GREY, scale=k)
        draw_text(c, "AGENT", "tiny", 0, 20 * k, (70, 72, 85), scale=k)
        draw_text(c, "CUBE", "tiny", 0, 26 * k, (70, 72, 85), scale=k)
        return
    y = 7 * k
    for label, pct, reset in rows[:2]:
        left = reset if swap and reset else label
        val = f"{round(pct):d}%"
        font = "normal" if text_width(val, "normal", k) + text_width(left, "small", k) + 2 * k <= c.w else "small"
        draw_text(c, left, "small", 0, y + 2 * k, GREY if left != label else LABEL, scale=k)
        _right(c, val, font, c.w, y if font == "normal" else y + 2 * k, _usage_color(pct), k)
        _bar(c, 0, y + 9 * k, c.w, 3 * k, pct)
        y += 13 * k


def _both_half(c: Canvas, page: str, attrs: dict[str, Any] | None, y0: int, k: int) -> None:
    """One agent in 16 rows: name + status dot, then the 5-hour bar and the weekly bar with their numbers."""
    draw_text(c, TITLES[page], "small", 0, y0, ACCENT[page], scale=k)
    status = (attrs or {}).get("status") or "off"
    c.fill_rect(c.w - 3 * k, y0 + k, 3 * k, 3 * k, STATUS.get(status, STATUS["off"]))
    five = _num((attrs or {}).get("five_hour_pct"))
    week = _num((attrs or {}).get("week_pct"))
    if five is None:
        # Weekly only: a large number with a thick bar beside it.
        val = "-" if week is None else f"{round(week):d}%"
        col = GREY if week is None else _usage_color(week)
        nw = draw_text(c, val, "normal", 0, y0 + 7 * k, col, scale=k)
        bx = max(nw, text_width("88%", "normal", k)) + 2 * k
        _bar(c, bx, y0 + 9 * k, c.w - bx, 4 * k, week or 0.0)
        return
    num_w = text_width("100", "small", k)
    bar_w = c.w - num_w - 2 * k
    for i, key in enumerate(("five_hour", "week")):
        y = y0 + (5 + 5 * i) * k
        pct = _num((attrs or {}).get(f"{key}_pct"))
        _bar(c, 0, y + k, bar_w, 3 * k, pct or 0.0)
        txt = "-" if pct is None else f"{round(pct):d}"
        _right(c, txt, "small", c.w, y, GREY if pct is None else _usage_color(pct), k)


def _money(v: float) -> str:
    if v >= 1000:
        return f"{v / 1000:.1f}K"
    if v >= 100:
        return f"{v:.0f}"
    return f"{v:.0f}" if v >= 10 else f"{v:.1f}"


def _spend_page(c: Canvas, attrs: dict[str, Any] | None, state: Any, k: int) -> None:
    total = _num(state)
    apis = [s for s in (attrs or {}).get("sources") or [] if isinstance(s, dict) and s.get("kind") == "api"]
    today = sum((_num(s.get("today")) or _num(s.get("today_est")) or 0.0) for s in apis)
    _header(c, "spend", k, None, f"+{today:.2f}" if apis else "")
    if total is None:
        draw_text(c, "NO DATA", "small", 0, 12 * k, GREY, scale=k)
        return
    big = _money(total)
    for font in ("big", "normal", "small"):
        if text_width(big, font, k) <= c.w:
            break
    tw = text_width(big, font, k)
    draw_text(c, big, font, (c.w - tw) // 2, 7 * k, ACCENT["spend"], scale=k)
    y = 21 * k
    colors = {"anthropic": ACCENT["claude"], "openai": (60, 210, 160)}
    for s in sorted(apis, key=lambda s: -(_num(s.get("month")) or 0))[:2]:
        name = str(s.get("name") or s.get("id") or "?")
        short = {"anthropic": "ANT", "openai": "OAI"}.get(name.lower(), name[:3].upper())
        col = colors.get(name.lower(), LABEL)
        draw_text(c, short, "small", 0, y, col, scale=k)
        _right(c, _money(_num(s.get("month")) or 0.0), "small", c.w, y, LABEL, k)
        y += 6 * k


def render_ai(hass: HomeAssistant | None, action: dict[str, Any], page: str, w: int = 32, h: int = 32, *, swap: bool = False) -> Canvas:
    k = max(1, min(w, h) // 32)
    c = Canvas(w, h, solid(action.get("background"), BLACK))
    st = hass.states.get(_entity(action, page)) if hass is not None and page != "both" else None
    attrs = dict(st.attributes) if st is not None and st.state not in ("unavailable",) else None
    if page == "both":
        for i, agent in enumerate(("claude", "codex")):
            s = hass.states.get(_entity(action, agent)) if hass is not None else None
            a = dict(s.attributes) if s is not None and s.state != "unavailable" else None
            _both_half(c, agent, a, i * 16 * k, k)
    elif page == "spend":
        _spend_page(c, attrs, st.state if st is not None else None, k)
    else:
        _limit_page(c, page, attrs, k, dt_util.now(), swap)
    return c


async def ai_source(hass: HomeAssistant, action: dict[str, Any], w: int = 32, h: int = 32) -> AsyncIterator[Show]:
    """Rotate the pages every `seconds`; redraw on changes; limit labels alternate with reset times."""
    from homeassistant.helpers.event import async_track_state_change_event  # noqa: PLC0415

    pages = validate_ai(action)["pages"]
    per = max(3.0, float(action.get("seconds", 8) or 8))
    wake = asyncio.Event()
    entities = {e for p in pages for e in _entities(action, p)}

    @callback
    def changed(event: Event) -> None:
        wake.set()

    unsub = async_track_state_change_event(hass, list(entities), changed)
    try:
        idx, shown_at, last = 0, monotonic(), 0.0
        while True:
            page = pages[idx]
            since = monotonic() - last
            if since < MIN_GAP:
                await asyncio.sleep(MIN_GAP - since)
            swap = page in ("claude", "codex") and int((monotonic() - shown_at) // SWAP_S) % 2 == 1
            frame = render_ai(hass, action, page, w, h, swap=swap).to_bytes()
            wake.clear()
            last = monotonic()
            left = per - (monotonic() - shown_at) if len(pages) > 1 else 3600.0
            hold = min(left, SWAP_S - (monotonic() - shown_at) % SWAP_S) if page in ("claude", "codex") else left
            yield Show(frame, max(0.5, hold), wake)
            if len(pages) > 1 and monotonic() - shown_at >= per - 0.05:
                idx = (idx + 1) % len(pages)
                shown_at = monotonic()
    finally:
        unsub()


def preview_ai(hass: HomeAssistant | None, action: dict[str, Any], w: int = 32, h: int = 32) -> list[bytes]:
    frames = []
    for p in validate_ai(action)["pages"]:
        frames.append(render_ai(hass, action, p, w, h).to_bytes())
        if p in ("claude", "codex"):
            frames.append(render_ai(hass, action, p, w, h, swap=True).to_bytes())
    return frames


__all__ = ["PAGES", "ai_source", "preview_ai", "render_ai", "validate_ai"]
