"""Injector unit tests using fake controllers; never moves the real mouse."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from pocketdesk.input.coalesce import MoveAccumulator
from pocketdesk.input.keyboard import SendInputKeyboard, utf16_units
from pocketdesk.input.mouse import PynputMouse


class FakeMouseController:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self._position: Any = (0, 0)

    def move(self, dx: int, dy: int) -> None:
        self.calls.append(("move", dx, dy))

    def click(self, button: Any, count: int = 1) -> None:
        self.calls.append(("click", button, count))

    def press(self, button: Any) -> None:
        self.calls.append(("press", button))

    def release(self, button: Any) -> None:
        self.calls.append(("release", button))

    def scroll(self, dx: int, dy: int) -> None:
        self.calls.append(("scroll", dx, dy))

    @property
    def position(self) -> Any:
        return self._position

    @position.setter
    def position(self, value: Any) -> None:
        self.calls.append(("position", value))
        self._position = value


class FakeKeyboardController:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def press(self, key: Any) -> None:
        self.calls.append(("press", key))

    def release(self, key: Any) -> None:
        self.calls.append(("release", key))


def test_utf16_units_handles_bmp_and_emoji() -> None:
    units = utf16_units("Hello, World! ñ 😀")
    assert units[:5] == [ord("H"), ord("e"), ord("l"), ord("l"), ord("o")]
    assert 0xF1 in units
    assert units[-2:] == [0xD83D, 0xDE00]


def test_keyboard_text_uses_unicode_units() -> None:
    controller = FakeKeyboardController()
    sent: list[list[int]] = []
    keyboard = SendInputKeyboard(
        controller=controller, send_units=lambda units: sent.append(units)
    )
    keyboard.type_text("ab")
    assert sent == [[ord("a"), ord("b")]]
    assert controller.calls == []


def test_mouse_maps_buttons_and_zoom() -> None:
    controller = FakeMouseController()
    keyboard = FakeKeyboardController()
    mouse = PynputMouse(
        controller=controller,
        keyboard=keyboard,
        screen_size=lambda: (1000, 500),
    )

    mouse.move(3, -2)
    mouse.click("right", 2)
    mouse.down("middle")
    mouse.up("middle")
    mouse.scroll(1, -4)
    mouse.zoom(2)
    mouse.tap_abs(0.5, 0.5, "left")

    assert ("move", 3, -2) in controller.calls
    assert ("click", "right", 2) in controller.calls
    assert ("press", "middle") in controller.calls
    assert ("release", "middle") in controller.calls
    assert ("scroll", 1, -4) in controller.calls
    assert keyboard.calls == [
        ("press", "ctrl"),
        ("release", "ctrl"),
    ]
    assert controller.calls.count(("scroll", 0, 1)) == 2
    assert ("position", (500, 250)) in controller.calls


@pytest.mark.asyncio
async def test_move_accumulator_coalesces_and_flushes() -> None:
    applied: list[tuple[int, int]] = []
    accumulator = MoveAccumulator(
        lambda dx, dy: applied.append((dx, dy)), interval=0.01
    )

    accumulator.add(1, 2)
    accumulator.add(3, 4)
    await asyncio.sleep(0.03)
    assert applied == [(4, 6)]

    accumulator.add(-1, 0)
    accumulator.flush()
    assert applied == [(4, 6), (-1, 0)]
