"""Websocket API for the page (all commands are pixel_studio/<name>)."""

from __future__ import annotations

import base64
from datetime import timedelta
from functools import wraps
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send

from .drivers import DRIVERS, DriverError, create as create_driver
from .canvas import NAMED, PALETTES, frame_from_b64, frame_to_b64, to_hex
from .const import DOMAIN, MAX_SLOT, NATIVE_CLOCK_STYLES, ORIENTATIONS
from .effects import CATEGORIES as EFFECT_CATEGORIES, effect_list, make_effect, preview_frames
from .fetch import fetch_image
from .font import FONTS
from .gallery import CATEGORIES as GALLERY_CATEGORIES, gallery_list
from .home import STYLES as HOME_STYLES
from .library import MAX_ITEMS, SIGNAL_LIBRARY
from .render import CLOCK_STYLES, NOWPLAYING_STYLES, SECONDS_MODES, image_to_frames
from .scheduler import SIGNAL_SCHEDULE
from .sources import default_size, preview_action, thumbnail_frame, validate_action

PANEL = vol.Optional("panel")
ANY_PANEL = vol.Any(str, None)


def _guard(func):
    """Turn expected errors into a websocket error message."""

    @wraps(func)
    async def wrapper(hass: HomeAssistant, connection, msg) -> None:
        try:
            result = await func(hass, connection, msg)
        except (ValueError, ServiceValidationError, KeyError, DriverError, HomeAssistantError) as err:
            connection.send_error(msg["id"], "invalid", str(err).strip("'\""))
            return
        connection.send_result(msg["id"], result)

    return wrapper


def _engine(hass: HomeAssistant, panel: str | None):
    from . import resolve_engine  # noqa: PLC0415

    return resolve_engine(hass, panel)


def _engines(hass: HomeAssistant):
    from . import engines  # noqa: PLC0415

    return engines(hass)


def _size(hass: HomeAssistant, panel: str | None) -> tuple[int, int]:
    if panel or _engines(hass):
        try:
            engine = _engine(hass, panel)
            return engine.width, engine.height
        except ServiceValidationError:
            pass
    return default_size(hass)


def _lib(hass):
    return hass.data[DOMAIN]["library"]


def _sched(hass):
    return hass.data[DOMAIN]["scheduler"]


# ------------------------------------------------------------------ overview
@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/info"})
@callback
def ws_info(hass: HomeAssistant, connection, msg) -> None:
    from . import VERSION  # noqa: PLC0415

    connection.send_result(
        msg["id"],
        {
            "version": VERSION,
            "panels": [e.snapshot() for e in _engines(hass).values()],
            "fonts": list(FONTS),
            "colors": {name: to_hex(c) for name, c in NAMED.items() if name not in ("off", "none")},
            "palettes": {name: [to_hex(c) for c in stops] for name, stops in PALETTES.items()},
            "clock_styles": CLOCK_STYLES,
            "seconds_modes": SECONDS_MODES,
            "nowplaying_styles": NOWPLAYING_STYLES,
            "home_styles": list(HOME_STYLES),
            "max_slot": MAX_SLOT,
            "native_clock_styles": NATIVE_CLOCK_STYLES,
            "orientations": list(ORIENTATIONS),
            "categories": EFFECT_CATEGORIES,
        },
    )


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/subscribe", PANEL: ANY_PANEL})
@callback
def ws_subscribe(hass: HomeAssistant, connection, msg) -> None:
    try:
        engine = _engine(hass, msg.get("panel"))
    except ServiceValidationError as err:
        connection.send_error(msg["id"], "not_found", str(err))
        return

    @callback
    def push() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], engine.snapshot()))

    connection.subscriptions[msg["id"]] = engine.add_listener(push)
    connection.send_result(msg["id"])
    push()


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/catalogue"})
@websocket_api.async_response
@_guard
async def ws_catalogue(hass, connection, msg):
    gallery = await hass.async_add_executor_job(gallery_list)
    return {
        "effects": effect_list(),
        "categories": EFFECT_CATEGORIES,
        "gallery": gallery,
        "gallery_categories": GALLERY_CATEGORIES,
        "palettes": {name: [to_hex(c) for c in stops] for name, stops in PALETTES.items()},
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/effect_preview",
        vol.Required("effect"): str,
        vol.Optional("params", default=dict): dict,
        vol.Optional("frames", default=36): vol.All(int, vol.Range(1, 120)),
        PANEL: ANY_PANEL,
    }
)
@websocket_api.async_response
@_guard
async def ws_effect_preview(hass, connection, msg):
    w, h = _size(hass, msg.get("panel"))
    effect = make_effect(msg["effect"], msg["params"], w, h, seed=11)
    frames = await hass.async_add_executor_job(preview_frames, effect, msg["frames"])
    return {
        "frames": [frame_to_b64(f) for f in frames],
        "fps": effect.fps,
        "w": w,
        "h": h,
        "loopable": effect.loop_seconds is not None,
    }


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/thumbnail", vol.Required("action"): dict, PANEL: ANY_PANEL})
@websocket_api.async_response
@_guard
async def ws_thumbnail(hass, connection, msg):
    action = validate_action(hass, msg["action"])
    w, h = _size(hass, msg.get("panel"))
    frame = await hass.async_add_executor_job(thumbnail_frame, hass, action, w, h)
    return {"frame": frame_to_b64(frame), "w": w, "h": h}


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/preview_action",
        vol.Required("action"): dict,
        vol.Optional("frames", default=60): vol.All(int, vol.Range(1, 200)),
        PANEL: ANY_PANEL,
    }
)
@websocket_api.async_response
@_guard
async def ws_preview_action(hass, connection, msg):
    return await preview_action(hass, msg["action"], msg["frames"], _size(hass, msg.get("panel")))


# ------------------------------------------------------------------ playing
@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/play_action",
        PANEL: ANY_PANEL,
        vol.Required("action"): dict,
        vol.Optional("duration"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(1, 7 * 86400))),
        vol.Optional("name"): vol.Any(None, vol.All(str, vol.Length(max=80))),
    }
)
@websocket_api.async_response
@_guard
async def ws_play_action(hass, connection, msg):
    action = validate_action(hass, msg["action"])
    engine = _engine(hass, msg.get("panel"))
    await engine.play(action, duration=msg.get("duration"), origin="page", name=msg.get("name") or None)
    return {"ok": True}


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/stop", PANEL: ANY_PANEL})
@websocket_api.async_response
@_guard
async def ws_stop(hass, connection, msg):
    engine = _engine(hass, msg.get("panel"))
    engine.forget()
    await engine.stop()
    return {"ok": True}


IMAGE_FIELDS = {
    vol.Optional("fit", default="cover"): vol.In(["cover", "contain", "stretch"]),
    vol.Optional("rotate", default=0): vol.In([0, 90, 180, 270]),
    vol.Optional("zoom", default=1.0): vol.All(vol.Coerce(float), vol.Range(1, 8)),
    vol.Optional("pan_x", default=0.0): vol.All(vol.Coerce(float), vol.Range(-1, 1)),
    vol.Optional("pan_y", default=0.0): vol.All(vol.Coerce(float), vol.Range(-1, 1)),
    vol.Optional("mirror", default=False): bool,
    vol.Optional("brightness", default=1.0): vol.All(vol.Coerce(float), vol.Range(0.1, 3)),
    vol.Optional("contrast", default=1.0): vol.All(vol.Coerce(float), vol.Range(0.1, 3)),
    vol.Optional("saturation", default=1.0): vol.All(vol.Coerce(float), vol.Range(0, 4)),
    vol.Optional("hue_shift", default=0): vol.All(vol.Coerce(int), vol.Range(-360, 360)),
    vol.Optional("frame_step", default=1): vol.All(vol.Coerce(int), vol.Range(1, 20)),
    vol.Optional("max_frames", default=120): vol.All(vol.Coerce(int), vol.Range(1, 300)),
}


@websocket_api.websocket_command(
    {vol.Required("type"): "pixel_studio/convert", vol.Required("data"): str, PANEL: ANY_PANEL, **IMAGE_FIELDS}
)
@websocket_api.async_response
async def ws_convert(hass: HomeAssistant, connection, msg) -> None:
    w, h = _size(hass, msg.get("panel"))
    opts = {key.schema: msg[key.schema] for key in IMAGE_FIELDS if key.schema in msg}
    try:
        raw = await fetch_image(hass, None, None, msg["data"])
        frames = await hass.async_add_executor_job(lambda: image_to_frames(raw, w, h, **opts))
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "invalid", f"Could not read the image: {err}")
        return
    connection.send_result(
        msg["id"],
        {"frames": [frame_to_b64(f) for f, _ in frames], "durations": [ms for _, ms in frames], "w": w, "h": h},
    )


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/fetch_image", vol.Required("url"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_fetch_image(hass: HomeAssistant, connection, msg) -> None:
    """Load an image by address for the page (the same rules as show_image's url)."""
    try:
        raw = await fetch_image(hass, msg["url"].strip(), None, None)
    except (ServiceValidationError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], {"data": "data:image;base64," + base64.b64encode(raw).decode()})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/play",
        PANEL: ANY_PANEL,
        vol.Required("frames"): [str],
        vol.Required("w"): vol.All(int, vol.Range(1, 512)),
        vol.Required("h"): vol.All(int, vol.Range(1, 512)),
        vol.Optional("durations"): [vol.Coerce(int)],
    }
)
@websocket_api.async_response
@_guard
async def ws_play(hass, connection, msg):
    """Raw frames from the page (drawing, converted image)."""
    engine = _engine(hass, msg.get("panel"))
    frames = [frame_from_b64(f, msg["w"], msg["h"]) for f in msg["frames"]]
    if not frames or len(frames) > 300:
        raise ValueError("send 1 to 300 frames")
    durations = msg.get("durations") or [500] * len(frames)
    await engine.show_frames(frames, durations, msg["w"], msg["h"], job="drawing" if len(frames) == 1 else "animation")
    return {"frames": len(frames)}


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/upload_gif",
        PANEL: ANY_PANEL,
        vol.Required("slot"): vol.All(int, vol.Range(1, MAX_SLOT)),
            vol.Required("action"): dict,
        vol.Optional("name"): vol.Any(None, vol.All(str, vol.Length(max=80))),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_upload_gif(hass, connection, msg):
    action = validate_action(hass, msg["action"])
    return await _engine(hass, msg.get("panel")).store_gif(action, msg["slot"], name=msg.get("name"))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/slot",
        PANEL: ANY_PANEL,
        vol.Required("op"): vol.In(["show", "delete"]),
        vol.Required("slot"): vol.All(int, vol.Range(1, MAX_SLOT)),
    }
)
@websocket_api.async_response
@_guard
async def ws_slot(hass, connection, msg):
    engine = _engine(hass, msg.get("panel"))
    if msg["op"] == "show":
        await engine.play({"type": "slot", "slot": msg["slot"]}, origin="page")
    else:
        await engine.delete_slot(msg["slot"])
    return {"ok": True}


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/native",
        PANEL: ANY_PANEL,
        vol.Required("command"): vol.In(
            ["brightness", "power", "orientation", "mirror", "clock", "scoreboard", "timer", "scene", "music",
             "identify", "color"]
        ),
        vol.Optional("scene"): vol.All(int, vol.Range(1, 255)),
        vol.Optional("speed"): vol.Any(None, vol.All(int, vol.Range(0, 100))),
        vol.Optional("mode"): vol.All(int, vol.Range(1, 4)),
        vol.Optional("sensitivity"): vol.All(int, vol.Range(1, 100)),
        vol.Optional("value"): vol.Any(int, float, str, bool),
        vol.Optional("style"): vol.All(int, vol.Range(0, NATIVE_CLOCK_STYLES - 1)),
        vol.Optional("show_date"): bool,
        vol.Optional("format_24"): bool,
        vol.Optional("p1"): vol.All(int, vol.Range(0, 99)),
        vol.Optional("p2"): vol.All(int, vol.Range(0, 99)),
        vol.Optional("action"): vol.In(["start", "pause", "stop"]),
    }
)
@websocket_api.async_response
@_guard
async def ws_native(hass, connection, msg):
    engine = _engine(hass, msg.get("panel"))
    cmd = msg["command"]
    value = msg.get("value")
    if cmd == "brightness":
        await engine.set_brightness(int(value if value is not None else 80))
    elif cmd == "power":
        if value in (False, 0, "off", "false"):
            await engine.turn_off(origin="page")
        else:
            await engine.turn_on()
    elif cmd == "orientation":
        v = str(value if value is not None else "0")
        await engine.set_orientation(ORIENTATIONS[v] if v in ORIENTATIONS else int(v) & 3)
    elif cmd == "mirror":
        await engine.set_mirror(value in (True, 1, "on", "true"))
    elif cmd == "clock":
        await engine.play(
            {"type": "native_clock", "style": msg.get("style", 1), "show_date": msg.get("show_date", True),
             "format_24": msg.get("format_24", True)},
            origin="page",
        )
    elif cmd == "scoreboard":
        await engine.play({"type": "scoreboard", "p1": msg.get("p1", 0), "p2": msg.get("p2", 0)}, origin="page")
    elif cmd == "timer":
        await engine.timer(msg.get("action") or str(value or "start"))
    elif cmd == "scene":
        await engine.play({"type": "scene", "scene": msg.get("scene", 1), "speed": msg.get("speed")}, origin="page")
    elif cmd == "music":
        await engine.play({"type": "music", "mode": msg.get("mode", 1), "sensitivity": msg.get("sensitivity", 60)}, origin="page")
    elif cmd == "identify":
        await engine.identify()
    elif cmd == "color":
        v = str(value or "#ffffff").lstrip("#")
        if len(v) != 6:
            raise ValueError("A colour is #rrggbb")
        await engine.fill((int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)), origin="page")
    return {"ok": True}


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/slots", PANEL: ANY_PANEL})
@websocket_api.async_response
@_guard
async def ws_slots(hass, connection, msg):
    engine = _engine(hass, msg.get("panel"))
    return {"slots": _lib(hass).slots(engine.address)}


@websocket_api.websocket_command(
    {vol.Required("type"): "pixel_studio/speed_test", PANEL: ANY_PANEL, vol.Optional("frames", default=20): vol.All(int, vol.Range(3, 100))}
)
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_speed_test(hass, connection, msg):
    return await _engine(hass, msg.get("panel")).speed_test(msg["frames"])


# ------------------------------------------------------------------ library
@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/library"})
@websocket_api.async_response
@_guard
async def ws_library(hass, connection, msg):
    return _lib(hass).summary()


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/library/subscribe"})
@callback
def ws_library_subscribe(hass, connection, msg) -> None:
    @callback
    def push() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], _lib(hass).summary()))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_LIBRARY, push)
    connection.send_result(msg["id"])
    push()


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/library/get", vol.Required("item_id"): str})
@websocket_api.async_response
@_guard
async def ws_library_get(hass, connection, msg):
    return _lib(hass).item(msg["item_id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/library/save",
        vol.Required("name"): str,
        vol.Required("action"): dict,
        vol.Optional("item_id"): vol.Any(str, None),
        vol.Optional("favorite"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_library_save(hass, connection, msg):
    item = await _lib(hass).save_item(msg["name"], msg["action"], item_id=msg.get("item_id"), favorite=msg.get("favorite"))
    return {"item_id": item["id"]}


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/library/update",
        vol.Required("item_id"): str,
        vol.Optional("name"): str,
        vol.Optional("favorite"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_library_update(hass, connection, msg):
    await _lib(hass).update_item(msg["item_id"], name=msg.get("name"), favorite=msg.get("favorite"))
    return {"ok": True}


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/library/delete", vol.Required("item_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_library_delete(hass, connection, msg):
    await _lib(hass).delete_item(msg["item_id"])
    return {"ok": True}


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/library/export"})
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_library_export(hass, connection, msg):
    return _lib(hass).export()


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/library/import",
        vol.Required("items"): vol.All([dict], vol.Length(max=MAX_ITEMS)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_library_import(hass, connection, msg):
    return await _lib(hass).import_records(msg["items"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/playlist/save",
        vol.Required("name"): str,
        vol.Required("steps"): [dict],
        vol.Optional("loop", default=True): bool,
        vol.Optional("shuffle", default=False): bool,
        vol.Optional("playlist_id"): vol.Any(str, None),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_playlist_save(hass, connection, msg):
    pl = await _lib(hass).save_playlist(
        msg["name"], msg["steps"], loop=msg["loop"], shuffle=msg["shuffle"], playlist_id=msg.get("playlist_id")
    )
    return {"playlist_id": pl["id"]}


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/playlist/delete", vol.Required("playlist_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_playlist_delete(hass, connection, msg):
    await _lib(hass).delete_playlist(msg["playlist_id"])
    return {"ok": True}


# ----------------------------------------------------------------- schedule
@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/schedule/subscribe"})
@callback
def ws_schedule_subscribe(hass, connection, msg) -> None:
    @callback
    def push() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], _sched(hass).snapshot()))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_SCHEDULE, push)
    connection.send_result(msg["id"])
    push()


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/schedule/save", vol.Required("config"): dict})
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_schedule_save(hass, connection, msg):
    result = await _sched(hass).save(msg["config"])
    async_dispatcher_send(hass, SIGNAL_SCHEDULE)
    return result


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/schedule/resume"})
@websocket_api.async_response
@_guard
async def ws_schedule_resume(hass, connection, msg):
    await _sched(hass).resume()
    return {"ok": True}


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/schedule/preview", vol.Required("rules"): list})
@websocket_api.async_response
@_guard
async def ws_schedule_preview(hass, connection, msg):
    """Concrete windows (this week) of unsaved rules, for the timeline."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    from .scheduler import parse_when  # noqa: PLC0415

    sched = _sched(hass)
    now = dt_util.now()
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    out: list[dict[str, Any]] = []
    for index, rule in enumerate(msg["rules"]):
        if parse_when(rule.get("start", "")) is None or parse_when(rule.get("end", "")) is None:
            out.append({"index": index, "windows": [], "error": "bad time"})
            continue
        r = {"days": [int(d) for d in rule.get("days", [])], "start": rule["start"], "end": rule["end"]}
        windows = [
            [(s - week_start).total_seconds() / 3600, (e - week_start).total_seconds() / 3600]
            for s, e in sched.windows(r, week_start, days_back=1, days_ahead=7)
        ]
        out.append({"index": index, "windows": windows})
    return {"rules": out, "now_hours": (now - week_start).total_seconds() / 3600}


# ------------------------------------------------------------------ devices
@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/devices", vol.Optional("everything", default=False): bool})
@callback
def ws_devices(hass: HomeAssistant, connection, msg) -> None:
    from .detect import scan  # noqa: PLC0415

    connection.send_result(msg["id"], scan(hass, everything=msg["everything"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/devices/add",
        vol.Required("address"): vol.All(str, vol.Match(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")),
        vol.Required("driver"): vol.In(list(DRIVERS)),
        vol.Optional("name"): vol.Any(None, vol.All(str, vol.Length(max=40))),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_devices_add(hass, connection, msg):
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
        data={"address": msg["address"].upper(), "driver": msg["driver"], "name": msg.get("name")},
    )
    if result.get("type") == "create_entry":
        return {"ok": True, "title": result.get("title")}
    reason = result.get("reason") or result.get("type")
    placeholders = result.get("description_placeholders") or {}
    texts = {
        "already_configured": "This device is already set up.",
        "in_use": f"The {placeholders.get('owner', 'other')} integration already drives this device. Disable that entry first.",
    }
    raise ValueError(texts.get(reason, f"Could not add it ({reason})"))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "pixel_studio/devices/identify",
        # A Bluetooth address, or the device id of a Wi-Fi device we already drive.
        # Joined screens: the members' addresses joined by "+".
        vol.Required("address"): vol.All(
            str, vol.Match(r"^([0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}(\+[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}){0,3}|[0-9A-Za-z]{10,32})$")
        ),
        vol.Optional("driver"): vol.In(list(DRIVERS)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
@_guard
async def ws_devices_identify(hass, connection, msg):
    from . import other_owner  # noqa: PLC0415

    address = msg["address"].upper()
    if address in _engines(hass):
        await _engines(hass)[address].identify()
        return {"ok": True}
    for engine in _engines(hass).values():
        member = getattr(engine.driver, "member", None)
        found = member(address) if member else None
        if found:  # one screen of joined screens: blink just that one over its own link
            await engine.stop()
            await found.identify()
            if engine.showing == "picture":
                await engine.send(engine.last_frame, force=True)
            return {"ok": True}
    if not msg.get("driver") or ":" not in address:
        raise ValueError("Pixel Studio has no driver for this device")
    owner = other_owner(hass, address, msg["driver"])
    if owner:
        raise ValueError(f"The {owner} integration holds this device; it cannot blink from here")
    driver = create_driver(hass, msg["driver"], address, address)
    try:
        await driver.identify()
    finally:
        await driver.stop()
    return {"ok": True}


# ------------------------------------------------------------------ status board
def _board(hass, panel):
    engine = _engine(hass, panel)
    if engine.board is None:
        raise ValueError("This device has no status board yet; reload Pixel Studio")
    return engine.board


@websocket_api.websocket_command({vol.Required("type"): "pixel_studio/status_get", PANEL: ANY_PANEL})
@websocket_api.async_response
@_guard
async def ws_status_get(hass, connection, msg):
    board = _board(hass, msg.get("panel"))
    board.results = board.evaluate()
    return board.snapshot()


@websocket_api.websocket_command(
    {vol.Required("type"): "pixel_studio/status_set", vol.Required("config"): dict, PANEL: ANY_PANEL}
)
@websocket_api.async_response
@_guard
async def ws_status_set(hass, connection, msg):
    board = _board(hass, msg.get("panel"))
    try:
        await board.set_config(msg["config"])
    except vol.Invalid as err:
        raise ValueError(str(err)) from err
    board.results = board.evaluate()
    return board.snapshot()


WS_COMMANDS = (
    ws_info, ws_subscribe, ws_catalogue, ws_effect_preview, ws_thumbnail, ws_preview_action, ws_play_action,
    ws_stop, ws_convert, ws_fetch_image, ws_play, ws_upload_gif, ws_slot, ws_slots, ws_native, ws_speed_test,
    ws_library, ws_library_subscribe, ws_library_get, ws_library_save, ws_library_update, ws_library_delete,
    ws_library_export, ws_library_import, ws_playlist_save, ws_playlist_delete,
    ws_schedule_subscribe, ws_schedule_save, ws_schedule_resume, ws_schedule_preview,
    ws_devices, ws_devices_add, ws_devices_identify, ws_status_get, ws_status_set,
)
