"""Loading pictures safely: uploads, allowed paths, /local/ and /media/ files, web addresses,
cameras and media player covers."""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 8 * 1024 * 1024


def _read_limited(file: Path) -> bytes:
    """Read at most one byte past the limit, so oversized files are refused without loading them."""
    if not file.is_file():
        raise ServiceValidationError(f"{file} is not a file")
    with file.open("rb") as fh:
        return fh.read(MAX_IMAGE_BYTES + 1)


def _read_allowed_path(hass: HomeAssistant, path: str) -> bytes:
    """Executor job: the allowlist check resolves the path on disk, so it runs here with the read."""
    if not hass.config.is_allowed_path(path):
        raise ServiceValidationError(f"{path} is not in allowlist_external_dirs")
    return _read_limited(Path(path))


def _read_inside(base: str, relative: str) -> bytes:
    """Executor job: read `relative` below `base`, refusing anything that resolves outside it."""
    root = Path(base).resolve()
    target = (root / unquote(relative)).resolve()
    if not target.is_relative_to(root):
        raise ServiceValidationError("the image must be inside the folder its URL names")
    return _read_limited(target)


def _local_image(hass: HomeAssistant, url: str) -> tuple[str, str]:
    """Map /local/... and /media/<source>/... to (folder, path inside it)."""
    local = url.split("?", 1)[0]
    if local.startswith("/local/"):
        return hass.config.path("www"), local[len("/local/") :]
    if local.startswith("/media/"):
        source, _, rest = local[len("/media/") :].partition("/")
        folder = hass.config.media_dirs.get(source)
        if folder and rest:
            return folder, rest
    raise ServiceValidationError("relative URLs must start with /local/ or /media/<media folder>/")


async def download(hass: HomeAssistant, url: str) -> bytes:
    session = async_get_clientsession(hass)
    chunks: list[bytes] = []
    size = 0
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            if (resp.content_length or 0) > MAX_IMAGE_BYTES:
                raise ServiceValidationError("image is larger than 8 MB")
            async for chunk in resp.content.iter_chunked(64 * 1024):
                size += len(chunk)
                if size > MAX_IMAGE_BYTES:
                    raise ServiceValidationError("image is larger than 8 MB")
                chunks.append(chunk)
    except (aiohttp.ClientError, TimeoutError) as err:
        raise HomeAssistantError(f"Could not download the image: {err}") from err
    return b"".join(chunks)


async def fetch_image(hass: HomeAssistant, url: str | None = None, path: str | None = None, data_b64: str | None = None) -> bytes:
    if data_b64:
        try:
            raw = base64.b64decode(data_b64.split(",", 1)[-1])
        except (ValueError, TypeError) as err:
            raise ServiceValidationError("data is not base64") from err
    elif path:
        raw = await hass.async_add_executor_job(_read_allowed_path, hass, path)
    elif url:
        url = url.strip()
        if url.startswith("/"):
            folder, relative = _local_image(hass, url)
            raw = await hass.async_add_executor_job(_read_inside, folder, relative)
        elif url.lower().startswith(("http://", "https://")):
            raw = await download(hass, url)
        else:
            raise ServiceValidationError("the URL must start with http://, https://, /local/ or /media/")
    else:
        raise ServiceValidationError("give url, path or data")
    if len(raw) > MAX_IMAGE_BYTES:
        raise ServiceValidationError("image is larger than 8 MB")
    return raw


async def camera_image(hass: HomeAssistant, entity_id: str) -> bytes:
    from homeassistant.components.camera import async_get_image  # noqa: PLC0415

    image = await async_get_image(hass, entity_id, timeout=10)
    return image.content


def _entity(hass: HomeAssistant, domain: str, entity_id: str) -> Any:
    components = hass.data.get("entity_components") or {}
    component = components.get(domain)
    return component.get_entity(entity_id) if component else None


async def media_image(hass: HomeAssistant, entity_id: str) -> bytes | None:
    """The cover of what a media player plays, or None."""
    entity = _entity(hass, "media_player", entity_id)
    if entity is not None:
        try:
            content, _ctype = await entity.async_get_media_image()
        except Exception as err:  # noqa: BLE001 - integrations raise anything here
            _LOGGER.debug("cover of %s: %s", entity_id, err)
            content = None
        if content:
            return content
    state = hass.states.get(entity_id)
    picture = state.attributes.get("entity_picture") if state else None
    if isinstance(picture, str) and picture.lower().startswith(("http://", "https://")):
        try:
            return await download(hass, picture)
        except (HomeAssistantError, ServiceValidationError):
            return None
    return None
