"""Unit tests for cursor compositing, cropping and secure-desktop helpers."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pocketdesk.screen import cursor


def test_composite_image_blends_premultiplied_pixels() -> None:
    bgra = bytearray(bytes((255, 200, 40, 255)) * 3)
    image = cursor.CursorImage(
        width=2,
        height=1,
        hotspot_x=0,
        hotspot_y=0,
        bgra=bytes((10, 20, 30, 0, 100, 0, 0, 128)),
    )

    assert cursor.composite_image(bgra, 3, 1, image, 1, 0) is True
    assert tuple(bgra[0:4]) == (255, 200, 40, 255)
    assert tuple(bgra[4:8]) == (255, 200, 40, 255)
    assert tuple(bgra[8:12]) == (227, 100, 20, 255)


def test_composite_image_clips_to_bounds_and_skips_transparent() -> None:
    bgra = bytearray(bytes((10, 20, 30, 255)) * 4)
    transparent = cursor.CursorImage(2, 2, 0, 0, bytes(16))
    assert cursor.composite_image(bgra, 2, 2, transparent, 0, 0) is False
    assert bgra == bytearray(bytes((10, 20, 30, 255)) * 4)

    clipped = cursor.CursorImage(
        width=2,
        height=2,
        hotspot_x=0,
        hotspot_y=0,
        bgra=bytes((0, 0, 0, 0) * 3 + (50, 0, 0, 255)),
    )
    assert cursor.composite_image(bgra, 2, 2, clipped, -1, -1) is True
    assert tuple(bgra[0:4]) == (50, 0, 0, 255)
    assert bgra[4:] == bytes((10, 20, 30, 255)) * 3


def test_composite_ring_draws_centered_ring_and_clips() -> None:
    width = height = 32
    buffer = bytearray(width * height * 4)
    assert cursor.composite_ring(buffer, width, height, 16, 16) is True

    center = (16 * width + 16) * 4
    assert tuple(buffer[center : center + 4]) == (0, 0, 0, 0)
    white = (16 * width + 23) * 4
    assert tuple(buffer[white : white + 4]) == (255, 255, 255, 255)
    dark = (16 * width + 24) * 4
    assert tuple(buffer[dark : dark + 4]) == (16, 16, 20, 255)

    assert cursor.composite_ring(bytearray(width * height * 4), width, height, 0, 0)
    assert not cursor.composite_ring(
        bytearray(width * height * 4), width, height, -100, -100
    )


def test_composite_cursor_uses_hotspot_and_origin() -> None:
    value = bytes((0, 0, 0, 0) * 3 + (1, 2, 3, 255))
    image = cursor.CursorImage(2, 2, 1, 1, value)
    buffer = bytearray(10 * 10 * 4)
    snapshot = cursor.CursorSnapshot(105, 203, image)

    assert cursor.composite_cursor(buffer, 10, 10, snapshot, origin_x=100, origin_y=200)
    index = (3 * 10 + 5) * 4
    assert tuple(buffer[index : index + 4]) == (1, 2, 3, 255)

    assert cursor.composite_cursor(
        bytearray(10 * 10 * 4),
        10,
        10,
        cursor.CursorSnapshot(105, 205, None),
        origin_x=100,
        origin_y=200,
    )
    assert not cursor.composite_cursor(
        bytearray(10 * 10 * 4),
        10,
        10,
        cursor.CursorSnapshot(500, 500, None),
        origin_x=100,
        origin_y=200,
    )


def test_crop_cursor_trims_transparent_margin_and_keeps_hotspot() -> None:
    size = 4
    pixels = bytearray(size * size * 4)

    def put(x: int, y: int, value: int) -> None:
        index = (y * size + x) * 4
        pixels[index : index + 4] = bytes((value, value, value, 255))

    put(1, 1, 10)
    put(2, 2, 20)
    image = cursor._crop_cursor(bytes(pixels), size, 2, 1, 1)
    assert image is not None
    assert (image.width, image.height) == (2, 2)
    assert (image.hotspot_x, image.hotspot_y) == (2, 2)
    assert image.bgra == bytes(
        (10, 10, 10, 255, 0, 0, 0, 0, 0, 0, 0, 0, 20, 20, 20, 255)
    )
    assert cursor._crop_cursor(bytes(size * size * 4), size, 2, 0, 0) is None


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Default", False),
        ("default", False),
        ("Winlogon", True),
        ("", True),
        (None, True),
    ],
)
def test_secure_desktop_name(name: str | None, expected: bool) -> None:
    assert cursor.is_secure_desktop_name(name) is expected


def test_non_windows_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cursor.platform, "system", lambda: "Linux")
    assert cursor.input_desktop_name() == "Default"
    assert cursor.is_secure_desktop() is False
    assert cursor.WindowsCursorProvider().snapshot() is None


def test_enable_dpi_awareness_calls_shcore_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []
    fake_windll = SimpleNamespace(
        shcore=SimpleNamespace(
            SetProcessDpiAwareness=lambda value: calls.append(value)
        ),
        user32=SimpleNamespace(SetProcessDPIAware=lambda: calls.append("fallback")),
    )
    monkeypatch.setattr(cursor.platform, "system", lambda: "Windows")
    monkeypatch.setattr(cursor, "_DPI_SET", False)
    monkeypatch.setattr(cursor.ctypes, "windll", fake_windll, raising=False)

    cursor.enable_dpi_awareness()
    cursor.enable_dpi_awareness()

    assert calls == [2]
    assert cursor._DPI_SET is True


def test_enable_dpi_awareness_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    def broken(value: int) -> None:
        raise OSError("shcore unavailable")

    fake_windll = SimpleNamespace(
        shcore=SimpleNamespace(SetProcessDpiAwareness=broken),
        user32=SimpleNamespace(SetProcessDPIAware=lambda: calls.append("dpi")),
    )
    monkeypatch.setattr(cursor.platform, "system", lambda: "Windows")
    monkeypatch.setattr(cursor, "_DPI_SET", False)
    monkeypatch.setattr(cursor.ctypes, "windll", fake_windll, raising=False)

    cursor.enable_dpi_awareness()

    assert calls == ["dpi"]
