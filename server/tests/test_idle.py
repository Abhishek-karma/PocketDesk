"""Unit tests for idle-frame signatures, thresholds and cadence decisions."""

from __future__ import annotations

import pytest

from pocketdesk.screen.idle import (
    CELL_DELTA,
    CURSOR,
    IDLE_FAST_AFTER,
    IDLE_SLOW_AFTER,
    LARGE,
    LARGE_CHANGE_FRACTION,
    RESTORE_SECONDS,
    SIGNATURE_HEIGHT,
    SIGNATURE_WIDTH,
    SKIP,
    SMALL,
    IdleTracker,
    changed_fraction,
    frame_signature,
    signature_from_bgra,
)

CELLS = SIGNATURE_WIDTH * SIGNATURE_HEIGHT


def _solid(
    width: int = 64, height: int = 36, *, b: int = 0, g: int = 0, r: int = 0
) -> bytes:
    return bytes((b, g, r, 255)) * (width * height)


def _changed_cells(count: int) -> bytes:
    data = bytearray(_solid())
    for index in range(count):
        offset = index * 4
        data[offset : offset + 4] = bytes((200, 200, 200, 255))
    return bytes(data)


def test_signature_is_64x36_gray_and_constant_for_solid_frame() -> None:
    signature = signature_from_bgra(_solid(), 64, 36)
    assert len(signature) == CELLS
    assert set(signature) == {0}
    assert changed_fraction(signature, signature) == 0.0

    red = signature_from_bgra(_solid(r=255), 64, 36)
    blue = signature_from_bgra(_solid(b=255), 64, 36)
    assert set(red) == {76}
    assert set(blue) == {29}
    assert changed_fraction(red, blue) == 1.0


def test_changed_fraction_uses_threshold_and_detects_size_mismatch() -> None:
    assert changed_fraction(bytes([100, 100]), bytes([100, 116]), delta=16) == 0.0
    assert changed_fraction(bytes([100, 100]), bytes([100, 117]), delta=16) == 0.5
    assert changed_fraction(bytes([100, 100]), bytes([116, 100]), delta=16) == 0.0
    assert changed_fraction(bytes([100, 100]), bytes([100]), delta=16) == 1.0
    assert changed_fraction(b"", b"") == 1.0
    assert CELL_DELTA == 16


def test_large_and_small_fractions_bracket_threshold() -> None:
    base = signature_from_bgra(_solid(), 64, 36)
    small = signature_from_bgra(_changed_cells(1), 64, 36)
    large = signature_from_bgra(_changed_cells(24), 64, 36)
    assert changed_fraction(base, small) == pytest.approx(1 / CELLS)
    assert changed_fraction(base, small) < LARGE_CHANGE_FRACTION
    assert changed_fraction(base, large) == pytest.approx(24 / CELLS)
    assert changed_fraction(base, large) >= LARGE_CHANGE_FRACTION


def test_frame_signature_accepts_raw_capture_like_object() -> None:
    class Raw:
        bgra = _solid()
        width = 64
        height = 36

    assert frame_signature(Raw()) == signature_from_bgra(_solid(), 64, 36)


def test_tracker_classifies_initial_static_small_and_large() -> None:
    tracker = IdleTracker()
    first = bytes(CELLS)
    small = bytes([0] * (CELLS - 1) + [100])
    large = bytes([128] * 24 + [0] * (CELLS - 24))

    assert tracker.classify(first, (10, 10), 0.0) == LARGE
    assert tracker.classify(first, (10, 10), 0.1) == SKIP
    assert tracker.classify(small, (10, 10), 0.2) == SMALL
    assert tracker.classify(small, (10, 10), 0.3) == SKIP
    assert tracker.classify(large, (10, 10), 0.4) == LARGE


def test_reset_clears_tracker_state() -> None:
    tracker = IdleTracker()
    tracker.classify(bytes(CELLS), None, 0.0)
    assert tracker.classify(bytes(CELLS), None, 0.1) == SKIP
    tracker.reset()
    assert tracker.classify(bytes(CELLS), None, 0.2) == LARGE
    assert tracker.cadence(0.3, 15.0) == 15.0


def test_cursor_only_change_boosts_cadence_with_cap() -> None:
    tracker = IdleTracker()
    signature = bytes(CELLS)
    assert tracker.classify(signature, (10, 10), 0.0) == LARGE
    assert tracker.classify(signature, (11, 10), 0.1) == CURSOR

    assert tracker.cadence(0.2, 15.0) == 10.0
    assert tracker.cadence(0.59, 15.0) == 10.0
    assert tracker.cadence(0.6, 15.0) == 15.0
    assert tracker.cadence(0.6, 5.0) == 5.0
    assert tracker.classify(signature, (12, 10), 0.7) == CURSOR
    assert tracker.cadence(0.8, 30.0) == 10.0


def test_cadence_steps_down_while_idle_and_small_change_keeps_idle() -> None:
    tracker = IdleTracker()
    signature = bytes(CELLS)
    assert tracker.classify(signature, None, 0.0) == LARGE
    assert tracker.cadence(0.5, 15.0) == 15.0
    assert tracker.cadence(IDLE_FAST_AFTER, 15.0) == 15.0
    assert tracker.cadence(RESTORE_SECONDS, 15.0) == 2.0
    assert tracker.cadence(5.0, 15.0) == 2.0
    assert tracker.cadence(IDLE_SLOW_AFTER, 15.0) == 1.0

    small = bytes([0] * (CELLS - 1) + [100])
    assert tracker.classify(small, None, 10.5) == SMALL
    assert tracker.cadence(11.0, 15.0) == 1.0
    assert tracker.cadence(12.0, 1.0) == 1.0
    assert tracker.cadence(12.0, 0.5) == 1.0


def test_large_change_restores_target_fps_for_two_seconds() -> None:
    tracker = IdleTracker()
    assert tracker.classify(bytes(CELLS), None, 0.0) == LARGE
    assert tracker.cadence(12.0, 15.0) == 1.0

    changed = bytes([200] * CELLS)
    assert tracker.classify(changed, None, 12.0) == LARGE
    assert tracker.cadence(12.0 + RESTORE_SECONDS - 0.1, 15.0) == 15.0
    assert tracker.cadence(12.0 + RESTORE_SECONDS, 15.0) == 2.0
    assert tracker.cadence(22.0, 15.0) == 1.0
