"""Actions → frame sources.

An *action* is a small JSON-able dict that says what to show; services, the
library, playlists, the schedule and the page all use the same format (see the
README). A source is an async generator of Show steps for a panel of w x h.

Some actions are not frame sources but panel commands (stored GIF slots, the
panel's own clock and scoreboard, playlists, off); the engine runs those.
Animations, gallery animations, effects and scrolling text can also be *baked*
into a GIF that the panel loops by itself (``"playback": "native"``).
"""

from __future__ import annotations

import asyncio
import io
import logging
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from .canvas import BLACK, RAINBOW, WHITE, Canvas, fit_frame, frame_from_b64, frame_to_b64, parse_color, solid
from .const import DEFAULT_SIZE, DOMAIN, MAX_FPS, MAX_SLOT, NATIVE_CLOCK_STYLES
from .effects import bake, make_effect, preview_frames
from .fetch import camera_image, fetch_image, media_image
from .ai import ai_source, preview_ai, render_ai, validate_ai
from .home import home_source, preview_home, render_screen, validate_home
from .render import (
    CLOCK_STYLES,
    NOWPLAYING_STYLES,
    SECONDS_MODES,
    clock_frame,
    clock_ticks_every_second,
    image_to_frames,
    marquee,
    now_playing_frame,
    parse_target,
    text_pages,
)
from .show import Show

if TYPE_CHECKING:
    from .library import Library

_LOGGER = logging.getLogger(__name__)

ACTION_TYPES = (
    "picture", "animation", "text", "clock", "home", "ai", "live", "effect", "gallery", "nowplaying",
    "camera", "image", "slot", "native_clock", "scoreboard", "scene", "music", "item", "playlist", "off",
)
# Run by the engine as device commands, not as frame sources.
ENGINE_TYPES = ("slot", "native_clock", "scoreboard", "scene", "music", "playlist", "off")
BAKEABLE = ("animation", "gallery", "effect", "text")
MAX_ANIMATION_FRAMES = 300
MAX_SIDE = 512
MAX_BAKE_FRAMES = 120


def monotonic() -> float:
    return time.monotonic()


def library(hass: HomeAssistant) -> Library:
    return hass.data[DOMAIN]["library"]


def default_size(hass: HomeAssistant | None) -> tuple[int, int]:
    """The size of the first panel, for previews and thumbnails."""
    if hass is not None:
        for engine in (hass.data.get(DOMAIN, {}).get("engines") or {}).values():
            return engine.width, engine.height
    return DEFAULT_SIZE


def _color(value: Any, default: Any) -> Any:
    return parse_color(value, default)


def _bg(value: Any) -> tuple[int, int, int]:
    c = parse_color(value, BLACK)
    if c == RAINBOW:
        raise ValueError("the background cannot be rainbow")
    return c  # type: ignore[return-value]


def _size(action: dict[str, Any]) -> tuple[int, int]:
    try:
        w, h = int(action.get("w", 32)), int(action.get("h", 32))
    except (TypeError, ValueError) as err:
        raise ValueError("w and h must be numbers") from err
    if not (1 <= w <= MAX_SIDE and 1 <= h <= MAX_SIDE):
        raise ValueError(f"w and h must be 1-{MAX_SIDE}")
    return w, h


def _frames_for(action: dict[str, Any], w: int, h: int) -> list[bytes]:
    aw, ah = _size(action)
    if action["type"] == "picture":
        raws = [frame_from_b64(action["frame"], aw, ah)]
    else:
        raws = [frame_from_b64(f, aw, ah) for f in action["frames"]]
    return [fit_frame(r, aw, ah, w, h) for r in raws]


def _playback(action: dict[str, Any]) -> str:
    return "native" if action.get("playback") == "native" else "stream"


# ------------------------------------------------------------------ validation
def validate_action(hass: HomeAssistant | None, action: Any) -> dict[str, Any]:
    """Check an action enough to fail early with a readable message; returns a cleaned copy."""
    if not isinstance(action, dict) or action.get("type") not in ACTION_TYPES:
        raise ValueError(f"an action needs a type: one of {', '.join(ACTION_TYPES)}")
    action = dict(action)
    t = action["type"]
    if "playback" in action:
        if t not in BAKEABLE:
            action.pop("playback")
        else:
            action["playback"] = _playback(action)
    if t == "picture":
        w, h = _size(action)
        frame_from_b64(str(action.get("frame") or ""), w, h)
    elif t == "animation":
        w, h = _size(action)
        frames = action.get("frames") or []
        if not isinstance(frames, list) or not 1 <= len(frames) <= MAX_ANIMATION_FRAMES:
            raise ValueError(f"an animation needs 1 to {MAX_ANIMATION_FRAMES} frames")
        for f in frames:
            frame_from_b64(str(f), w, h)
        durations = action.get("durations")
        if durations is None:
            action["durations"] = [500] * len(frames)
        elif not isinstance(durations, list) or len(durations) != len(frames):
            raise ValueError("durations must have one entry (ms) per frame")
        else:
            action["durations"] = [max(20, min(60000, int(d))) for d in durations]
    elif t == "text":
        if not str(action.get("text", "")).strip():
            raise ValueError("the text is empty")
        _color(action.get("color"), WHITE)
        _bg(action.get("background"))
    elif t == "live":
        if not str(action.get("template", "")).strip():
            raise ValueError("the template is empty")
    elif t == "clock":
        if action.get("style", "big") not in CLOCK_STYLES:
            raise ValueError(f"clock style must be one of {', '.join(CLOCK_STYLES)}")
        if action.get("seconds", "off") not in SECONDS_MODES:
            raise ValueError(f"seconds must be one of {', '.join(SECONDS_MODES)}")
        for key in ("hours_color", "minutes_color", "accent_color"):
            _color(action.get(key), WHITE)
        _bg(action.get("background"))
        if action.get("style") == "countdown" and parse_target(action.get("target", ""), dt_util.now()) is None:
            raise ValueError("a countdown needs a target: 2026-12-24, 2026-12-24 18:00, 12-24, 24.12 or 18:30")
    elif t == "home":
        validate_home(action)
    elif t == "ai":
        validate_ai(action)
    elif t == "effect":
        params = action.get("params") or {}
        if not isinstance(params, dict):
            raise ValueError("effect params must be a mapping")
        # Keep only the cleaned settings: an imported file must not carry raw values to the page.
        effect = make_effect(str(action.get("effect", "")), params)
        action["effect"] = effect.id
        action["params"] = effect.settings
    elif t == "gallery":
        from .gallery import get_entry  # noqa: PLC0415

        get_entry(str(action.get("id", "")))
    elif t == "nowplaying":
        if not str(action.get("entity", "")).startswith("media_player."):
            raise ValueError("pick a media player")
        if action.get("style", "art_progress") not in NOWPLAYING_STYLES:
            raise ValueError(f"style must be one of {', '.join(NOWPLAYING_STYLES)}")
    elif t == "camera":
        if not str(action.get("entity", "")).startswith("camera."):
            raise ValueError("pick a camera")
        action["interval"] = max(1.0, min(3600.0, float(action.get("interval", 2) or 2)))
    elif t == "image":
        url = str(action.get("url", "")).strip()
        if not url.lower().startswith(("http://", "https://", "/local/", "/media/")):
            raise ValueError("the image address must start with http://, https://, /local/ or /media/")
        action["interval"] = max(0.0, min(86400.0, float(action.get("interval", 0) or 0)))
    elif t == "slot":
        if not 1 <= int(action.get("slot", 0)) <= MAX_SLOT:
            raise ValueError(f"slot must be 1-{MAX_SLOT}")
    elif t == "native_clock":
        if not 0 <= int(action.get("style", 0)) < NATIVE_CLOCK_STYLES:
            raise ValueError(f"the panel's clock style is 0-{NATIVE_CLOCK_STYLES - 1}")
    elif t == "scoreboard":
        for key in ("p1", "p2"):
            if not 0 <= int(action.get(key, 0)) <= 99:
                raise ValueError("scores are 0-99")
    elif t == "scene":
        if not 1 <= int(action.get("scene", 0)) <= 255:
            raise ValueError("scene must be a number from 1")
        if action.get("speed") is not None and not 0 <= int(action["speed"]) <= 100:
            raise ValueError("scene speed is 0-100")
    elif t == "music":
        if not 1 <= int(action.get("mode", 1)) <= 4:
            raise ValueError("music mode is 1-4")
        if not 1 <= int(action.get("sensitivity", 60)) <= 100:
            raise ValueError("sensitivity is 1-100")
    elif t in ("item", "playlist") and hass is not None:
        lib = library(hass)
        if t == "item":
            lib.item(str(action.get("id", "")))
        else:
            lib.playlist(str(action.get("id", "")))
    return action


def resolve_item(hass: HomeAssistant, action: dict[str, Any]) -> dict[str, Any]:
    """Follow a library item to the action it holds."""
    if action.get("type") == "item":
        return library(hass).item(action["id"])["action"]
    return action


# ---------------------------------------------------------------------- sources
async def action_source(
    hass: HomeAssistant, action: dict[str, Any], w: int, h: int, *, repeat: bool = False
) -> AsyncIterator[Show]:
    """Yield the steps of one action. repeat=True loops finite content forever
    (inside playlists and schedules time decides when it ends)."""
    t = action.get("type")
    if t == "picture":
        yield Show(_frames_for(action, w, h)[0], None)
        return

    if t == "animation":
        frames = _frames_for(action, w, h)
        if len(frames) == 1:
            yield Show(frames[0], None)
            return
        durations = action.get("durations") or [500] * len(frames)
        loops = 0 if repeat else int(action.get("loops", 0) or 0)
        cycle = 0
        while True:
            for frame, ms in zip(frames, durations, strict=False):
                yield Show(frame, max(0.0, float(ms) / 1000.0))
            cycle += 1
            if loops and cycle >= loops:
                return

    if t == "text":
        async for step in _text_source(hass, action, w, h, repeat):
            yield step
        return

    if t in ("clock", "home", "ai", "nowplaying"):
        # These hold state listeners: close them as soon as the job ends.
        if t == "clock":
            inner = _clock_source(hass, action, w, h)
        elif t == "home":
            inner = home_source(hass, action, w, h)
        elif t == "ai":
            inner = ai_source(hass, action, w, h)
        else:
            inner = _nowplaying_source(hass, action, w, h)
        try:
            async for step in inner:
                yield step
        finally:
            await inner.aclose()
        return

    if t == "live":
        async for step in _live_source(hass, action, w, h):
            yield step
        return

    if t == "effect":
        effect = make_effect(action["effect"], action.get("params") or {}, w, h)
        period = 1.0 / min(max(effect.fps, 0.5), MAX_FPS)
        t0 = monotonic()
        while True:
            frame = await hass.async_add_executor_job(effect.render, monotonic() - t0)
            yield Show(frame.to_bytes(), period)

    if t == "gallery":
        from .gallery import get_entry  # noqa: PLC0415

        entry = await hass.async_add_executor_job(get_entry, action["id"], w, h)
        frames = entry["frames"]
        if len(frames) == 1:
            yield Show(frames[0], None)
            return
        loops = 0 if repeat else int(action.get("loops", 0) or 0)
        cycle = 0
        while True:
            for frame, ms in zip(frames, entry["durations"], strict=False):
                yield Show(frame, max(0.0, float(ms) / 1000.0))
            cycle += 1
            if loops and cycle >= loops:
                return

    if t == "camera":
        interval = float(action.get("interval", 2))
        while True:
            try:
                raw = await camera_image(hass, action["entity"])
                frames = await hass.async_add_executor_job(
                    lambda: image_to_frames(raw, w, h, fit=action.get("fit", "cover"), max_frames=1)
                )
                frame = frames[0][0]
            except Exception as err:  # noqa: BLE001 - a camera hiccup must not end the show
                _LOGGER.debug("camera %s: %s", action["entity"], err)
                frame = _message_frame("NO CAM", w, h)
            yield Show(frame, interval)

    if t == "image":
        async for step in _image_source(hass, action, w, h):
            yield step
        return

    if t == "item":
        item = library(hass).item(action["id"])
        async for step in action_source(hass, item["action"], w, h, repeat=repeat):
            yield step
        return

    raise ValueError(f"cannot play an action of type {t!r} here")


def _message_frame(text: str, w: int, h: int) -> bytes:
    pages = text_pages(text, w, h, font="small", color=(120, 120, 120))
    return pages[0].to_bytes()


def _text_options(a: dict[str, Any]) -> dict[str, Any]:
    return {
        "font": a.get("font", "normal"),
        "color": _color(a.get("color"), WHITE),
        "bg": _bg(a.get("background")),
        "scale": max(1, min(4, int(a.get("scale", 1) or 1))),
    }


def _text_mode(a: dict[str, Any], pages: list[Canvas]) -> str:
    mode = a.get("mode", "auto")
    if mode not in ("static", "scroll"):
        mode = "static" if len(pages) == 1 else "scroll"
    return mode


def _scroll_speed(a: dict[str, Any]) -> float:
    try:
        return max(2.0, min(80.0, float(a.get("speed", 16) or 16)))
    except (TypeError, ValueError):
        return 16.0


async def _scroll(frames: list[bytes], speed: float, loops: int) -> AsyncIterator[Show]:
    """Time-based scrolling: the text moves at `speed` px/s however fast the link is."""
    cycle = 0
    while True:
        t0 = monotonic()
        while True:
            index = int((monotonic() - t0) * speed)
            if index >= len(frames):
                break
            yield Show(frames[index], 1.0 / MAX_FPS)
        cycle += 1
        if loops and cycle >= loops:
            return


async def _text_source(hass: HomeAssistant, a: dict[str, Any], w: int, h: int, repeat: bool) -> AsyncIterator[Show]:
    text = str(a.get("text", ""))
    opts = _text_options(a)
    pages = text_pages(text, w, h, **opts)
    mode = _text_mode(a, pages)
    loops = 0 if repeat else int(a.get("loops", 1) or 0)
    if mode == "static":
        if len(pages) == 1:
            yield Show(pages[0].to_bytes(), None)
            return
        hold = max(0.5, float(a.get("hold", 3) or 3))
        cycle = 0
        while True:
            for p in pages:
                yield Show(p.to_bytes(), hold)
            cycle += 1
            if loops and cycle >= loops:
                return
    frames = await hass.async_add_executor_job(lambda: [c.to_bytes() for c in marquee(text, w, h, **opts)])
    async for step in _scroll(frames, _scroll_speed(a), loops):
        yield step


def _clock_options(hass: HomeAssistant | None, a: dict[str, Any]) -> dict[str, Any]:
    lang = a.get("lang") or "auto"
    if lang == "auto":
        lang = "pl" if hass is not None and str(hass.config.language or "").startswith("pl") else "en"
    return {
        "style": a.get("style", "big"),
        "hours_color": _color(a.get("hours_color"), WHITE),
        "minutes_color": _color(a.get("minutes_color"), (255, 200, 0)),
        "accent_color": _color(a.get("accent_color"), (0, 200, 255)),
        "bg": _bg(a.get("background")),
        "seconds": a.get("seconds", "off"),
        "lang": lang,
        "label": str(a.get("label", "") or ""),
    }


def clock_weather(hass: HomeAssistant | None, a: dict[str, Any]) -> dict[str, Any] | None:
    """Condition and temperature for the weather clock (weather entity and/or a temperature sensor)."""
    if hass is None:
        return None
    out: dict[str, Any] = {}
    w = hass.states.get(a.get("weather_entity") or "")
    if w is not None:
        if w.entity_id.startswith("weather."):
            out["condition"] = w.state
            out["temperature"] = w.attributes.get("temperature")
        else:
            out["temperature"] = w.state
    t = hass.states.get(a.get("temperature_entity") or "")
    if t is not None:
        out["temperature"] = t.state
    if out.get("temperature") in ("unknown", "unavailable", None, ""):
        out.pop("temperature", None)
    return out


def clock_now(hass: HomeAssistant | None, a: dict[str, Any], now: Any, w: int, h: int) -> bytes:
    opts = _clock_options(hass, a)
    target = parse_target(a.get("target", ""), now) if opts["style"] == "countdown" else None
    weather = clock_weather(hass, a) if opts["style"] == "weather" else None
    return clock_frame(now, w, h, target=target, weather=weather, **opts).to_bytes()


async def _clock_source(hass: HomeAssistant, a: dict[str, Any], w: int, h: int) -> AsyncIterator[Show]:
    """Redraw on the minute, or every second when the face shows seconds."""
    from homeassistant.helpers.event import async_track_state_change_event  # noqa: PLC0415

    wake: asyncio.Event | None = None
    unsub = None
    watch = [e for e in (a.get("weather_entity"), a.get("temperature_entity")) if e]
    if a.get("style") == "weather" and watch:
        wake = asyncio.Event()

        @callback
        def changed(_event: Any) -> None:
            wake.set()

        unsub = async_track_state_change_event(hass, watch, changed)
    try:
        while True:
            now = dt_util.now()
            frame = clock_now(hass, a, now, w, h)
            target = parse_target(a.get("target", ""), now) if a.get("style") == "countdown" else None
            if wake is not None:
                wake.clear()
            now = dt_util.now()
            if clock_ticks_every_second(a.get("style", "big"), a.get("seconds", "off"), now, target):
                hold = 1.02 - now.microsecond / 1e6
            else:
                hold = 60.3 - now.second - now.microsecond / 1e6
            yield Show(frame, hold, wake)
    finally:
        if unsub is not None:
            unsub()


async def _live_source(hass: HomeAssistant, a: dict[str, Any], w: int, h: int) -> AsyncIterator[Show]:
    tpl = Template(str(a["template"]), hass)
    opts = _text_options(a)
    interval = max(1.0, float(a.get("interval", 30) or 30))
    while True:
        text = str(tpl.async_render(parse_result=False)).strip() or " "
        pages = text_pages(text, w, h, **opts)
        if _text_mode(a, pages) == "scroll":
            frames = await hass.async_add_executor_job(lambda: [c.to_bytes() for c in marquee(text, w, h, **opts)])
            async for step in _scroll(frames, _scroll_speed(a), 1):
                yield step
            continue
        yield Show(pages[0].to_bytes(), interval)


def _media_info(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    st = hass.states.get(entity_id)
    if st is None:
        return {"state": "unavailable"}
    a = st.attributes
    position = a.get("media_position")
    updated = a.get("media_position_updated_at")
    if st.state == "playing" and isinstance(position, (int, float)) and updated is not None:
        try:
            at = updated if not isinstance(updated, str) else dt_util.parse_datetime(updated)
            position = position + (dt_util.utcnow() - at).total_seconds()
        except (TypeError, ValueError):
            pass
    return {
        "state": st.state,
        "title": a.get("media_title") or "",
        "artist": a.get("media_artist") or a.get("media_album_artist") or "",
        "album": a.get("media_album_name") or "",
        "position": position,
        "duration": a.get("media_duration"),
        "picture": a.get("entity_picture"),
    }


def _open_art(raw: bytes | None) -> Any:
    if not raw:
        return None
    from PIL import Image  # noqa: PLC0415

    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
        return img.convert("RGB")
    except Exception:  # noqa: BLE001 - not every cover is a picture we can read
        return None


async def _nowplaying_source(hass: HomeAssistant, a: dict[str, Any], w: int, h: int) -> AsyncIterator[Show]:
    from homeassistant.helpers.event import async_track_state_change_event  # noqa: PLC0415

    entity = a["entity"]
    style = a.get("style", "art_progress")
    moving = style in ("art_title", "vinyl", "bars")
    wake = asyncio.Event()

    @callback
    def changed(_event: Any) -> None:
        wake.set()

    unsub = async_track_state_change_event(hass, [entity], changed)
    art_key: Any = object()
    art = None
    t0 = monotonic()
    try:
        while True:
            wake.clear()
            info = _media_info(hass, entity)
            if info.get("picture") != art_key:
                art_key = info.get("picture")
                raw = await media_image(hass, entity) if art_key else None
                art = await hass.async_add_executor_job(_open_art, raw)
            frame = await hass.async_add_executor_job(
                lambda: now_playing_frame(info, art, w, h, style=style, t=monotonic() - t0)
            )
            playing = info.get("state") == "playing"
            hold = 1.0 / MAX_FPS if moving and playing else 2.0 if playing else 30.0
            yield Show(frame.to_bytes(), hold, wake)
    finally:
        unsub()


async def _image_source(hass: HomeAssistant, a: dict[str, Any], w: int, h: int) -> AsyncIterator[Show]:
    interval = float(a.get("interval", 0) or 0)
    while True:
        started = monotonic()
        try:
            raw = await fetch_image(hass, url=a["url"])
            frames = await hass.async_add_executor_job(
                lambda: image_to_frames(raw, w, h, fit=a.get("fit", "contain"), max_frames=MAX_ANIMATION_FRAMES)
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("image %s: %s", a["url"], err)
            frames = [(_message_frame("NO IMAGE", w, h), 1000)]
        if len(frames) == 1:
            yield Show(frames[0][0], interval if interval else None)
            if not interval:
                return
            continue
        # An animated picture: play it until the next refresh (or forever).
        while not interval or monotonic() - started < interval:
            for frame, ms in frames:
                yield Show(frame, ms / 1000.0)


# ------------------------------------------------------------------- baking
def bake_action(hass: HomeAssistant | None, action: dict[str, Any], w: int, h: int) -> tuple[list[bytes], list[int]]:
    """Frames + durations (ms) of one loop of a bakeable action, for a GIF the panel plays itself.

    Runs in an executor (rendering can take a moment)."""
    t = action["type"]
    if t == "animation":
        return _frames_for(action, w, h), [int(d) for d in action["durations"]]
    if t == "gallery":
        from .gallery import get_entry  # noqa: PLC0415

        entry = get_entry(action["id"], w, h)
        return list(entry["frames"]), list(entry["durations"])
    if t == "effect":
        effect = make_effect(action["effect"], action.get("params") or {}, w, h)
        return bake(effect, MAX_BAKE_FRAMES)
    if t == "text":
        opts = _text_options(action)
        pages = text_pages(str(action.get("text", "")), w, h, **opts)
        if _text_mode(action, pages) == "static":
            hold = int(max(0.5, float(action.get("hold", 3) or 3)) * 1000)
            return [p.to_bytes() for p in pages], [hold] * len(pages)
        frames = [c.to_bytes() for c in marquee(str(action.get("text", "")), w, h, **opts)]
        step_ms = max(20, round(1000 / _scroll_speed(action)))
        if len(frames) > MAX_BAKE_FRAMES * 4:
            raise ValueError("this text is too long to store on the panel; play it live")
        return frames, [step_ms] * len(frames)
    raise ValueError(f"{t} cannot be stored on the panel")


# ----------------------------------------------------------------- previews
def thumbnail_frame(hass: HomeAssistant | None, action: dict[str, Any], w: int, h: int) -> bytes:
    """One representative frame for library cards and schedule views."""
    t = action.get("type")
    try:
        if t in ("picture", "animation"):
            return _frames_for(action, w, h)[0]
        if t == "text":
            return text_pages(str(action.get("text", "")), w, h, **_text_options(action))[0].to_bytes()
        if t == "clock":
            return clock_now(hass, action, dt_util.now(), w, h)
        if t == "home":
            return render_screen(hass, action["screens"][0], w, h, bg=_bg(action.get("background"))).to_bytes()
        if t == "ai":
            return render_ai(hass, action, validate_ai(action)["pages"][0], w, h).to_bytes()
        if t == "effect":
            effect = make_effect(action["effect"], action.get("params") or {}, w, h, seed=7)
            return effect.render(2.0).to_bytes()
        if t == "gallery":
            from .gallery import get_entry  # noqa: PLC0415

            return get_entry(action["id"], w, h)["frames"][0]
        if t == "item" and hass is not None:
            return thumbnail_frame(hass, library(hass).item(action["id"])["action"], w, h)
        if t == "nowplaying":
            info = _media_info(hass, action["entity"]) if hass is not None else {"state": "idle"}
            return now_playing_frame(info, None, w, h, style=action.get("style", "art_progress")).to_bytes()
        labels = {
            "live": "{ }", "camera": "CAM", "image": "IMG", "slot": f"GIF {action.get('slot', '')}",
            "native_clock": "CLOCK", "scoreboard": f"{action.get('p1', 0)}:{action.get('p2', 0)}",
            "scene": f"S{action.get('scene', '')}", "music": "MIC",
            "playlist": "LIST", "off": "OFF",
        }
        if t in labels:
            return text_pages(labels[t], w, h, font="small", color=(170, 170, 170))[0].to_bytes()
    except Exception as err:  # noqa: BLE001 - a thumbnail must never break saving
        _LOGGER.debug("thumbnail of %s: %s", t, err)
    return bytes(w * h * 3)


def thumbnail(hass: HomeAssistant | None, action: dict[str, Any]) -> dict[str, Any]:
    w, h = default_size(hass)
    return {"thumb": frame_to_b64(thumbnail_frame(hass, action, w, h)), "w": w, "h": h}


async def preview_action(
    hass: HomeAssistant, action: dict[str, Any], count: int = 60, size: tuple[int, int] | None = None
) -> dict[str, Any]:
    """Frames (base64) + durations (ms) that show roughly what an action looks like."""
    action = validate_action(hass, action)
    w, h = size or default_size(hass)
    t = action["type"]
    if t == "item":
        action = library(hass).item(action["id"])["action"]
        t = action["type"]
    out: dict[str, Any] = {"type": t, "w": w, "h": h, "native": False, "streamed": False}

    def done(frames: list[bytes], durations: list[int], **extra: Any) -> dict[str, Any]:
        return out | extra | {"frames": [frame_to_b64(f) for f in frames], "durations": durations}

    if t in ENGINE_TYPES or t in ("camera", "image"):
        if t in ("camera", "image"):
            try:
                if t == "camera":
                    raw = await camera_image(hass, action["entity"])
                else:
                    raw = await fetch_image(hass, url=action["url"])
                frames = await hass.async_add_executor_job(
                    lambda: image_to_frames(raw, w, h, fit=action.get("fit", "cover" if t == "camera" else "contain"), max_frames=count)
                )
                return done([f for f, _ in frames], [ms for _, ms in frames], streamed=True)
            except Exception as err:  # noqa: BLE001
                raise ValueError(f"could not load the picture: {err}") from err
        return done([thumbnail_frame(hass, action, w, h)], [1000], native=True)
    if t == "effect":
        effect = make_effect(action["effect"], action.get("params") or {}, w, h, seed=11)
        frames = await hass.async_add_executor_job(preview_frames, effect, count)
        ms = int(1000 / min(effect.fps, MAX_FPS))
        return done(frames, [ms] * len(frames), streamed=True)
    if t == "home":
        frames = await preview_home(hass, action, w, h)
        return done(frames, [2500] * len(frames))
    if t == "ai":
        frames = preview_ai(hass, action, w, h)
        return done(frames, [2000] * len(frames))
    if t == "clock":
        now = dt_util.now()
        target = parse_target(action.get("target", ""), now) if action.get("style") == "countdown" else None
        if clock_ticks_every_second(action.get("style", "big"), action.get("seconds", "off"), now, target):
            frames = [clock_now(hass, action, now + timedelta(seconds=k), w, h) for k in range(12)]
            return done(frames, [1000] * len(frames), streamed=True)
        return done([clock_now(hass, action, now, w, h)], [1000])
    if t == "nowplaying":
        info = _media_info(hass, action["entity"])
        art = None
        if info.get("picture"):
            art = await hass.async_add_executor_job(_open_art, await media_image(hass, action["entity"]))
        style = action.get("style", "art_progress")
        frames = await hass.async_add_executor_job(
            lambda: [now_playing_frame(info, art, w, h, style=style, t=k * 0.15).to_bytes() for k in range(min(count, 40))]
        )
        return done(frames, [150] * len(frames), streamed=True)
    if t == "text":
        opts = _text_options(action)
        pages = text_pages(str(action.get("text", "")), w, h, **opts)
        if _text_mode(action, pages) == "static":
            hold = int(max(0.5, float(action.get("hold", 3) or 3)) * 1000)
            return done([p.to_bytes() for p in pages], [hold] * len(pages))
        frames = await hass.async_add_executor_job(
            lambda: [c.to_bytes() for c in marquee(str(action.get("text", "")), w, h, **opts)]
        )
        step_ms = max(20, round(1000 / _scroll_speed(action)))
        return done(frames[: count * 4], [step_ms] * min(len(frames), count * 4), streamed=True)
    if t == "live":
        tpl = Template(str(action["template"]), hass)
        text = str(tpl.async_render(parse_result=False)).strip() or " "
        return done([text_pages(text, w, h, **_text_options(action))[0].to_bytes()], [1000], streamed=True)
    if t == "gallery":
        from .gallery import get_entry  # noqa: PLC0415

        entry = await hass.async_add_executor_job(get_entry, action["id"], w, h)
        return done(list(entry["frames"]), list(entry["durations"]))
    # picture, animation
    frames = _frames_for(action, w, h)
    durations = [int(d) for d in action.get("durations", [1000])] if t == "animation" else [1000]
    return done(frames, durations)
