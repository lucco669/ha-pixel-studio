"""Selects: how typed messages look, and how the device hangs."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .canvas import NAMED, RAINBOW
from .const import CONF_ORIENTATION, ORIENTATIONS
from .entity import EngineEntity

TEXT_MODES = ["auto", "static", "scroll"]
TEXT_COLORS = [RAINBOW, *[c for c in NAMED if c not in ("black", "none", "off")]]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    engine = entry.runtime_data
    add(
        [
            OptionSelect(engine, "text_mode", TEXT_MODES, "auto", "mdi:format-text"),
            OptionSelect(engine, "text_color", TEXT_COLORS, "white", "mdi:palette"),
        ]
        + [OrientationSelect(engine, CONF_ORIENTATION not in entry.options)]
    )


class OptionSelect(EngineEntity, SelectEntity, RestoreEntity):


    @property
    def available(self) -> bool:
        return True

    def __init__(self, engine, key: str, options: list[str], default: str, icon: str) -> None:
        super().__init__(engine, key)
        self._key = key
        self._attr_options = options
        self._attr_icon = icon
        self._default = default

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        setattr(self.engine, self._key, last.state if last and last.state in self.options else self._default)

    @property
    def current_option(self) -> str:
        return getattr(self.engine, self._key, self._default)

    async def async_select_option(self, option: str) -> None:
        setattr(self.engine, self._key, option)
        self.async_write_ha_state()


class OrientationSelect(EngineEntity, SelectEntity, RestoreEntity):


    @property
    def available(self) -> bool:
        return True

    _attr_icon = "mdi:screen-rotation"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, engine, migrate: bool) -> None:
        super().__init__(engine, "orientation")
        self._migrate = migrate

    @property
    def options(self) -> list[str]:
        return [k for k, v in ORIENTATIONS.items() if v in self.engine.orientations()]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if not self._migrate:
            return
        # Before 1.1.0 the orientation lived only in this entity's restored state.
        last = await self.async_get_last_state()
        if last and last.state in ORIENTATIONS and ORIENTATIONS[last.state] in self.engine.orientations():
            self.engine.orientation = ORIENTATIONS[last.state]
            self.engine.apply_size()
            if self.engine.on_settings is not None:
                self.engine.on_settings(orientation=self.engine.orientation)

    @property
    def current_option(self) -> str:
        return next((k for k, v in ORIENTATIONS.items() if v == self.engine.orientation), "0")

    async def async_select_option(self, option: str) -> None:
        await self.engine.set_orientation(ORIENTATIONS[option])
