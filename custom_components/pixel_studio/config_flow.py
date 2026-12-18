"""Config flow: Bluetooth devices (adapters and proxies) and Wi-Fi devices on the LAN."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak, async_discovered_service_info
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult

from .const import (
    CONF_ADDRESS,
    CONF_DEVICE_ID,
    CONF_DRIVER,
    CONF_HEIGHT,
    CONF_HOST,
    CONF_LAYOUT,
    CONF_LOCAL_KEY,
    CONF_PROTOCOL,
    CONF_PRODUCT,
    CONF_SEGMENTS,
    CONF_WIDTH,
    DOMAIN,
)
from .drivers import DRIVERS, Driver, DriverError, match
from .drivers import tuya_link, tuya_panels, tuya_proto

MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
DEVICE_ID = re.compile(r"^[0-9A-Za-z]{10,32}$")
AUTO = "auto"  # layout: every segment in one row, in chain order
OTHER = "other"


def bluetooth_drivers() -> dict[str, type[Driver]]:
    return {k: c for k, c in DRIVERS.items() if c.TRANSPORT == "bluetooth"}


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
        self._lan: dict[str, dict[str, Any]] = {}
        self._tuya: dict[str, Any] = {}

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
        options = (["pick"] if self._found else []) + ["manual", "tuya"]
        return self.async_show_menu(step_id="user", menu_options=options)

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
        drivers = bluetooth_drivers()
        sizes = sorted({s for cls in drivers.values() for s in cls.FAMILY.sizes}, key=lambda s: [int(v) for v in s.split("x")])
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
                    vol.Required(CONF_DRIVER, default=next(iter(drivers))): vol.In(
                        {k: c.FAMILY.name for k, c in drivers.items()}
                    ),
                    vol.Required(CONF_ADDRESS): str,
                    vol.Optional("size", default="32x32"): vol.In(sizes),
                }
            ),
            errors=errors,
        )

    # ------------------------------------------------------------ Wi-Fi (Tuya)
    async def async_step_tuya(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Listen for Tuya devices on the LAN, then pick one (or enter it by hand)."""
        if user_input is not None:
            choice = user_input.get(CONF_DEVICE_ID, OTHER)
            info = self._lan.get(choice, {})
            product = str(info.get("productKey") or "")
            known = tuya_panels.PRODUCTS.get(product)
            self._tuya = {
                CONF_HOST: info.get("ip", ""),
                CONF_DEVICE_ID: choice if info else "",
                CONF_PROTOCOL: str(info.get("version") or "3.5"),
                CONF_PRODUCT: product,
                CONF_LAYOUT: known[2] if known else AUTO,
            }
            return await self.async_step_tuya_device()
        configured = {i.upper() for i in self._async_current_ids(include_ignore=False) if i}
        found = await tuya_link.discover()
        self._lan = {k: v for k, v in found.items() if k.upper() not in configured}
        if not self._lan:
            return await self.async_step_tuya_device()
        choices = {
            dev_id: f"{info.get('ip')}  {dev_id}  (protocol {info.get('version', '?')})"
            + (f"  {tuya_panels.PRODUCTS[info['productKey']][0]}" if info.get("productKey") in tuya_panels.PRODUCTS else "")
            for dev_id, info in sorted(self._lan.items(), key=lambda kv: tuple(int(p) for p in str(kv[1].get("ip", "0")).split(".") if p.isdigit()))
        }
        choices[OTHER] = "Not listed: enter it by hand"
        return self.async_show_form(
            step_id="tuya",
            data_schema=vol.Schema({vol.Required(CONF_DEVICE_ID): vol.In(choices)}),
            description_placeholders={"count": str(len(self._lan))},
        )

    async def async_step_tuya_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        defaults = {**self._tuya, **(user_input or {})}
        if user_input is not None:
            data, errors = await self._check_tuya({**user_input, CONF_PRODUCT: self._tuya.get(CONF_PRODUCT, "")})
            if not errors:
                await self.async_set_unique_id(data[CONF_ADDRESS], raise_on_progress=False)
                self._abort_if_unique_id_configured(updates={CONF_HOST: data[CONF_HOST]})
                owner = _owner(self.hass, data[CONF_ADDRESS], tuya_panels.FAMILY.id)
                if owner:
                    return self.async_abort(reason="in_use", description_placeholders={"owner": owner})
                tail = data[CONF_DEVICE_ID][-4:].upper()
                known = tuya_panels.PRODUCTS.get(data.get(CONF_PRODUCT, ""))
                title = known[1] if known else tuya_panels.FAMILY.title
                return self.async_create_entry(title=f"{title} {tail}", data=data)
        return self.async_show_form(
            step_id="tuya_device", data_schema=_tuya_schema(defaults), errors=errors
        )

    async def _check_tuya(self, user_input: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
        """Validate the form and talk to the device once. Returns entry data and form errors."""
        host = str(user_input.get(CONF_HOST, "")).strip()
        dev_id = str(user_input.get(CONF_DEVICE_ID, "")).strip()
        key = str(user_input.get(CONF_LOCAL_KEY, "")).strip()
        version = str(user_input.get(CONF_PROTOCOL, "3.5"))
        errors: dict[str, str] = {}
        if not host:
            errors[CONF_HOST] = "bad_host"
        if not DEVICE_ID.match(dev_id):
            errors[CONF_DEVICE_ID] = "bad_device_id"
        if len(key) != 16:
            errors[CONF_LOCAL_KEY] = "bad_key"
        layout_text = str(user_input.get(CONF_LAYOUT) or "").strip()
        auto = layout_text.lower() in ("", AUTO)
        layout: list[list[int | None]] = []
        if not auto:
            try:
                layout = tuya_panels.parse_layout(layout_text)
            except ValueError:
                errors[CONF_LAYOUT] = "bad_layout"
        if errors:
            return {}, errors
        try:
            dps = await tuya_link.probe(host, dev_id, key, version, [tuya_panels.PAINT_DP_ID])
        except tuya_proto.ProtocolError:
            return {}, {"base": "wrong_key"}
        except (OSError, TimeoutError, DriverError, ValueError):
            return {}, {"base": "cannot_connect"}
        if tuya_panels.DP_PAINT not in dps:
            return {}, {"base": "no_paint"}
        segments = tuya_panels.segments_from_paint(dps[tuya_panels.DP_PAINT]) or tuya_panels.DEFAULT_SEGMENTS
        if auto:
            layout = tuya_panels.parse_layout(tuya_panels.line_layout(segments))
        if any(c is not None and c > segments for row in layout for c in row):
            return {}, {CONF_LAYOUT: "too_many_panels"}
        data = {
            CONF_ADDRESS: dev_id.upper(),
            CONF_DRIVER: tuya_panels.FAMILY.id,
            CONF_HOST: host,
            CONF_DEVICE_ID: dev_id,
            CONF_LOCAL_KEY: key,
            CONF_PROTOCOL: version,
            CONF_LAYOUT: tuya_panels.format_layout(layout),
            CONF_SEGMENTS: segments,
            CONF_PRODUCT: str(user_input.get(CONF_PRODUCT) or ""),
            CONF_WIDTH: len(layout[0]),
            CONF_HEIGHT: len(layout),
        }
        return data, {}

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Wi-Fi devices: change the address, key or panel layout."""
        entry = self._get_reconfigure_entry()
        if entry.data.get(CONF_DRIVER) != tuya_panels.FAMILY.id:
            return self.async_abort(reason="not_reconfigurable")
        errors: dict[str, str] = {}
        defaults = {**entry.data, **(user_input or {})}
        if user_input is not None:
            user_input = {**user_input, CONF_DEVICE_ID: entry.data[CONF_DEVICE_ID], CONF_PRODUCT: entry.data.get(CONF_PRODUCT, "")}
            same_link = all(
                str(user_input.get(k, "")).strip() == str(entry.data.get(k, ""))
                for k in (CONF_HOST, CONF_LOCAL_KEY, CONF_PROTOCOL)
            )
            if same_link:
                # Only the layout changed. The running entry holds the device's one local
                # connection, so a test connection would fail: check the layout against the
                # segment count we already know.
                data, errors = self._relayout(entry, user_input.get(CONF_LAYOUT))
            else:
                data, errors = await self._check_tuya(user_input)
            if not errors:
                return self.async_update_reload_and_abort(entry, data={**entry.data, **data})
        schema = _tuya_schema(defaults, with_id=False)
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)


    @staticmethod
    def _relayout(entry: ConfigEntry, text: Any) -> tuple[dict[str, Any], dict[str, str]]:
        segments = int(entry.data.get(CONF_SEGMENTS) or tuya_panels.DEFAULT_SEGMENTS)
        if str(text or "").strip().lower() in ("", AUTO):
            text = tuya_panels.line_layout(segments)
        try:
            layout = tuya_panels.parse_layout(text)
        except ValueError:
            return {}, {CONF_LAYOUT: "bad_layout"}
        # Some controllers count from 1, so the segment count itself is a valid number.
        if any(c is not None and c > segments for row in layout for c in row):
            return {}, {CONF_LAYOUT: "too_many_panels"}
        return {
            CONF_LAYOUT: tuya_panels.format_layout(layout),
            CONF_WIDTH: len(layout[0]),
            CONF_HEIGHT: len(layout),
        }, {}


def _tuya_schema(defaults: dict[str, Any], *, with_id: bool = True) -> vol.Schema:
    fields: dict[Any, Any] = {vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str}
    if with_id:
        fields[vol.Required(CONF_DEVICE_ID, default=defaults.get(CONF_DEVICE_ID, ""))] = str
    fields[vol.Required(CONF_LOCAL_KEY, default=defaults.get(CONF_LOCAL_KEY, ""))] = str
    fields[vol.Required(CONF_PROTOCOL, default=str(defaults.get(CONF_PROTOCOL) or "3.5"))] = vol.In(
        list(tuya_proto.VERSIONS)
    )
    fields[vol.Required(CONF_LAYOUT, default=defaults.get(CONF_LAYOUT) or AUTO)] = str
    return vol.Schema(fields)
