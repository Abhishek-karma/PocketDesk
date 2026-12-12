"""Injectable clock so time-dependent logic can be tested deterministically."""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    """Wall-clock seconds. Implementations return monotonically increasing values."""

    def now(self) -> float: ...


class SystemClock:
    """Production clock backed by :func:`time.time`."""

    def now(self) -> float:
        return time.time()


class FakeClock:
    """Manually advanced clock for tests."""

    def __init__(self, start: float = 1_000_000.0) -> None:
        self._now = start

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds
