"""Cursor image and snapshot value types."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CursorImage:
    """A cursor bitmap as premultiplied BGRA with its hotspot."""

    width: int
    height: int
    hotspot_x: int
    hotspot_y: int
    bgra: bytes


@dataclass(frozen=True)
class CursorSnapshot:
    """Cursor position in desktop pixels plus its image (or ``None`` ring)."""

    x: int
    y: int
    image: CursorImage | None
