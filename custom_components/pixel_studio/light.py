"""The device as a light: power, brightness, a solid colour, effects (and built-in scenes)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .drivers import DriverError
from .effects import effect_list
from .entity import EngineEntity

EFFECTS: dict[str, str] = {e["name"]: e["id"] for e in effect_list()}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([PanelLight(entry.runtime_data)])


class PanelLight(EngineEntity, LightEntity, RestoreEntity):
    _attr_name = None  # the device's name
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT
    def __init__(self, engine) -> None:
        super().__init__(engine, "light")
        self._rgb: tuple[int, int, int] | None = None
        self._scenes: dict[str, int] = {}
        if engine.has("scenes"):
            names = getattr(engine.driver, "SCENE_NAMES", {})
            for n in range(1, int(getattr(engine.driver, "SCENES", 0)) + 1):
                self._scenes[f"Built-in {n}" + (f" {names[n]}" if n in names else "")] = n
        self._attr_effect_list = [*EFFECTS, *self._scenes]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.engine.driver.add_listener(self.async_write_ha_state))
        last = await self.async_get_last_state()
        if last is not None and last.attributes.get(ATTR_BRIGHTNESS):
            self.engine.brightness = max(1, round(last.attributes[ATTR_BRIGHTNESS] * 100 / 255))

    @property
    def is_on(self) -> bool | None:
        if self.engine.driver.power is False or self.engine.showing == "off":
            return False
        return True

    @property
    def brightness(self) -> int:
        return round(self.engine.brightness * 255 / 100)

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return self._rgb if self.engine.status.get("item") == "colour" else None

    @property
    def effect(self) -> str | None:
        job = self.engine.status.get("job") or ""
        if job.startswith("scene "):
            n = int(job.split(" ", 1)[1]) if job.split(" ", 1)[1].isdigit() else 0
            return next((name for name, v in self._scenes.items() if v == n), None)
        if self.engine.running and job.startswith("effect "):
            effect_id = job.split(" ", 1)[1].split(" (", 1)[0]
            for name, eid in EFFECTS.items():
                if eid == effect_id:
                    return name
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        engine = self.engine
        try:
            if engine.driver.power is False or engine.showing == "off":
                await engine.turn_on()
            if ATTR_BRIGHTNESS in kwargs:
                await engine.set_brightness(max(1, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255)))
            if ATTR_EFFECT in kwargs:
                name = kwargs[ATTR_EFFECT]
                if name in self._scenes:
                    await engine.play({"type": "scene", "scene": self._scenes[name]}, name=name)
                    self.async_write_ha_state()
                    return
                if name not in EFFECTS:
                    raise HomeAssistantError(f"Unknown effect {name!r}")
                await engine.play({"type": "effect", "effect": EFFECTS[name]}, name=name)
            elif ATTR_RGB_COLOR in kwargs:
                self._rgb = tuple(int(v) for v in kwargs[ATTR_RGB_COLOR])  # type: ignore[assignment]
                await engine.fill(self._rgb)
        except DriverError as err:
            raise HomeAssistantError(str(err)) from err
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            await self.engine.turn_off()
        except DriverError as err:
            raise HomeAssistantError(str(err)) from err
        self.async_write_ha_state()
