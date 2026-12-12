"""Coalesce relative mouse moves into ~8 ms ticks (ARCHITECTURE.md)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

LOGGER = logging.getLogger("pocketdesk.input.coalesce")
MOVE_INTERVAL_SECONDS = 0.008


class MoveAccumulator:
    """Accumulate ``move`` deltas and apply the sum at most every ~8 ms."""

    def __init__(
        self,
        apply: Callable[[int, int], None],
        interval: float = MOVE_INTERVAL_SECONDS,
    ) -> None:
        self._apply = apply
        self._interval = interval
        self._dx = 0
        self._dy = 0
        self._handle: asyncio.TimerHandle | None = None

    def add(self, dx: int, dy: int) -> None:
        self._dx += dx
        self._dy += dy
        if self._handle is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No event loop (unit use): apply immediately rather than losing it.
            self.flush()
            return
        self._handle = loop.call_later(self._interval, self._on_timer)

    def flush(self) -> None:
        """Apply any pending delta immediately, preserving ordering with clicks."""
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        dx, dy = self._dx, self._dy
        self._dx = 0
        self._dy = 0
        if dx or dy:
            self._apply(dx, dy)

    def _on_timer(self) -> None:
        self._handle = None
        try:
            self.flush()
        except Exception:  # pragma: no cover - defensive: never kill the loop
            LOGGER.exception("mouse move injection failed")
