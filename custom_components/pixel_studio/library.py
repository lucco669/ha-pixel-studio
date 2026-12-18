"""The shared library: saved items (any action, see sources.py) and playlists."""

from __future__ import annotations

import copy
import logging
from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .sources import thumbnail, validate_action

_LOGGER = logging.getLogger(__name__)

SIGNAL_SLOTS = f"{DOMAIN}_slots"
SIGNAL_LIBRARY = f"{DOMAIN}_library"
EXPORT_FORMAT = "pixel_studio.library"
MAX_ITEMS = 300
MAX_PLAYLISTS = 50
MAX_STEPS = 100
LIGHT_KEYS = ("picture", "animation")


def _name(value: Any) -> str:
    name = str(value or "").strip()
    if not 1 <= len(name) <= 80:
        raise ValueError("give it a name of 1-80 characters")
    return name


class Library:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store: Store = Store(hass, 1, f"{DOMAIN}.library")
        self.data: dict[str, Any] = {"items": [], "playlists": [], "slots": {}}

    async def async_load(self) -> None:
        stored = await self.store.async_load()
        if isinstance(stored, dict):
            self.data["items"] = [i for i in stored.get("items", []) if isinstance(i, dict) and "action" in i]
            self.data["playlists"] = [p for p in stored.get("playlists", []) if isinstance(p, dict)]
            self.data["slots"] = stored.get("slots") if isinstance(stored.get("slots"), dict) else {}
            # Items saved by older versions may hold raw effect settings: store them cleaned.
            changed = False
            for item in self.data["items"]:
                action = item["action"]
                if not isinstance(action, dict) or action.get("type") != "effect":
                    continue
                try:
                    clean = validate_action(None, action)
                except (ValueError, TypeError):
                    continue
                if clean != action:
                    item["action"] = clean
                    changed = True
            if changed:
                await self.store.async_save(self.data)

    async def _save(self) -> None:
        await self.store.async_save(self.data)
        self._notify()

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_LIBRARY)

    # ----------------------------------------------------------------- reading
    def item(self, item_id: str) -> dict[str, Any]:
        for item in self.data["items"]:
            if item["id"] == item_id or item["name"] == item_id:
                return item
        raise ValueError(f"library item {item_id!r} not found")

    def playlist(self, playlist_id: str) -> dict[str, Any]:
        for pl in self.data["playlists"]:
            if pl["id"] == playlist_id or pl["name"] == playlist_id:
                return pl
        raise ValueError(f"playlist {playlist_id!r} not found")

    def summary(self) -> dict[str, Any]:
        """Everything the page needs for its lists, without the heavy frame data."""
        items = []
        for item in self.data["items"]:
            action = item["action"]
            light = {k: v for k, v in action.items() if k not in ("frame", "frames", "durations")}
            if action.get("type") == "animation":
                light["frame_count"] = len(action.get("frames") or [])
            items.append({k: v for k, v in item.items() if k != "action"} | {"action": light})
        return {"items": items, "playlists": copy.deepcopy(self.data["playlists"])}

    # ------------------------------------------------------------ panel slots
    def slots(self, address: str) -> list[dict[str, Any]]:
        """What Pixel Studio stored in a panel's GIF slots (the panel cannot be asked)."""
        known = self.data["slots"].get(address, {})
        return [{"slot": int(s), **rec} for s, rec in sorted(known.items(), key=lambda kv: int(kv[0]))]

    async def remember_slot(self, address: str, slot: int, record: dict[str, Any] | None) -> None:
        panel = self.data["slots"].setdefault(address, {})
        if record is None:
            panel.pop(str(slot), None)
        else:
            panel[str(slot)] = record
        await self._save()
        async_dispatcher_send(self.hass, SIGNAL_SLOTS)

    # ----------------------------------------------------------------- writing
    async def save_item(
        self,
        name: Any,
        action: dict[str, Any],
        *,
        item_id: str | None = None,
        favorite: bool | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        action = copy.deepcopy(validate_action(self.hass, action))
        if action["type"] in ("off",):
            raise ValueError("'off' cannot be saved as an item")
        if action["type"] == "item":
            raise ValueError("an item cannot point to another item")
        now = dt_util.utcnow().isoformat()
        existing = None
        if item_id:
            existing = next((i for i in self.data["items"] if i["id"] == item_id), None)
            if existing is None:
                raise ValueError("the item to replace no longer exists")
        elif len(self.data["items"]) >= MAX_ITEMS:
            raise ValueError(f"the library holds at most {MAX_ITEMS} items")
        record = {
            "id": existing["id"] if existing else uuid4().hex[:12],
            "name": _name(name),
            "action": action,
            "favorite": bool(favorite if favorite is not None else (existing or {}).get("favorite", False)),
            **thumbnail(self.hass, action),
            "created": (existing or {}).get("created", now),
            "updated": now,
        }
        if existing:
            self.data["items"][self.data["items"].index(existing)] = record
        else:
            self.data["items"].append(record)
        if persist:
            await self._save()
        return record

    async def update_item(self, item_id: str, *, name: Any = None, favorite: bool | None = None) -> None:
        item = self.item(item_id)
        if name is not None:
            item["name"] = _name(name)
        if favorite is not None:
            item["favorite"] = bool(favorite)
        item["updated"] = dt_util.utcnow().isoformat()
        await self._save()

    async def delete_item(self, item_id: str) -> None:
        item = self.item(item_id)
        self.data["items"].remove(item)
        for pl in self.data["playlists"]:
            pl["steps"] = [s for s in pl["steps"] if s["item"] != item["id"]]
        await self._save()

    async def save_playlist(
        self, name: Any, steps: Any, *, loop: bool = True, shuffle: bool = False, playlist_id: str | None = None
    ) -> dict[str, Any]:
        if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
            raise ValueError(f"a playlist needs 1-{MAX_STEPS} steps")
        clean = []
        for step in steps:
            item = self.item(str(step.get("item", "")))
            if item["action"].get("type") == "playlist":
                raise ValueError("a playlist cannot contain another playlist")
            seconds = float(step.get("seconds", 30))
            if not 3 <= seconds <= 86400:
                raise ValueError("each step plays 3 s to 24 h")
            clean.append({"item": item["id"], "seconds": seconds})
        existing = None
        if playlist_id:
            existing = next((p for p in self.data["playlists"] if p["id"] == playlist_id), None)
            if existing is None:
                raise ValueError("the playlist to replace no longer exists")
        elif len(self.data["playlists"]) >= MAX_PLAYLISTS:
            raise ValueError(f"at most {MAX_PLAYLISTS} playlists")
        record = {
            "id": existing["id"] if existing else uuid4().hex[:12],
            "name": _name(name),
            "steps": clean,
            "loop": bool(loop),
            "shuffle": bool(shuffle),
        }
        if existing:
            self.data["playlists"][self.data["playlists"].index(existing)] = record
        else:
            self.data["playlists"].append(record)
        await self._save()
        return record

    async def delete_playlist(self, playlist_id: str) -> None:
        self.data["playlists"].remove(self.playlist(playlist_id))
        await self._save()

    # ----------------------------------------------------------------- files
    def export(self) -> dict[str, Any]:
        """The saved items as a file the user can keep or load into another Home Assistant."""
        return {
            "format": EXPORT_FORMAT,
            "version": 1,
            "items": [
                {"name": i["name"], "favorite": i.get("favorite", False), "action": copy.deepcopy(i["action"])}
                for i in self.data["items"]
            ],
        }

    async def import_records(self, records: list[Any]) -> dict[str, int]:
        """Add records from a file the user uploaded (a Pixel Studio export)."""
        have = {(i["name"], i["action"].get("type")) for i in self.data["items"]}
        added = skipped = 0
        for record in records:
            if len(self.data["items"]) >= MAX_ITEMS:
                skipped += 1
                continue
            action = _record_action(record)
            if action is None:
                skipped += 1
                continue
            name = str(record.get("name") or "Imported design").strip()[:80] or "Imported design"
            if (name, action.get("type")) in have:
                skipped += 1
                continue
            try:
                await self.save_item(name, action, favorite=bool(record.get("favorite")), persist=False)
            except (ValueError, vol.Invalid, TypeError) as err:
                _LOGGER.debug("skipped imported design %s: %s", name, err)
                skipped += 1
                continue
            have.add((name, action.get("type")))
            added += 1
        if added:
            await self._save()
        return {"added": added, "skipped": skipped}


def _record_action(record: Any) -> dict[str, Any] | None:
    """The action of one uploaded record, or None when it is not something we can show."""
    if not isinstance(record, dict) or not isinstance(record.get("action"), dict):
        return None
    return record["action"]
