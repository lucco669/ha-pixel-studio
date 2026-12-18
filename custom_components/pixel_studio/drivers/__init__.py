"""Device drivers. Each one turns frames into one family's own protocol."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .base import Driver, DriverError, Family, NotSupported
from .fairy import FairyDriver
from .ipixel import IPixelDriver
from .joined import JoinedDriver
from .tuya_panels import TuyaPanelsDriver

DRIVERS: dict[str, type[Driver]] = {
    IPixelDriver.FAMILY.id: IPixelDriver,
    FairyDriver.FAMILY.id: FairyDriver,
    TuyaPanelsDriver.FAMILY.id: TuyaPanelsDriver,
    JoinedDriver.FAMILY.id: JoinedDriver,
}
DEFAULT_DRIVER = IPixelDriver.FAMILY.id


def driver_class(family: str | None) -> type[Driver]:
    try:
        return DRIVERS[family or DEFAULT_DRIVER]
    except KeyError as err:
        raise DriverError(f"Unknown device family {family!r}") from err


def create(hass: HomeAssistant, family: str | None, address: str, name: str, options: dict[str, Any] | None = None) -> Driver:
    return driver_class(family)(hass, address, name, options)


def match(name: str | None, uuids: Any = (), manufacturer_ids: Any = ()) -> type[Driver] | None:
    """The driver for a Bluetooth advertisement, if we have one."""
    for cls in DRIVERS.values():
        if cls.TRANSPORT != "bluetooth":
            continue
        if cls.FAMILY.matches(name, list(uuids or ()), manufacturer_ids):
            return cls
    return None


__all__ = ["DEFAULT_DRIVER", "DRIVERS", "Driver", "DriverError", "Family", "NotSupported", "create", "driver_class", "match"]
