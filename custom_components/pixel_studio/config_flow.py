"""Config flow: find iPixel Color panels over Home Assistant's Bluetooth."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak, async_discovered_service_info
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from . import protocol as proto
import re

from .const import CONF_ADDRESS, CONF_HEIGHT, CONF_WIDTH, DOMAIN

MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
SIZES = ["16x16", "32x32", "64x64", "32x16", "64x16", "96x16", "64x20", "128x16", "128x32", "144x16", "192x16"]

NAME_PREFIX = "LED_BLE_"


def is_panel(info: BluetoothServiceInfoBleak) -> bool:
    if (info.name or "").startswith(NAME_PREFIX):
        return True
    return proto.SERVICE_UUID in [u.lower() for u in info.service_uuids]


def _label(info: BluetoothServiceInfoBleak) -> str:
    name = info.name if info.name and info.name != info.address else "LED panel"
    return f"{name} ({info.address})"


def _title(info: BluetoothServiceInfoBleak) -> str:
    suffix = (info.name or info.address)[-4:].upper()
    return f"Pixel panel {suffix}"


class PixelStudioConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._discovered: BluetoothServiceInfoBleak | None = None
        self._found: dict[str, BluetoothServiceInfoBleak] = {}

    def _create(self, info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        return self.async_create_entry(title=_title(info), data={CONF_ADDRESS: info.address.upper()})

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()
        if not is_panel(discovery_info):
            return self.async_abort(reason="not_supported")
        self._discovered = discovery_info
        self.context["title_placeholders"] = {"name": _label(discovery_info)}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._discovered is not None
        if user_input is not None:
            return self._create(self._discovered)
        self._set_confirm_only()
        return self.async_show_form(step_id="confirm", description_placeholders={"name": _label(self._discovered)})

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        configured = self._async_current_ids(include_ignore=False)
        self._found = {
            info.address.upper(): info
            for info in async_discovered_service_info(self.hass, connectable=True)
            if is_panel(info) and info.address.upper() not in configured
        }
        if not self._found:
            return await self.async_step_manual()
        return self.async_show_menu(step_id="user", menu_options=["pick", "manual"])

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address.upper(), raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self._create(self._found[address])
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In({a: _label(i) for a, i in self._found.items()})}),
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Add a panel no Bluetooth adapter hears yet (it connects once one does)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper().replace("-", ":")
            if not MAC.match(address):
                errors[CONF_ADDRESS] = "bad_address"
            else:
                await self.async_set_unique_id(address, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                w, h = (int(v) for v in user_input["size"].split("x"))
                return self.async_create_entry(
                    title=f"Pixel panel {address.replace(':', '')[-4:]}",
                    data={CONF_ADDRESS: address, CONF_WIDTH: w, CONF_HEIGHT: h},
                )
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {vol.Required(CONF_ADDRESS): str, vol.Required("size", default="32x32"): vol.In(SIZES)}
            ),
            errors=errors,
        )
