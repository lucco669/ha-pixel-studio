"""Diagnostics download: link health, device details and the engine state."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    engine = entry.runtime_data
    snapshot = engine.snapshot()
    snapshot.pop("frame", None)
    return {"link": engine.driver.diagnostics(), "family": engine.driver.FAMILY.id, "engine": snapshot}
