"""One step of a frame source: what the engine shows next and for how long."""

from __future__ import annotations

import asyncio
from typing import NamedTuple


class Show(NamedTuple):
    # w*h*3 bytes of RGB, row-major.
    frame: bytes
    # Seconds until the next step (0 = as soon as the panel takes it); None = keep it, the source is done.
    hold: float | None
    # Set by the source when it wants to redraw before `hold` ends (a sensor changed...).
    wake: asyncio.Event | None = None
