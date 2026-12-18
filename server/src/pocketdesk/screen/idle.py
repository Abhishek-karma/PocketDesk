"""Idle-frame detection: signature diff, cursor tracking and cadence decisions."""

from __future__ import annotations

from typing import Protocol

SIGNATURE_WIDTH = 64
SIGNATURE_HEIGHT = 36
LARGE_CHANGE_FRACTION = 0.01
CELL_DELTA = 16

IDLE_FAST_AFTER = 1.0
IDLE_SLOW_AFTER = 10.0
IDLE_FAST_FPS = 2.0
IDLE_SLOW_FPS = 1.0
CURSOR_FPS_CAP = 10.0
CURSOR_BOOST_SECONDS = 0.5
RESTORE_SECONDS = 2.0

LARGE = "large"
SMALL = "small"
CURSOR = "cursor"
SKIP = "skip"


class RawFrame(Protocol):
    bgra: bytes
    width: int
    height: int


def signature_from_bgra(bgra: bytes, width: int, height: int) -> bytes:
    """Return a 64x36 grayscale signature of a BGRA buffer."""
    from PIL import Image

    image = Image.frombuffer("RGB", (width, height), bgra, "raw", "BGRX", 0, 1)
    reduced = image.resize((SIGNATURE_WIDTH, SIGNATURE_HEIGHT), Image.Resampling.BOX)
    return reduced.convert("L").tobytes()


def frame_signature(raw: RawFrame) -> bytes:
    return signature_from_bgra(raw.bgra, raw.width, raw.height)


def changed_fraction(
    previous: bytes, current: bytes, *, delta: int = CELL_DELTA
) -> float:
    """Fraction of signature cells whose brightness changed by more than delta."""
    if len(previous) != len(current) or not current:
        return 1.0
    changed = sum(
        1
        for before, after in zip(previous, current, strict=True)
        if abs(before - after) > delta
    )
    return changed / len(current)


class IdleTracker:
    """Decides whether a captured frame is worth encoding/sending."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._signature: bytes | None = None
        self._cursor: tuple[int, int] | None = None
        self._last_activity = float("-inf")
        self._restore_until = float("-inf")
        self._cursor_boost_until = float("-inf")

    def classify(
        self,
        signature: bytes,
        cursor: tuple[int, int] | None,
        now: float,
    ) -> str:
        previous = self._signature
        previous_cursor = self._cursor
        self._signature = signature
        self._cursor = cursor
        if previous is None:
            self._last_activity = now
            self._restore_until = now + RESTORE_SECONDS
            return LARGE
        fraction = changed_fraction(previous, signature)
        if fraction >= LARGE_CHANGE_FRACTION:
            self._last_activity = now
            self._restore_until = now + RESTORE_SECONDS
            return LARGE
        if cursor != previous_cursor:
            self._cursor_boost_until = now + CURSOR_BOOST_SECONDS
            return CURSOR
        if fraction > 0.0:
            return SMALL
        return SKIP

    def cadence(self, now: float, target_fps: float) -> float:
        """Return the effective capture fps cap at ``now``."""
        if now < self._cursor_boost_until:
            return max(1.0, min(target_fps, CURSOR_FPS_CAP))
        if now < self._restore_until:
            return max(1.0, target_fps)
        idle_for = now - self._last_activity
        if idle_for >= IDLE_SLOW_AFTER:
            return max(1.0, min(target_fps, IDLE_SLOW_FPS))
        if idle_for >= IDLE_FAST_AFTER:
            return max(1.0, min(target_fps, IDLE_FAST_FPS))
        return max(1.0, target_fps)
