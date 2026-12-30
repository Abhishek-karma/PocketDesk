"""Windows keyboard injection: named keys via pynput, text via SendInput."""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Callable
from typing import Any, Protocol

from pocketdesk.protocol.messages import ALLOWED_KEYS

_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_INPUT_KEYBOARD = 1

_NAMED_ATTRIBUTES = {
    "enter": "enter",
    "esc": "esc",
    "tab": "tab",
    "space": "space",
    "backspace": "backspace",
    "delete": "delete",
    "home": "home",
    "end": "end",
    "pageup": "page_up",
    "pagedown": "page_down",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "shift": "shift",
    "ctrl": "ctrl",
    "alt": "alt",
    "win": "cmd",
    "cmd": "cmd",
    "capslock": "caps_lock",
    "insert": "insert",
    "printscreen": "print_screen",
}


class _KeyboardController(Protocol):
    def press(self, key: Any) -> None: ...

    def release(self, key: Any) -> None: ...


def utf16_units(text: str) -> list[int]:
    """Encode text as UTF-16 code units for KEYEVENTF_UNICODE."""
    data = text.encode("utf-16-le")
    return [data[index] | (data[index + 1] << 8) for index in range(0, len(data), 2)]


def _send_units_windows(units: list[int], *, user32: Any | None = None) -> None:
    """Send UTF-16 units through SendInput. Windows-only; tests inject a fake.

    Use a fresh ``WinDLL`` handle: pynput keeps its own prototype on the shared
    ``ctypes.windll.user32.SendInput`` function, and changing that prototype to
    our private ``_Input`` type made every later pynput key/click fail QA-001.
    """
    from ctypes import wintypes

    class _KeyboardInput(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _MouseInput(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _HardwareInput(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _InputUnion(ctypes.Union):
        _fields_ = [
            ("mi", _MouseInput),
            ("ki", _KeyboardInput),
            ("hi", _HardwareInput),
        ]

    class _Input(ctypes.Structure):
        _anonymous_ = ("i",)
        _fields_ = [("type", wintypes.DWORD), ("i", _InputUnion)]

    if not units:
        return
    inputs = (_Input * (2 * len(units)))()
    for index, unit in enumerate(units):
        for offset, flags in (
            (0, _KEYEVENTF_UNICODE),
            (1, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP),
        ):
            event = inputs[2 * index + offset]
            event.type = _INPUT_KEYBOARD
            event.ki = _KeyboardInput(0, unit, flags, 0, 0)
    if user32 is None:
        # A private WinDLL instance keeps its own SendInput function object.
        # Never mutate ctypes.windll.user32: pynput shares that one and its
        # prototype must remain compatible with pynput's INPUT structure.
        user32 = ctypes.WinDLL("user32")
    send_input = user32.SendInput

    # Set and restore the prototype on the selected handle. With a private
    # handle restoration is cosmetic; with an injected fake it keeps tests clean.
    previous_argtypes = getattr(send_input, "argtypes", None)
    previous_restype = getattr(send_input, "restype", None)
    # c_void_p accepts both our _Input array and pynput's INPUT structure.
    send_input.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    send_input.restype = wintypes.UINT
    try:
        sent = send_input(len(inputs), ctypes.byref(inputs), ctypes.sizeof(_Input))
    finally:
        if previous_argtypes is not None:
            send_input.argtypes = previous_argtypes
        if previous_restype is not None:
            send_input.restype = previous_restype
    if sent != len(inputs):
        raise OSError(f"SendInput accepted {sent} of {len(inputs)} events")


class SendInputKeyboard:
    """Real keyboard injector: pynput for named keys, SendInput for text."""

    def __init__(
        self,
        controller: _KeyboardController | None = None,
        send_units: Callable[[list[int]], None] | None = None,
    ) -> None:
        if controller is None:
            from pynput.keyboard import Controller

            controller = Controller()
        self._controller = controller
        self._send_units = send_units or _send_units_windows

    def _resolve(self, name: str) -> Any:
        if name not in ALLOWED_KEYS:
            raise ValueError(f"unsupported key: {name}")
        from pynput.keyboard import Key, KeyCode

        if len(name) == 1:
            if sys.platform == "win32" and name.isascii() and name.isalnum():
                return KeyCode.from_vk(ord(name.upper()))
            return KeyCode.from_char(name)
        if name.startswith("f") and name[1:].isdigit():
            return getattr(Key, name)
        return getattr(Key, _NAMED_ATTRIBUTES[name])

    def key(self, name: str, action: str) -> None:
        resolved = self._resolve(name)
        if action == "press":
            self._controller.press(resolved)
            self._controller.release(resolved)
        elif action == "down":
            self._controller.press(resolved)
        else:
            self._controller.release(resolved)

    def hotkey(self, keys: list[str]) -> None:
        resolved = [self._resolve(name) for name in keys]
        pressed: list[Any] = []
        try:
            for key in resolved:
                self._controller.press(key)
                pressed.append(key)
        finally:
            for key in reversed(pressed):
                self._controller.release(key)

    def type_text(self, text: str) -> None:
        buffer: list[str] = []

        def flush() -> None:
            if buffer:
                self._send_units(utf16_units("".join(buffer)))
                buffer.clear()

        normalized = text.replace("\r\n", "\n")
        for char in normalized:
            if char == "\r":
                continue
            if char == "\n":
                flush()
                self.key("enter", "press")
            elif char == "\t":
                flush()
                self.key("tab", "press")
            else:
                buffer.append(char)
        flush()
