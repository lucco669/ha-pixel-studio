"""Status board: each zone (or tile) of a device shows how one part of the house or server is doing.

A cell holds one or more checks. Each check reads an entity (state or attribute) or a template
and turns it into a level: ok, warn, err, or none (no data). The worst level of a cell's checks
wins (err, warn, none, ok) and picks its colour. The board repaints only when a colour changes,
and switches itself off when something else takes over the device.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from .canvas import parse_color, to_hex

if TYPE_CHECKING:
    from .player import PanelEngine

_LOGGER = logging.getLogger(__name__)

LEVELS = ("ok", "warn", "err", "none")
# Worst first: an error beats a warning, a warning beats missing data, missing data beats ok.
RANK = {"err": 3, "warn": 2, "none": 1, "ok": 0}
DEFAULT_COLORS = {"ok": "#00b000", "warn": "#ff7a00", "err": "#ff0000", "none": "#0030ff"}
LEVEL_WORDS = {
    "ok": "ok", "on": "ok", "true": "ok", "good": "ok", "green": "ok",
    "warn": "warn", "warning": "warn", "orange": "warn", "amber": "warn", "yellow": "warn",
    "err": "err", "error": "err", "bad": "err", "crit": "err", "critical": "err", "red": "err", "off": "err",
    "none": "none", "unknown": "none", "unavailable": "none", "": "none",
}
NO_DATA = ("unavailable", "unknown", "none", "")
RECHECK = timedelta(seconds=30)
MAX_CELLS = 64
MAX_CHECKS = 8
JOB = "status board"
# Devices with a switch-off timer go dark this long after the last update, so a board that
# Home Assistant stopped updating never shows old colours. Long enough for a restart.
KEEPALIVE_S = 300
KEEPALIVE_EVERY_S = 60
# The same colours go out again this often, so a write the device lost never sticks.
REPAINT_S = 60
# How long one paint may take before it counts as failed.
PAINT_TIMEOUT_S = 45


def _num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    return float(v)


def _states(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        v = v.split(",")
    return [str(x).strip().lower() for x in v if str(x).strip()]


CHECK_SCHEMA = vol.Schema(
    {
        vol.Optional("entity", default=""): cv.string,
        vol.Optional("attribute", default=""): cv.string,
        vol.Optional("template", default=""): cv.string,
        # number: compare against limits; state: lists of states; level: the value already is ok/warn/err/none.
        vol.Optional("rule", default="state"): vol.In(["number", "state", "level"]),
        vol.Optional("warn"): vol.Any(None, vol.All(_num)),
        vol.Optional("error"): vol.Any(None, vol.All(_num)),
        vol.Optional("below", default=False): cv.boolean,
        vol.Optional("ok_states", default=[]): vol.All(_states),
        vol.Optional("warn_states", default=[]): vol.All(_states),
        vol.Optional("error_states", default=[]): vol.All(_states),
        # No data when the entity has not reported for this long (minutes).
        vol.Optional("stale_minutes"): vol.Any(None, vol.All(_num, vol.Range(min=0))),
        vol.Optional("name", default=""): cv.string,
    },
    extra=vol.REMOVE_EXTRA,
)
CELL_SCHEMA = vol.Schema(
    {
        vol.Optional("label", default=""): cv.string,
        vol.Optional("checks", default=[]): vol.All([CHECK_SCHEMA], vol.Length(max=MAX_CHECKS)),
    },
    extra=vol.REMOVE_EXTRA,
)


def _color(v: Any) -> str:
    c = parse_color(str(v), (0, 0, 0))
    if isinstance(c, str):
        raise vol.Invalid("a status colour is one colour, not rainbow")
    return to_hex(c)


BOARD_SCHEMA = vol.Schema(
    {
        vol.Optional("enabled", default=False): cv.boolean,
        vol.Optional("cols"): vol.Any(None, vol.All(vol.Coerce(int), vol.Range(1, 16))),
        vol.Optional("rows"): vol.Any(None, vol.All(vol.Coerce(int), vol.Range(1, 16))),
        vol.Optional("colors", default={}): {vol.In(LEVELS): vol.All(_color)},
        vol.Optional("cells", default=[]): vol.All([CELL_SCHEMA], vol.Length(max=MAX_CELLS)),
    },
    extra=vol.REMOVE_EXTRA,
)


def validate_board(config: dict[str, Any]) -> dict[str, Any]:
    out = BOARD_SCHEMA(config)
    for i, cell in enumerate(out["cells"]):
        for check in cell["checks"]:
            if not check["entity"] and not check["template"]:
                raise vol.Invalid(f"Zone {i + 1}: a check needs an entity or a template")
            if check["rule"] == "number" and check.get("warn") is None and check.get("error") is None:
                raise vol.Invalid(f"Zone {i + 1}: a number check needs a warning or an error limit")
    return out


class StatusBoard:
    """Paints one device as a grid of status colours."""

    def __init__(self, hass: HomeAssistant, engine: PanelEngine, config: dict[str, Any] | None) -> None:
        self.hass = hass
        self.engine = engine
        try:
            self.config = validate_board(config or {})
        except vol.Invalid as err:
            _LOGGER.warning("%s: status board settings ignored: %s", engine.name, err)
            self.config = validate_board({})
        self.results: list[dict[str, Any]] = []
        self._painted: list[str] | None = None
        self._serial: int | None = None
        self._unsubs: list = []
        self._templates: dict[str, Template] = {}
        self._kept_at = 0.0
        self._keeping = False
        self._connected = False
        self._painted_at = 0.0
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ grid
    @property
    def grid(self) -> tuple[int, int]:
        """Columns and rows: the device's own zones for small devices, 3x2 tiles for pixel screens."""
        w, h = self.engine.width, self.engine.height
        cols, rows = self.config.get("cols"), self.config.get("rows")
        if cols and rows:
            return cols, rows
        if w * h <= 16:
            return w, h
        return 3, 2

    @property
    def enabled(self) -> bool:
        return bool(self.config.get("enabled"))

    def colors(self) -> dict[str, str]:
        return {**DEFAULT_COLORS, **self.config.get("colors", {})}

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self.stop()
        if not self.enabled:
            return
        entities = {c["entity"] for cell in self.config["cells"] for c in cell["checks"] if c["entity"]}
        if entities:
            self._unsubs.append(async_track_state_change_event(self.hass, list(entities), self._state_changed))
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, RECHECK))
        self._connected = self.engine.driver.connected
        self._unsubs.append(self.engine.driver.add_listener(self._link_changed))
        self._painted = None
        self._serial = None
        self.hass.async_create_task(self.refresh(force=True))

    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    @callback
    def _link_changed(self) -> None:
        """Back after a lost link or a power cut: the device may show anything, so paint again."""
        was, self._connected = self._connected, self.engine.driver.connected
        if self._connected and not was:
            self._painted = None
            self.hass.async_create_task(self.refresh())

    async def _keepalive(self, on: bool) -> None:
        """Renew (or cancel) the device's switch-off timer."""
        now = monotonic()
        if on and self._keeping and now - self._kept_at < KEEPALIVE_EVERY_S:
            return
        if not on and not self._keeping:
            return
        try:
            supported = await self.engine.driver.keepalive(KEEPALIVE_S if on else 0)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("%s: switch-off timer not set: %s", self.engine.name, err)
            return
        self._keeping = bool(on and supported)
        self._kept_at = now

    async def set_config(self, config: dict[str, Any]) -> None:
        self.config = validate_board(config)
        self._templates.clear()
        self._store()
        if not self.enabled:
            await self._keepalive(False)
        self.start()
        if not self.enabled:
            self.results = self.evaluate()
        self.engine._push(force=True)

    async def set_enabled(self, on: bool) -> None:
        await self.set_config({**self.config, "enabled": on})

    def _store(self) -> None:
        if self.engine.on_settings:
            self.engine.on_settings(status_board=self.config)

    @callback
    def _state_changed(self, event: Event) -> None:
        self.hass.async_create_task(self.refresh())

    @callback
    def _tick(self, now) -> None:
        self.hass.async_create_task(self.refresh())

    # ------------------------------------------------------------ evaluating
    def _template(self, text: str) -> Template:
        tpl = self._templates.get(text)
        if tpl is None:
            tpl = self._templates[text] = Template(text, self.hass)
        return tpl

    def _value(self, check: dict[str, Any]) -> tuple[Any, str, str | None]:
        """The raw value a check looks at, where it came from, and why there is none."""
        if check["template"]:
            try:
                return self._template(check["template"]).async_render(parse_result=False), "template", None
            except TemplateError as err:
                return None, "template", f"template error: {err}"
        entity = check["entity"]
        state = self.hass.states.get(entity)
        if state is None:
            return None, entity, f"{entity} does not exist"
        stale = check.get("stale_minutes")
        if stale:
            age = (dt_util.utcnow() - state.last_reported).total_seconds() / 60
            if age > stale:
                return None, entity, f"{entity} silent for {round(age)} min"
        if check["attribute"]:
            return state.attributes.get(check["attribute"]), f"{entity}.{check['attribute']}", None
        return state.state, entity, None

    def check_level(self, check: dict[str, Any]) -> tuple[str, str]:
        value, where, problem = self._value(check)
        name = check.get("name") or where
        if problem:
            return "none", problem
        text = "" if value is None else str(value).strip()
        if value is None or (text.lower() in NO_DATA and check["rule"] != "level"):
            return "none", f"{name}: no data"
        rule = check["rule"]
        if rule == "level":
            level = LEVEL_WORDS.get(text.lower())
            if level is None:
                return "none", f"{name}: '{text[:40]}' is not ok, warn, err or none"
            return level, f"{name}: {text}"
        if rule == "number":
            try:
                v = float(text)
            except ValueError:
                return "none", f"{name}: '{text[:40]}' is not a number"
            sign = "≤" if check["below"] else "≥"
            def hit(limit):
                return limit is not None and (v <= limit if check["below"] else v >= limit)
            if hit(check.get("error")):
                return "err", f"{name} = {text} {sign} {check['error']:g}"
            if hit(check.get("warn")):
                return "warn", f"{name} = {text} {sign} {check['warn']:g}"
            return "ok", f"{name} = {text}"
        low = text.lower()
        if low in check["error_states"]:
            return "err", f"{name} is {text}"
        if low in check["warn_states"]:
            return "warn", f"{name} is {text}"
        if check["ok_states"] and low not in check["ok_states"]:
            return "err", f"{name} is {text}"
        return "ok", f"{name} is {text}"

    def evaluate(self) -> list[dict[str, Any]]:
        cols, rows = self.grid
        cells = self.config["cells"]
        out = []
        for i in range(cols * rows):
            cell = cells[i] if i < len(cells) else {"label": "", "checks": []}
            checks = [dict(zip(("level", "why"), self.check_level(c), strict=True)) for c in cell["checks"]]
            level = max((c["level"] for c in checks), key=RANK.__getitem__) if checks else "none"
            out.append({"label": cell["label"], "level": level, "checks": checks})
        return out

    def frame(self, levels: list[str]) -> bytes:
        """The device's picture: each cell a block of its colour."""
        w, h = self.engine.width, self.engine.height
        cols, rows = self.grid
        rgb = {k: parse_color(v, (0, 0, 0)) for k, v in self.colors().items()}
        out = bytearray(w * h * 3)
        for y in range(h):
            r = min(rows - 1, y * rows // h)
            for x in range(w):
                c = min(cols - 1, x * cols // w)
                out[(y * w + x) * 3:(y * w + x) * 3 + 3] = bytes(rgb[levels[r * cols + c]])
        return bytes(out)

    async def refresh(self, force: bool = False) -> None:
        # One at a time: a paint that is still going out must not be cut short by the next check.
        async with self._lock:
            await self._refresh(force)

    async def _refresh(self, force: bool) -> None:
        self.results = self.evaluate()
        self.engine._push(force=True)
        if not self.enabled:
            return
        if self.engine.showing == "off":
            # Switched off: pause, and paint again when it comes back on.
            self._painted = None
            return
        # Something else took the device since the last paint: step aside.
        taken = self._serial is not None and self.engine.job_serial != self._serial and not force
        if taken and self.engine.status.get("origin") == "schedule":
            # A schedule rule made for this device: wait, and come back when its time is over.
            self._painted = None
            if self.engine.running:
                await self._keepalive(False)
                return
            taken = False
        if taken:
            _LOGGER.info("%s: status board off, the device now shows something else", self.engine.name)
            self.config = {**self.config, "enabled": False}
            self._store()
            self.stop()
            self._serial = None
            await self._keepalive(False)
            self.engine._push(force=True)
            return
        if not self.engine.driver.available:
            # Painted as soon as the device is back.
            self._painted = None
            return
        levels = [c["level"] for c in self.results]
        frame = self.frame(levels)
        same = levels == self._painted
        if same and not force and monotonic() - self._painted_at < REPAINT_S:
            await self._keepalive(True)
            return
        try:
            if not same or force:
                self._painted = None
                self._serial = serial = await self.engine.show_frames(
                    [frame], [1000], self.engine.width, self.engine.height, job=JOB, name="Status board"
                )
                if not await self.engine.settled(PAINT_TIMEOUT_S):
                    _LOGGER.debug("%s: status board paint failed, trying again", self.engine.name)
                    return
                if self.engine.job_serial != serial:
                    return  # something else took the device meanwhile
                self._kept_at = 0.0
            if not self.engine.running:
                await self.engine.show_again(frame)
            self._painted = levels
            self._painted_at = monotonic()
            await self._keepalive(True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("%s: status board could not paint: %s", self.engine.name, err)
            self._painted = None

    def snapshot(self) -> dict[str, Any]:
        cols, rows = self.grid
        if not self.results:
            self.results = self.evaluate()
        return {
            "config": self.config,
            "cols": cols,
            "rows": rows,
            "colors": self.colors(),
            "results": self.results,
        }
