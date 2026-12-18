"""Buttons: stop playback, show the clock."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import EngineEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    engine = entry.runtime_data
    add([StopButton(engine), ClockButton(engine)])


class StopButton(EngineEntity, ButtonEntity):
    _attr_icon = "mdi:stop"

    def __init__(self, engine) -> None:
        super().__init__(engine, "stop")

    async def async_press(self) -> None:
        self.engine.forget()
        await self.engine.stop()


class ClockButton(EngineEntity, ButtonEntity):
    _attr_icon = "mdi:clock-digital"

    def __init__(self, engine) -> None:
        super().__init__(engine, "clock")

    async def async_press(self) -> None:
        await self.engine.play({"type": "clock", "style": "big"}, name="clock")
