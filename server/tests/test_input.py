"""Injector unit tests using fake controllers; never moves the real mouse."""

from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
from types import SimpleNamespace
from typing import Any

import pytest

from pocketdesk.input.coalesce import MoveAccumulator
from pocketdesk.input.keyboard import (
    SendInputKeyboard,
    _send_units_windows,
    utf16_units,
)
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


def test_keyboard_text_normalizes_crlf_and_skips_cr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = FakeKeyboardController()
    sent: list[list[int]] = []
    keyboard = SendInputKeyboard(
        controller=controller, send_units=lambda units: sent.append(units)
    )
    monkeypatch.setattr(keyboard, "_resolve", lambda name: name)
    keyboard.type_text("a\r\nb\rc\td")
    assert sent == [[ord("a")], [ord("b"), ord("c")], [ord("d")]]
    assert controller.calls == [
        ("press", "enter"),
        ("release", "enter"),
        ("press", "tab"),
        ("release", "tab"),
    ]


def test_keyboard_resolve_uses_vk_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    seen_vks: list[int] = []
    fake_keycode = SimpleNamespace(
        from_vk=lambda vk: seen_vks.append(vk) or f"vk:{vk}",
        from_char=lambda ch: f"char:{ch}",
    )
    fake_module = SimpleNamespace(Key=SimpleNamespace(), KeyCode=fake_keycode)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "pynput.keyboard", fake_module)
    kb = SendInputKeyboard(
        controller=FakeKeyboardController(), send_units=lambda _u: None
    )
    assert kb._resolve("c") == f"vk:{ord('C')}"
    assert kb._resolve("5") == f"vk:{ord('5')}"
    assert seen_vks == [ord("C"), ord("5")]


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


def test_pointer_abs_maps_rect_and_event_order() -> None:
    controller = FakeMouseController()
    mouse = PynputMouse(
        controller=controller,
        buttons={"left": "L", "right": "R", "middle": "M"},
        screen_size=lambda: (1000, 500),
    )
    rect = (320, 0, 320, 180)

    mouse.pointer_abs("down", 0.25, 0.5, "right", rect)
    mouse.pointer_abs("move", 0.75, 1.0, "right", rect)
    mouse.pointer_abs("up", 0.75, 0.0, "right", rect)
    mouse.tap_abs(0.5, 0.5, "middle", (100, 50, 401, 201))

    assert controller.calls == [
        ("position", (400, 90)),
        ("press", "R"),
        ("position", (559, 179)),
        ("position", (559, 0)),
        ("release", "R"),
        ("position", (300, 150)),
        ("click", "M", 1),
    ]


def test_tap_abs_without_rect_uses_screen_size() -> None:
    controller = FakeMouseController()
    mouse = PynputMouse(controller=controller, screen_size=lambda: (1000, 500))
    mouse.tap_abs(0.5, 0.5, "left")
    assert controller.calls == [
        ("position", (500, 250)),
        ("click", "left", 1),
    ]


class _Ki(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _Mi(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _Union(ctypes.Union):
    _fields_ = [("mi", _Mi), ("ki", _Ki)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]


def test_send_units_windows_builds_unicode_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_send_input(count: int, pointer: Any, size: int) -> int:
        events = ctypes.cast(pointer, ctypes.POINTER(_Input))
        seen["count"] = count
        seen["size"] = size
        seen["events"] = [
            (events[i].type, events[i].u.ki.wScan, events[i].u.ki.dwFlags)
            for i in range(count)
        ]
        return count

    class _Bomb:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError("shared ctypes.windll must not be touched")

    monkeypatch.setattr(ctypes, "windll", _Bomb(), raising=False)
    units = [ord("A"), 0xD83D, 0xDE00]
    _send_units_windows(units, user32=SimpleNamespace(SendInput=fake_send_input))

    assert seen["count"] == 6
    assert seen["size"] == ctypes.sizeof(_Input)
    assert seen["events"] == [
        (1, 65, 0x0004),
        (1, 65, 0x0006),
        (1, 0xD83D, 0x0004),
        (1, 0xD83D, 0x0006),
        (1, 0xDE00, 0x0004),
        (1, 0xDE00, 0x0006),
    ]


def test_send_units_windows_rejects_short_send_and_skips_empty() -> None:
    calls: list[int] = []

    def short_send(count: int, pointer: Any, size: int) -> int:
        calls.append(count)
        return 1

    user32 = SimpleNamespace(SendInput=short_send)
    _send_units_windows([], user32=user32)
    assert calls == []
    with pytest.raises(OSError, match="accepted 1 of 2"):
        _send_units_windows([65], user32=user32)


def test_send_units_uses_private_windll_and_restores_prototype(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression QA-001: type_text must never overwrite pynput's SendInput."""

    class _Bomb:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError("shared ctypes.windll must not be touched")

    seen: list[int] = []

    class FakeSendInput:
        def __init__(self) -> None:
            self.argtypes = ["original-argtypes"]
            self.restype = "original-restype"

        def __call__(self, count: int, pointer: Any, size: int) -> int:
            seen.append(count)
            return count

    fake_user32 = SimpleNamespace(SendInput=FakeSendInput())
    monkeypatch.setattr(ctypes, "windll", _Bomb(), raising=False)
    monkeypatch.setattr(ctypes, "WinDLL", lambda name: fake_user32, raising=False)
    _send_units_windows([ord("A")])
    assert seen == [2]
    assert fake_user32.SendInput.argtypes == ["original-argtypes"]
    assert fake_user32.SendInput.restype == "original-restype"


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
