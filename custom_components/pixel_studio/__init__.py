"""Pixel Studio: one studio for Bluetooth LED gadgets (pixel panels, curtains and more)."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import CoreState, HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError, ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .canvas import RAINBOW, frame_to_b64, parse_color
from .const import (
    CONF_ADDRESS,
    CONF_DRIVER,
    CONF_HEIGHT,
    CONF_MIRROR,
    CONF_ORIENTATION,
    CONF_WIDTH,
    DOMAIN,
    MAX_SLOT,
    NATIVE_CLOCK_STYLES,
    ORIENTATIONS,
    PANEL_COMPONENT,
    PANEL_URL,
    STATIC_URL,
)
from .drivers import DriverError, NotSupported
from .drivers.joined import FAMILY as JOINED_FAMILY
from .drivers import create as create_driver
from .fetch import fetch_image
from .font import FONTS
from .home import HOME_SCHEMA, action_from_service as home_action_from_service
from .library import Library
from .status import StatusBoard
from .player import PanelEngine
from .render import CLOCK_STYLES, NOWPLAYING_STYLES, SECONDS_MODES, image_to_frames
from .scheduler import Scheduler
from .sources import validate_action

_LOGGER = logging.getLogger(__name__)
VERSION = "1.1.0"
PLATFORMS = [
    Platform.BUTTON,
    Platform.LIGHT,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def engines(hass: HomeAssistant) -> dict[str, PanelEngine]:
    return hass.data.setdefault(DOMAIN, {}).setdefault("engines", {})


def resolve_engine(hass: HomeAssistant, panel: str | None) -> PanelEngine:
    pool = engines(hass)
    if not pool:
        raise ServiceValidationError("No Pixel Studio panel is set up")
    if not panel:
        return next(iter(pool.values()))
    key = panel.strip()
    if key.upper() in pool:
        return pool[key.upper()]
    if "." in key:
        # Any entity of the panel's device (the light, a sensor...).
        ent = er.async_get(hass).async_get(key)
        if ent and ent.device_id:
            device = dr.async_get(hass).async_get(ent.device_id)
            for domain, ident in device.identifiers if device else ():
                if domain == DOMAIN and ident.upper() in pool:
                    return pool[ident.upper()]
    for engine in pool.values():
        if engine.name == key:
            return engine
    raise ServiceValidationError(f"Unknown panel {panel!r}")


# --------------------------------------------------------------------- services
PANEL = vol.Optional("panel")
COLOR = vol.Any(str, [vol.Coerce(int)])
DURATION = vol.Optional("duration")
DURATION_V = vol.All(vol.Coerce(float), vol.Range(1, 7 * 86400))
PLAYBACK = vol.In(["stream", "native"])

IMAGE_OPTIONS = {
    vol.Optional("fit", default="cover"): vol.In(["cover", "contain", "stretch"]),
    vol.Optional("rotate", default=0): vol.In([0, 90, 180, 270]),
    vol.Optional("zoom", default=1.0): vol.All(vol.Coerce(float), vol.Range(1, 8)),
    vol.Optional("pan_x", default=0.0): vol.All(vol.Coerce(float), vol.Range(-1, 1)),
    vol.Optional("pan_y", default=0.0): vol.All(vol.Coerce(float), vol.Range(-1, 1)),
    vol.Optional("mirror", default=False): cv.boolean,
    vol.Optional("brightness", default=1.0): vol.All(vol.Coerce(float), vol.Range(0.1, 3)),
    vol.Optional("contrast", default=1.0): vol.All(vol.Coerce(float), vol.Range(0.1, 3)),
    vol.Optional("saturation", default=1.0): vol.All(vol.Coerce(float), vol.Range(0, 4)),
    vol.Optional("hue_shift", default=0): vol.All(vol.Coerce(int), vol.Range(-360, 360)),
    vol.Optional("frame_step", default=1): vol.All(vol.Coerce(int), vol.Range(1, 20)),
    vol.Optional("max_frames", default=120): vol.All(vol.Coerce(int), vol.Range(1, 300)),
}
IMAGE_KEYS = ("fit", "rotate", "zoom", "pan_x", "pan_y", "mirror", "brightness", "contrast", "saturation", "hue_shift", "frame_step", "max_frames")

SCHEMAS: dict[str, vol.Schema] = {
    "show_effect": vol.Schema(
        {PANEL: cv.string, vol.Required("effect"): cv.string, vol.Optional("params", default=dict): dict,
         vol.Optional("playback", default="stream"): PLAYBACK, DURATION: DURATION_V}
    ),
    "show_picture": vol.Schema(
        {PANEL: cv.string, vol.Required("picture"): cv.string, vol.Optional("playback", default="stream"): PLAYBACK, DURATION: DURATION_V}
    ),
    "show_text": vol.Schema(
        {
            PANEL: cv.string,
            vol.Required("text"): cv.string,
            vol.Optional("mode", default="auto"): vol.In(["auto", "static", "scroll"]),
            vol.Optional("font", default="normal"): vol.In(list(FONTS)),
            vol.Optional("color", default="white"): COLOR,
            vol.Optional("background", default="black"): COLOR,
            vol.Optional("scale", default=1): vol.All(vol.Coerce(int), vol.Range(1, 4)),
            vol.Optional("hold", default=3): vol.All(vol.Coerce(float), vol.Range(0.5, 86400)),
            vol.Optional("speed", default=16): vol.All(vol.Coerce(float), vol.Range(2, 80)),
            vol.Optional("loops", default=1): vol.All(vol.Coerce(int), vol.Range(0, 1000)),
            vol.Optional("playback", default="stream"): PLAYBACK,
            DURATION: DURATION_V,
        }
    ),
    "show_image": vol.Schema(
        {
            PANEL: cv.string,
            vol.Exclusive("url", "src"): cv.string,
            vol.Exclusive("path", "src"): cv.string,
            vol.Exclusive("data", "src"): cv.string,
            **IMAGE_OPTIONS,
            vol.Optional("loops", default=0): vol.All(vol.Coerce(int), vol.Range(0, 1000)),
            vol.Optional("frame_interval"): vol.All(vol.Coerce(float), vol.Range(0.02, 60)),
            vol.Optional("playback", default="stream"): PLAYBACK,
            DURATION: DURATION_V,
        }
    ),
    "show_pixels": vol.Schema(
        {PANEL: cv.string, vol.Required("pixels"): [COLOR], vol.Optional("width"): vol.All(vol.Coerce(int), vol.Range(1, 512))}
    ),
    "show_clock": vol.Schema(
        {
            PANEL: cv.string,
            vol.Optional("style", default="big"): vol.In(CLOCK_STYLES),
            vol.Optional("hours_color", default="white"): COLOR,
            vol.Optional("minutes_color", default="yellow"): COLOR,
            vol.Optional("accent_color", default="cyan"): COLOR,
            vol.Optional("background", default="black"): COLOR,
            vol.Optional("seconds", default="off"): vol.In(SECONDS_MODES),
            vol.Optional("lang", default="auto"): vol.In(["auto", "en", "pl"]),
            vol.Optional("target"): cv.string,
            vol.Optional("label"): cv.string,
            vol.Optional("weather_entity"): cv.entity_id,
            vol.Optional("temperature_entity"): cv.entity_id,
            DURATION: DURATION_V,
        }
    ),
    "show_home": HOME_SCHEMA.extend({PANEL: cv.string}) if hasattr(HOME_SCHEMA, "extend") else HOME_SCHEMA,
    "show_live": vol.Schema(
        {
            PANEL: cv.string,
            vol.Required("template"): cv.string,
            vol.Optional("mode", default="auto"): vol.In(["auto", "static", "scroll"]),
            vol.Optional("font", default="normal"): vol.In(list(FONTS)),
            vol.Optional("color", default="white"): COLOR,
            vol.Optional("background", default="black"): COLOR,
            vol.Optional("interval", default=30): vol.All(vol.Coerce(float), vol.Range(1, 86400)),
            DURATION: DURATION_V,
        }
    ),
    "show_ai_usage": vol.Schema(
        {PANEL: cv.string,
         vol.Optional("pages", default=["claude", "codex", "spend"]): vol.All(cv.ensure_list, [vol.In(["claude", "codex", "both", "spend"])]),
         vol.Optional("seconds", default=8): vol.All(vol.Coerce(float), vol.Range(3, 3600)),
         vol.Optional("claude_entity"): cv.entity_id, vol.Optional("codex_entity"): cv.entity_id,
         vol.Optional("spend_entity"): cv.entity_id, DURATION: DURATION_V}
    ),
    "show_now_playing": vol.Schema(
        {PANEL: cv.string, vol.Required("entity"): cv.entity_domain("media_player"),
         vol.Optional("style", default="art_progress"): vol.In(NOWPLAYING_STYLES), DURATION: DURATION_V}
    ),
    "show_camera": vol.Schema(
        {PANEL: cv.string, vol.Required("entity"): cv.entity_domain("camera"),
         vol.Optional("interval", default=2): vol.All(vol.Coerce(float), vol.Range(1, 3600)),
         vol.Optional("fit", default="cover"): vol.In(["cover", "contain", "stretch"]), DURATION: DURATION_V}
    ),
    "show_web_image": vol.Schema(
        {PANEL: cv.string, vol.Required("url"): cv.string,
         vol.Optional("interval", default=0): vol.All(vol.Coerce(float), vol.Range(0, 86400)),
         vol.Optional("fit", default="contain"): vol.In(["cover", "contain", "stretch"]), DURATION: DURATION_V}
    ),
    "play": vol.Schema(
        {PANEL: cv.string, vol.Exclusive("item", "what"): cv.string, vol.Exclusive("playlist", "what"): cv.string, DURATION: DURATION_V}
    ),
    "play_action": vol.Schema({PANEL: cv.string, vol.Required("action"): dict, DURATION: DURATION_V}),
    "store_gif": vol.Schema(
        {PANEL: cv.string, vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(1, MAX_SLOT)),
         vol.Exclusive("item", "what"): cv.string, vol.Exclusive("action", "what"): dict}
    ),
    "show_slot": vol.Schema({PANEL: cv.string, vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(1, MAX_SLOT))}),
    "delete_slot": vol.Schema({PANEL: cv.string, vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(1, MAX_SLOT))}),
    "panel_clock": vol.Schema(
        {PANEL: cv.string, vol.Optional("style", default=1): vol.All(vol.Coerce(int), vol.Range(0, NATIVE_CLOCK_STYLES - 1)),
         vol.Optional("show_date", default=True): cv.boolean, vol.Optional("format_24", default=True): cv.boolean}
    ),
    "scoreboard": vol.Schema(
        {PANEL: cv.string, vol.Optional("p1", default=0): vol.All(vol.Coerce(int), vol.Range(0, 99)),
         vol.Optional("p2", default=0): vol.All(vol.Coerce(int), vol.Range(0, 99))}
    ),
    "stopwatch": vol.Schema({PANEL: cv.string, vol.Required("command"): vol.In(["start", "pause", "stop"])}),
    "settings": vol.Schema(
        {PANEL: cv.string, vol.Optional("brightness"): vol.All(vol.Coerce(int), vol.Range(1, 100)),
         vol.Optional("orientation"): vol.In(list(ORIENTATIONS)), vol.Optional("mirror"): cv.boolean}
    ),
    "stop": vol.Schema({PANEL: cv.string}),
    "identify": vol.Schema({PANEL: cv.string}),
    "show_scene": vol.Schema(
        {PANEL: cv.string, vol.Required("scene"): vol.All(vol.Coerce(int), vol.Range(1, 255)),
         vol.Optional("speed"): vol.All(vol.Coerce(int), vol.Range(0, 100)), DURATION: DURATION_V}
    ),
    "music_mode": vol.Schema(
        {PANEL: cv.string, vol.Optional("mode", default=1): vol.All(vol.Coerce(int), vol.Range(1, 4)),
         vol.Optional("sensitivity", default=60): vol.All(vol.Coerce(int), vol.Range(1, 100)),
         vol.Optional("hue", default=0): vol.All(vol.Coerce(int), vol.Range(0, 360)),
         vol.Optional("saturation", default=100): vol.All(vol.Coerce(int), vol.Range(0, 100)),
         vol.Optional("auto", default=True): cv.boolean, DURATION: DURATION_V}
    ),
    "resume_schedule": vol.Schema({}),
    "speed_test": vol.Schema({PANEL: cv.string, vol.Optional("frames", default=20): vol.All(vol.Coerce(int), vol.Range(3, 100))}),
}


def _keep(data: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: data[k] for k in keys if k in data}


async def _register_services(hass: HomeAssistant) -> None:
    def engine_for(call: ServiceCall) -> PanelEngine:
        return resolve_engine(hass, call.data.get("panel"))

    async def play(call: ServiceCall, action: dict[str, Any]) -> None:
        engine = engine_for(call)
        try:
            action = validate_action(hass, action)
            await engine.play(action, duration=call.data.get("duration"))
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    async def show_effect(call: ServiceCall) -> None:
        await play(call, {"type": "effect", **_keep(call.data, "effect", "params", "playback")})

    async def show_picture(call: ServiceCall) -> None:
        await play(call, {"type": "gallery", "id": call.data["picture"], "playback": call.data["playback"]})

    async def show_text(call: ServiceCall) -> None:
        keep = ("text", "mode", "font", "color", "background", "scale", "hold", "speed", "loops", "playback")
        await play(call, {"type": "text", **_keep(call.data, *keep)})

    async def show_image(call: ServiceCall) -> None:
        engine = engine_for(call)
        raw = await fetch_image(hass, call.data.get("url"), call.data.get("path"), call.data.get("data"))
        opts = _keep(call.data, *IMAGE_KEYS)
        try:
            frames = await hass.async_add_executor_job(lambda: image_to_frames(raw, engine.width, engine.height, **opts))
        except Exception as err:
            raise ServiceValidationError(f"Could not read the image: {err}") from err
        interval = call.data.get("frame_interval")
        durations = [int(interval * 1000) if interval else ms for _, ms in frames]
        if len(frames) == 1:
            action = {"type": "picture", "frame": frame_to_b64(frames[0][0]), "w": engine.width, "h": engine.height}
        else:
            action = {
                "type": "animation",
                "frames": [frame_to_b64(f) for f, _ in frames],
                "durations": durations,
                "loops": call.data["loops"],
                "w": engine.width,
                "h": engine.height,
                "playback": call.data["playback"],
            }
        await engine.play(action, duration=call.data.get("duration"), job="image" if len(frames) == 1 else "animation")

    async def show_pixels(call: ServiceCall) -> None:
        engine = engine_for(call)
        pixels = call.data["pixels"]
        w = call.data.get("width") or engine.width
        if len(pixels) % w:
            raise ServiceValidationError(f"{len(pixels)} pixels do not make rows of {w}")
        h = len(pixels) // w
        out = bytearray()
        for p in pixels:
            try:
                c = parse_color(p, (0, 0, 0))
            except ValueError as err:
                raise ServiceValidationError(str(err)) from err
            out += bytes((255, 255, 255) if c == RAINBOW else c)
        await engine.show_frames([bytes(out)], [1000], w, h, job="pixels")

    async def show_clock(call: ServiceCall) -> None:
        keep = ("style", "hours_color", "minutes_color", "accent_color", "background", "seconds", "lang",
                "target", "label", "weather_entity", "temperature_entity")
        await play(call, {"type": "clock", **_keep(call.data, *keep)})

    async def show_home(call: ServiceCall) -> None:
        await play(call, home_action_from_service(dict(call.data)))

    async def show_live(call: ServiceCall) -> None:
        await play(call, {"type": "live", **_keep(call.data, "template", "mode", "font", "color", "background", "interval")})

    async def show_ai_usage(call: ServiceCall) -> None:
        keep = ("pages", "seconds", "claude_entity", "codex_entity", "spend_entity")
        await play(call, {"type": "ai", **_keep(call.data, *keep)})

    async def show_now_playing(call: ServiceCall) -> None:
        await play(call, {"type": "nowplaying", **_keep(call.data, "entity", "style")})

    async def show_camera(call: ServiceCall) -> None:
        await play(call, {"type": "camera", **_keep(call.data, "entity", "interval", "fit")})

    async def show_web_image(call: ServiceCall) -> None:
        await play(call, {"type": "image", **_keep(call.data, "url", "interval", "fit")})

    async def play_item(call: ServiceCall) -> None:
        if "playlist" in call.data:
            await play(call, {"type": "playlist", "id": call.data["playlist"]})
        elif "item" in call.data:
            await play(call, {"type": "item", "id": call.data["item"]})
        else:
            raise ServiceValidationError("give item or playlist")

    async def play_action(call: ServiceCall) -> None:
        await play(call, dict(call.data["action"]))

    async def store_gif(call: ServiceCall) -> ServiceResponse:
        engine = engine_for(call)
        if "item" in call.data:
            action = {"type": "item", "id": call.data["item"]}
        elif "action" in call.data:
            action = dict(call.data["action"])
        else:
            raise ServiceValidationError("give item or action")
        try:
            action = validate_action(hass, action)
            return await engine.store_gif(action, call.data["slot"])
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    async def show_slot(call: ServiceCall) -> None:
        await play(call, {"type": "slot", "slot": call.data["slot"]})

    async def delete_slot(call: ServiceCall) -> None:
        await engine_for(call).delete_slot(call.data["slot"])

    async def panel_clock(call: ServiceCall) -> None:
        await play(call, {"type": "native_clock", **_keep(call.data, "style", "show_date", "format_24")})

    async def scoreboard(call: ServiceCall) -> None:
        await play(call, {"type": "scoreboard", **_keep(call.data, "p1", "p2")})

    async def stopwatch(call: ServiceCall) -> None:
        await engine_for(call).timer(call.data["command"])

    async def settings(call: ServiceCall) -> None:
        engine = engine_for(call)
        if "brightness" in call.data:
            await engine.set_brightness(call.data["brightness"])
        if "orientation" in call.data:
            await engine.set_orientation(ORIENTATIONS[call.data["orientation"]])
        if "mirror" in call.data:
            await engine.set_mirror(call.data["mirror"])

    async def stop(call: ServiceCall) -> None:
        engine = engine_for(call)
        engine.forget()
        await engine.stop()

    async def show_scene(call: ServiceCall) -> None:
        await play(call, {"type": "scene", **_keep(call.data, "scene", "speed")})

    async def music_mode(call: ServiceCall) -> None:
        await play(call, {"type": "music", **_keep(call.data, "mode", "sensitivity", "hue", "saturation", "auto")})

    async def identify(call: ServiceCall) -> None:
        await engine_for(call).identify()

    async def resume_schedule(call: ServiceCall) -> None:
        await hass.data[DOMAIN]["scheduler"].resume()

    async def speed_test(call: ServiceCall) -> ServiceResponse:
        try:
            return await engine_for(call).speed_test(call.data["frames"])
        except Exception as err:
            raise HomeAssistantError(f"Speed test failed: {err}") from err

    handlers = {
        "show_effect": show_effect, "show_picture": show_picture, "show_text": show_text, "show_image": show_image,
        "show_pixels": show_pixels, "show_clock": show_clock, "show_home": show_home, "show_live": show_live,
        "show_now_playing": show_now_playing, "show_ai_usage": show_ai_usage, "show_camera": show_camera, "show_web_image": show_web_image,
        "play": play_item, "play_action": play_action, "store_gif": store_gif, "show_slot": show_slot,
        "delete_slot": delete_slot, "panel_clock": panel_clock, "scoreboard": scoreboard, "stopwatch": stopwatch,
        "settings": settings, "stop": stop, "resume_schedule": resume_schedule, "speed_test": speed_test,
        "show_scene": show_scene, "music_mode": music_mode, "identify": identify,
    }
    responses = {"speed_test": SupportsResponse.ONLY, "store_gif": SupportsResponse.OPTIONAL}
    def friendly(handler):
        """A device that can't be reached or can't do it: a clear message, not a 500."""

        async def run(call: ServiceCall):
            try:
                return await handler(call)
            except (NotSupported, ValueError) as err:
                raise ServiceValidationError(str(err)) from err
            except DriverError as err:
                raise HomeAssistantError(str(err)) from err

        return run

    for name, handler in handlers.items():
        hass.services.async_register(
            DOMAIN, name, friendly(handler), schema=SCHEMAS[name], supports_response=responses.get(name, SupportsResponse.NONE)
        )


# ------------------------------------------------------------------------ setup
async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    from .ws import WS_COMMANDS  # noqa: PLC0415

    data = hass.data.setdefault(DOMAIN, {})
    data.setdefault("engines", {})
    library = Library(hass)
    await library.async_load()
    data["library"] = library
    scheduler = Scheduler(hass)
    await scheduler.async_load()
    data["scheduler"] = scheduler
    # What each device was playing, so it starts again after a restart.
    resume_store: Store = Store(hass, 1, f"{DOMAIN}.resume")
    data["resume_store"] = resume_store
    data["resume"] = await resume_store.async_load() or {}
    await _register_services(hass)
    for cmd in WS_COMMANDS:
        websocket_api.async_register_command(hass, cmd)

    async def _start_scheduler(_event: Any = None) -> None:
        scheduler.start()

    if hass.state is CoreState.running:
        await _start_scheduler()
    else:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _start_scheduler)
    hass.bus.async_listen_once("homeassistant_stop", lambda _e: scheduler.shutdown())
    frontend_dir = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(frontend_dir), False)])
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL,
        webcomponent_name=PANEL_COMPONENT,
        module_url=f"{STATIC_URL}/panel.js?v={await hass.async_add_executor_job(_frontend_hash)}",
        sidebar_title="Pixel Studio",
        sidebar_icon="mdi:dots-grid",
        require_admin=True,
        embed_iframe=False,
    )
    return True


def _frontend_hash() -> str:
    """Short fingerprint of the page files, so browsers never run a stale copy."""
    digest = hashlib.sha1()
    for path in sorted((Path(__file__).parent / "frontend").glob("*.js")):
        digest.update(path.read_bytes())
    return f"{VERSION}-{digest.hexdigest()[:10]}"


def other_owner(hass: HomeAssistant, address: str, family: str) -> str | None:
    """Another integration that already drives this device (two can't share a Bluetooth link)."""
    for domain in OWNERS.get(family, ()):
        for other in hass.config_entries.async_entries(domain):
            if other.disabled_by is None and str(other.data.get(CONF_ADDRESS) or other.unique_id or "").upper() == address:
                return domain
    return None


JOINED = JOINED_FAMILY.id

# Integrations that may hold the same devices.
OWNERS = {"hello_fairy": ("curtain_studio", "hello_fairy_ble"), "tuya_panels": ("tuya_local",)}


def joined_holder(hass: HomeAssistant, address: str, skip: str | None = None) -> ConfigEntry | None:
    """The enabled joined-screens entry that has this screen as a member."""
    address = address.upper()
    for e in hass.config_entries.async_entries(DOMAIN):
        if e.disabled_by is not None or e.entry_id == skip or e.data.get(CONF_DRIVER) != JOINED:
            continue
        if any(str(m.get("address", "")).upper() == address for m in e.data.get("members") or ()):
            return e
    return None


def _check_members(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """A joined entry's screens must not be held by anything else (one link per screen)."""
    for m in entry.data.get("members") or ():
        address = str(m["address"]).upper()
        owner = other_owner(hass, address, m.get("driver") or "ipixel")
        if owner:
            raise ConfigEntryError(f"{address} is driven by the {owner} integration. Disable that entry first.")
        for e in hass.config_entries.async_entries(DOMAIN):
            if e.disabled_by is None and e.entry_id != entry.entry_id and str(e.data.get(CONF_ADDRESS, "")).upper() == address:
                raise ConfigEntryError(f"{address} is also set up on its own as {e.title}. Disable that entry first.")
        other = joined_holder(hass, address, skip=entry.entry_id)
        if other:
            raise ConfigEntryError(f"{address} is already part of {other.title}.")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    address = entry.data[CONF_ADDRESS].upper()
    family = entry.data.get(CONF_DRIVER) or "ipixel"
    owner = other_owner(hass, address, family)
    if owner:
        raise ConfigEntryError(
            f"{address} is already driven by the {owner} integration. Disable that entry first: "
            "the device takes one connection at a time."
        )
    if family == JOINED:
        _check_members(hass, entry)
    else:
        holder = joined_holder(hass, address)
        if holder:
            raise ConfigEntryError(f"{address} is part of {holder.title}. Disable that entry first, or remove this one.")
    driver = create_driver(hass, family, address, entry.title, dict(entry.data))
    engine = PanelEngine(hass, driver, entry.title)
    engines(hass)[address] = engine
    entry.runtime_data = engine

    @callback
    def _size_learned(w: int, h: int) -> None:
        if (entry.data.get(CONF_WIDTH), entry.data.get(CONF_HEIGHT)) != (w, h):
            hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_WIDTH: w, CONF_HEIGHT: h})
        registry = dr.async_get(hass)
        device = registry.async_get_device(identifiers={(DOMAIN, address)})
        if device:
            registry.async_update_device(device.id, model=driver.model, hw_version=getattr(driver, "hw_version", None))

    engine.on_size = _size_learned
    engine.orientation = int(entry.options.get(CONF_ORIENTATION, 0)) & 3
    engine.mirror = bool(entry.options.get(CONF_MIRROR, False))
    engine.apply_size()  # a long device hung on its side draws on a turned canvas

    @callback
    def _store_settings(**values: Any) -> None:
        options = {**entry.options, **values}
        if options != entry.options:
            hass.config_entries.async_update_entry(entry, options=options)

    engine.on_settings = _store_settings
    engine.board = StatusBoard(hass, engine, entry.options.get("status_board"))
    resume = hass.data[DOMAIN]["resume"]
    was_playing = resume.get(address)

    @callback
    def _remember(record: dict[str, Any] | None) -> None:
        if resume.get(address) == record:
            return
        if record is None:
            resume.pop(address, None)
        else:
            resume[address] = record
        hass.data[DOMAIN]["resume_store"].async_delay_save(lambda: resume, 5)

    engine.on_resume = _remember
    driver.start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    engine.board.start()
    if was_playing and not engine.board.enabled:
        entry.async_create_background_task(hass, _resume(engine, was_playing), f"pixel_studio resume {address}")
    return True


async def _resume(engine: PanelEngine, record: dict[str, Any]) -> None:
    """Start again what the device was playing before Home Assistant restarted."""
    try:
        await engine.play(record["action"], origin=record.get("origin") or "manual", name=record.get("name"))
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("%s: could not start %s again after the restart: %s", engine.name, record.get("name") or "the last show", err)
        engine.forget()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    engine: PanelEngine = entry.runtime_data
    if engine.board:
        engine.board.stop()
    await engine.stop()
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await engine.driver.stop()
        engines(hass).pop(engine.address, None)
    return ok
