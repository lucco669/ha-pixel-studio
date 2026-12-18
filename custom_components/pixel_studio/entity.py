"""Shared entity base: one device per panel."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_STATUS
from .player import PanelEngine


class EngineEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, engine: PanelEngine, key: str) -> None:
        self.engine = engine
        self._attr_unique_id = f"{engine.address}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, engine.address)},
            connections={(CONNECTION_BLUETOOTH, engine.address)} if engine.driver.TRANSPORT == "bluetooth" else set(),
            name=engine.name,
            manufacturer=engine.driver.FAMILY.manufacturer,
            model=engine.driver.model,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_STATUS.format(self.engine.address), self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        return self.engine.driver.available or self.engine.driver.connected
