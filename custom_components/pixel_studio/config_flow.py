"""Config flow: find supported devices over Home Assistant's Bluetooth (adapters and proxies)."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak, async_discovered_service_info
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import CONF_ADDRESS, CONF_DRIVER, CONF_HEIGHT, CONF_WIDTH, DOMAIN
from .drivers import DRIVERS, Driver, match

MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


def driver_for(info: BluetoothServiceInfoBleak) -> type[Driver] | None:
    return match(info.name, info.service_uuids, list(info.manufacturer_data))


def _label(info: BluetoothServiceInfoBleak, cls: type[Driver]) -> str:
    name = info.name if info.name and info.name != info.address else cls.FAMILY.name
    return f"{name} ({info.address}), {cls.FAMILY.name}"


def title_for(cls: type[Driver], address: str, name: str | None = None) -> str:
    """"Pixel panel 5BF2": the family and the end of the address (names often end in padding)."""
    return f"{cls.FAMILY.title} {address.replace(':', '')[-4:].upper()}"


def _owner(hass, address: str, family: str) -> str | None:
    from . import other_owner  # noqa: PLC0415

    return other_owner(hass, address, family)


class PixelStudioConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._discovered: BluetoothServiceInfoBleak | None = None
        self._driver: type[Driver] | None = None
        self._found: dict[str, tuple[BluetoothServiceInfoBleak, type[Driver]]] = {}

    def _create(self, address: str, cls: type[Driver], name: str | None = None, **extra: Any) -> ConfigFlowResult:
        return self.async_create_entry(
            title=title_for(cls, address, name), data={CONF_ADDRESS: address.upper(), CONF_DRIVER: cls.FAMILY.id, **extra}
        )

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()
        cls = driver_for(discovery_info)
        if cls is None:
            return self.async_abort(reason="not_supported")
        owner = _owner(self.hass, discovery_info.address.upper(), cls.FAMILY.id)
        if owner:
            return self.async_abort(reason="in_use", description_placeholders={"owner": owner})
        self._discovered, self._driver = discovery_info, cls
        self.context["title_placeholders"] = {"name": _label(discovery_info, cls)}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._discovered is not None and self._driver is not None
        if user_input is not None:
            return self._create(self._discovered.address, self._driver, self._discovered.name)
        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm", description_placeholders={"name": _label(self._discovered, self._driver)}
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        # The page's device finder starts the flow with the device it found ("Add").
        if user_input and CONF_ADDRESS in user_input and user_input.get(CONF_DRIVER) in DRIVERS:
            address = str(user_input[CONF_ADDRESS]).upper()
            cls = DRIVERS[user_input[CONF_DRIVER]]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            owner = _owner(self.hass, address, cls.FAMILY.id)
            if owner:
                return self.async_abort(reason="in_use", description_placeholders={"owner": owner})
            return self._create(address, cls, user_input.get("name"))
        configured = self._async_current_ids(include_ignore=False)
        self._found = {}
        for info in async_discovered_service_info(self.hass, connectable=True):
            cls = driver_for(info)
            if cls and info.address.upper() not in configured:
                self._found[info.address.upper()] = (info, cls)
        if not self._found:
            return await self.async_step_manual()
        return self.async_show_menu(step_id="user", menu_options=["pick", "manual"])

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address.upper(), raise_on_progress=False)
            self._abort_if_unique_id_configured()
            info, cls = self._found[address]
            owner = _owner(self.hass, address.upper(), cls.FAMILY.id)
            if owner:
                return self.async_abort(reason="in_use", description_placeholders={"owner": owner})
            return self._create(address, cls, info.name)
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema(
                {vol.Required(CONF_ADDRESS): vol.In({a: _label(i, c) for a, (i, c) in self._found.items()})}
            ),
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Add a device no Bluetooth adapter hears yet (it connects once one does)."""
        errors: dict[str, str] = {}
        sizes = sorted({s for cls in DRIVERS.values() for s in cls.FAMILY.sizes}, key=lambda s: [int(v) for v in s.split("x")])
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper().replace("-", ":")
            cls = DRIVERS[user_input[CONF_DRIVER]]
            if not MAC.match(address):
                errors[CONF_ADDRESS] = "bad_address"
            else:
                await self.async_set_unique_id(address, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                owner = _owner(self.hass, address, cls.FAMILY.id)
                if owner:
                    return self.async_abort(reason="in_use", description_placeholders={"owner": owner})
                extra: dict[str, Any] = {}
                if cls.FAMILY.sizes and user_input.get("size") in cls.FAMILY.sizes:
                    w, h = (int(v) for v in user_input["size"].split("x"))
                    extra = {CONF_WIDTH: w, CONF_HEIGHT: h}
                return self._create(address, cls, None, **extra)
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DRIVER, default=next(iter(DRIVERS))): vol.In(
                        {k: c.FAMILY.name for k, c in DRIVERS.items()}
                    ),
                    vol.Required(CONF_ADDRESS): str,
                    vol.Optional("size", default="32x32"): vol.In(sizes),
                }
            ),
            errors=errors,
        )
