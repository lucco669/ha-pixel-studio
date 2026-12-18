"""Switches: schedule on/off, mirrored pictures."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import EngineEntity
from .scheduler import SIGNAL_SCHEDULE


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([ScheduleSwitch(entry.runtime_data), MirrorSwitch(entry.runtime_data), StatusBoardSwitch(entry.runtime_data)])


class ScheduleSwitch(EngineEntity, SwitchEntity):


    @property
    def available(self) -> bool:
        return True

    _attr_icon = "mdi:calendar-clock"

    def __init__(self, engine) -> None:
        super().__init__(engine, "schedule")

    @property
    def _scheduler(self):
        return self.hass.data[DOMAIN]["scheduler"]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_SCHEDULE, self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return bool(self._scheduler.config.get("enabled"))

    @property
    def extra_state_attributes(self) -> dict:
        st = self._scheduler.status
        return {"active": st.get("active"), "until": st.get("until"), "next": st.get("next"), "next_at": st.get("next_at")}

    async def async_turn_on(self, **kwargs) -> None:
        await self._scheduler.set_enabled(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self._scheduler.set_enabled(False)
        self.async_write_ha_state()


class MirrorSwitch(EngineEntity, SwitchEntity):
    """Swap left and right in every picture, for a device seen from behind."""

    @property
    def available(self) -> bool:
        return True

    _attr_icon = "mdi:flip-horizontal"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, engine) -> None:
        super().__init__(engine, "mirror")

    @property
    def is_on(self) -> bool:
        return self.engine.mirror

    async def async_turn_on(self, **kwargs) -> None:
        await self.engine.set_mirror(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.engine.set_mirror(False)


class StatusBoardSwitch(EngineEntity, SwitchEntity):
    """Show the status board (set up on the page's Status tab). Turns itself off when something else plays."""

    _attr_icon = "mdi:list-status"

    def __init__(self, engine) -> None:
        super().__init__(engine, "status_board")

    @property
    def available(self) -> bool:
        return self.engine.board is not None

    @property
    def is_on(self) -> bool:
        return bool(self.engine.board and self.engine.board.enabled)

    @property
    def extra_state_attributes(self) -> dict:
        board = self.engine.board
        if not board or not board.results:
            return {}
        return {
            "zones": [
                {"label": r["label"], "level": r["level"], "why": "; ".join(c["why"] for c in r["checks"] if c["level"] == r["level"])}
                for r in board.results
            ]
        }

    async def async_turn_on(self, **kwargs) -> None:
        await self.engine.board.set_enabled(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self.engine.board.set_enabled(False)
        self.async_write_ha_state()
