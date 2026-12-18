"""Engine status and what the panel shows."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import EngineEntity
from .player import named_facts


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([StatusSensor(entry.runtime_data), NowShowingSensor(entry.runtime_data)])


class StatusSensor(EngineEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["idle", "playing", "uploading", "testing"]
    _attr_icon = "mdi:dots-grid"

    def __init__(self, engine) -> None:
        super().__init__(engine, "status")

    @property
    def native_value(self) -> str:
        return self.engine.status["state"]

    @property
    def extra_state_attributes(self) -> dict:
        s = self.engine.status
        link = named_facts(self.hass, self.engine.driver.facts())
        screens = {
            m["address"]: "reconnecting" if m.get("catching_up") else "connected" if m.get("connected") else "not connected"
            for m in link.get("members") or []
        }
        return {
            "job": s["job"],
            "fps": s["fps"],
            "last_upload_s": s["last_upload_s"],
            "avg_upload_s": s["avg_upload_s"],
            "frames_sent": s["frames_sent"],
            "error": s["error"],
            "origin": s.get("origin"),
            "item": s.get("item"),
            "size": f"{self.engine.width}x{self.engine.height}",
            "device": self.engine.driver.FAMILY.name,
            "connected": link.get("connected"),
            "via": link.get("via"),
            "rssi": link.get("rssi"),
            **({"screens": screens} if screens else {"mtu": link.get("mtu")}),
        }


class NowShowingSensor(EngineEntity, SensorEntity):
    """What the panel shows: library item, playlist step, effect..."""

    _attr_icon = "mdi:television-play"

    def __init__(self, engine) -> None:
        super().__init__(engine, "now_showing")

    @property
    def native_value(self) -> str | None:
        s = self.engine.status
        return (s.get("item") or s.get("job") or "")[:250] or None

    @property
    def extra_state_attributes(self) -> dict:
        return {"origin": self.engine.status.get("origin"), "job": self.engine.status.get("job")}
