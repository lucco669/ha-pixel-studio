"""Device finder: what every Bluetooth adapter and proxy hears, and what Pixel Studio can drive.

Only reads what Home Assistant's Bluetooth stack already collects (advertisements
and connection slots); it never connects to anything by itself.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .drivers import DRIVERS, match


@dataclass(frozen=True)
class Known:
    """A family we recognise but have no driver for (yet)."""

    id: str
    name: str
    app: str
    prefixes: tuple[str, ...]
    note: str = ""
    handled_by: str = ""  # an integration that already covers it


# Recognised by name. Status "planned": a driver is possible (open protocol facts exist).
KNOWN: tuple[Known, ...] = (
    Known("coolled", "CoolLED pixel sign / flexible screen", "CoolLED / CoolLEDX", ("CoolLED", "CoolLEDX", "CoolLEDM", "CoolLEDU", "CoolLEDA")),
    Known("lsled", "LED name badge", "Badge Magic / LED Badge", ("LSLED", "LED Badge", "LEDBadge")),
    Known("elk", "ELK-BLEDOM LED strip controller", "duoCo Strip / Lotus Lantern", ("ELK-BLEDOM", "ELK-BLEDOB", "ELK-BULB", "ELK-LAMPL", "MELK", "LEDBLE")),
    Known("triones", "Triones / HappyLighting strip", "HappyLighting", ("Triones", "QHM-", "Dream~", "LEDBlue", "Flash-")),
    Known("zengge", "Zengge / Magic Home BLE controller", "Magic Home / ZENGGE / LED Hue", ("LEDnetWF", "IOTB", "BLE-LED", "LEDnet")),
    Known("sp", "SP-series pixel strip controller", "LED Chord / BanlanX", ("SP110E", "SP105E", "SP107E", "SP108E", "SP6", "SP5")),
    Known("bjled", "BJ_LED strip controller", "BJ_LED", ("BJ_LED",)),
    Known("ledble_generic", "Generic BLE LED controller", "various", ("LED-", "LEDDMX", "Halo", "MS-LED")),
    Known("govee", "Govee light", "Govee Home", ("Govee_", "ihoment_", "GBK_", "Minger_"), handled_by="govee-ble-lights / govee_light_local"),
    Known("karaoke", "Bluetooth karaoke microphone", "varies", ("KTV", "Karaoke", "K-Mic", "WS-858", "Q37", "Q9", "MIC-")),
)


def known_for(name: str) -> Known | None:
    for k in KNOWN:
        if any(name.startswith(p) for p in k.prefixes):
            return k
    return None


def _now() -> float:
    return time.monotonic()


def _allocations(scanner: Any) -> dict[str, Any] | None:
    try:
        alloc = scanner.get_allocations()
    except Exception:  # noqa: BLE001 - older stacks, local adapters
        return None
    if alloc is None:
        return None
    return {"slots": alloc.slots, "free": alloc.free, "allocated": [a.upper() for a in alloc.allocated]}


def _owners(hass: HomeAssistant) -> dict[str, str]:
    """Bluetooth address -> the integration whose device it is."""
    out: dict[str, str] = {}
    # Only enabled entries: a disabled integration does not hold the device.
    entries = {e.entry_id: e for e in hass.config_entries.async_entries() if e.disabled_by is None}
    for device in dr.async_get(hass).devices.values():
        addresses = [v.upper() for k, v in device.connections if k == dr.CONNECTION_BLUETOOTH]
        if not addresses:
            continue
        domains = [entries[e].domain for e in device.config_entries if e in entries]
        if not domains:
            continue
        domain = DOMAIN if DOMAIN in domains else domains[0]
        for a in addresses:
            out.setdefault(a, domain)
    for e in entries.values():
        if e.disabled_by is None and e.domain != DOMAIN:
            addr = str(e.data.get("address") or "").upper()
            if len(addr) == 17:
                out.setdefault(addr, e.domain)
    return out


def scan(hass: HomeAssistant, *, everything: bool = False) -> dict[str, Any]:
    """Scanners with their connection slots, and devices with what each scanner hears."""
    from . import engines  # noqa: PLC0415

    now = _now()
    ours = engines(hass)
    owners = _owners(hass)
    names: dict[str, str] = {a: e.name for a, e in ours.items()}
    scanners: list[dict[str, Any]] = []
    devices: dict[str, dict[str, Any]] = {}

    for scanner in bluetooth.async_current_scanners(hass):
        source = scanner.source.upper()
        try:
            last = round(scanner.time_since_last_detection(), 1)
        except Exception:  # noqa: BLE001
            last = None
        alloc = _allocations(scanner)
        scanners.append(
            {
                "source": source,
                "name": re.sub(r"\s*\([0-9A-Fa-f:]{17}\)$", "", scanner.name or source),
                "connectable": scanner.connectable,
                "scanning": bool(getattr(scanner, "scanning", True)),
                "last_detection_s": last,
                "slots": alloc,
            }
        )
        stamps = getattr(scanner, "discovered_device_timestamps", {}) or {}
        for address, (device, adv) in scanner.discovered_devices_and_advertisement_data.items():
            address = address.upper()
            seen = stamps.get(address) or stamps.get(address.lower())
            age = round(now - seen, 1) if seen else None
            entry = devices.setdefault(
                address,
                {
                    "address": address,
                    "name": adv.local_name or device.name or "",
                    "uuids": set(),
                    "manufacturer_ids": set(),
                    "heard": [],
                    "connectable": False,
                },
            )
            if adv.local_name and not entry["name"]:
                entry["name"] = adv.local_name
            entry["uuids"].update(u.lower() for u in adv.service_uuids)
            entry["manufacturer_ids"].update(adv.manufacturer_data)
            entry["connectable"] = entry["connectable"] or scanner.connectable
            entry["heard"].append({"source": source, "rssi": adv.rssi, "age_s": age, "connectable": scanner.connectable})

    # Our own devices are often connected and silent: list them anyway.
    for address, engine in ours.items():
        entry = devices.setdefault(
            address,
            {"address": address, "name": engine.name, "uuids": set(), "manufacturer_ids": set(), "heard": [], "connectable": True},
        )
        facts = engine.driver.facts()
        entry["link"] = {k: facts.get(k) for k in ("connected", "source", "rssi", "error")}
        entry["transport"] = engine.driver.TRANSPORT

    # Screens that are part of joined screens: held by that device, not addable on their own.
    part_of: dict[str, str] = {}
    for address, engine in ours.items():
        for member in getattr(engine.driver, "members", ()):
            part_of[member.address] = engine.name
            names.setdefault(member.address, member.name)
            entry = devices.setdefault(
                member.address,
                {"address": member.address, "name": "", "uuids": set(), "manufacturer_ids": set(), "heard": [], "connectable": True},
            )
            entry["name"] = entry["name"] or member.name
            facts = member.facts()
            entry["link"] = {k: facts.get(k) for k in ("connected", "source", "rssi", "error")}

    out: list[dict[str, Any]] = []
    for address, d in devices.items():
        name = d["name"] if d["name"] and d["name"].replace("-", ":").upper() != address else ""
        cls = DRIVERS.get(ours[address].driver.FAMILY.id) if address in ours else match(name, d["uuids"], d["manufacturer_ids"])
        known = None if cls else known_for(name)
        owner = DOMAIN if address in ours or address in part_of else owners.get(address)
        if address in part_of:
            status = "added"
        elif cls:
            status = "added" if address in ours else "supported"
        elif known and known.handled_by:
            status = "other"
        elif known:
            status = "planned"
        else:
            status = "unknown"
        if owner and owner != DOMAIN and status in ("supported", "unknown", "planned"):
            status = "in_use" if status == "supported" else "other"
        if not everything and status == "unknown" and not name:
            continue
        heard = sorted(d["heard"], key=lambda h: -(h["rssi"] or -999))
        best = next((h for h in heard if h["connectable"]), None)
        out.append(
            {
                "address": address,
                "name": name or names.get(address, ""),
                "status": status,
                "family": cls.FAMILY.id if cls else (known.id if known else None),
                "family_name": cls.FAMILY.name if cls else (known.name if known else None),
                "app": cls.FAMILY.app if cls else (known.app if known else None),
                "kind": cls.FAMILY.kind if cls else None,
                "owner": owner,
                "connectable": d["connectable"],
                "heard": heard,
                "best": best["source"] if best else None,
                "link": d.get("link"),
                "transport": d.get("transport", "bluetooth"),
                "part_of": part_of.get(address),
                "uuids": sorted(d["uuids"])[:6],
                "manufacturer_ids": sorted(d["manufacturer_ids"])[:4],
            }
        )
    order = {"added": 0, "supported": 1, "in_use": 2, "planned": 3, "other": 4, "unknown": 5}
    out.sort(key=lambda d: (order[d["status"]], -(d["heard"][0]["rssi"] if d["heard"] else -999)))
    names_by_source = {s["source"]: s["name"] for s in scanners}
    for s in scanners:
        if s["slots"]:
            s["slots"]["holders"] = [
                {"address": a, "name": names.get(a) or next((d["name"] for d in out if d["address"] == a), "")}
                for a in s["slots"]["allocated"]
            ]
    return {
        "scanners": sorted(scanners, key=lambda s: (not s["connectable"], s["name"])),
        "devices": out,
        "source_names": names_by_source,
        "drivers": [
            {"id": c.FAMILY.id, "name": c.FAMILY.name, "app": c.FAMILY.app, "kind": c.FAMILY.kind, "note": c.FAMILY.note}
            for c in DRIVERS.values()
        ],
        "planned": [{"id": k.id, "name": k.name, "app": k.app} for k in KNOWN if not k.handled_by],
    }
