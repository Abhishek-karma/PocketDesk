"""Media, presentation and system actions for Windows."""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from typing import Any, Protocol


class _KeyboardController(Protocol):
    def press(self, key: Any) -> None: ...

    def release(self, key: Any) -> None: ...


_MEDIA_ATTRIBUTES = {
    "playpause": "media_play_pause",
    "next": "media_next",
    "prev": "media_previous",
    "volup": "media_volume_up",
    "voldown": "media_volume_down",
    "mute": "media_volume_mute",
}

_PRESENT_ATTRIBUTES = {
    "next": "page_down",
    "prev": "page_up",
    "start": "f5",
    "end": "esc",
}


def _keyboard_keys() -> tuple[Any, Any]:
    from pynput.keyboard import Key, KeyCode

    return Key, KeyCode


def _windows_lock() -> None:
    if not ctypes.windll.user32.LockWorkStation():
        raise OSError("LockWorkStation failed")


def _windows_suspend() -> None:
    if not ctypes.windll.powrprof.SetSuspendState(0, 0, 0):
        raise OSError("SetSuspendState failed")


class MediaKeys:
    """Media keys and presentation shortcuts through pynput; system via Win32."""

    def __init__(
        self,
        controller: _KeyboardController | None = None,
        lock: Callable[[], None] | None = None,
        suspend: Callable[[], None] | None = None,
    ) -> None:
        if controller is None:
            from pynput.keyboard import Controller

            controller = Controller()
        self._controller = controller
        self._lock = lock or _windows_lock
        self._suspend = suspend or _windows_suspend

    def _press(self, key: Any) -> None:
        self._controller.press(key)
        self._controller.release(key)

    def media(self, action: str) -> None:
        key, _keycode = _keyboard_keys()
        self._press(getattr(key, _MEDIA_ATTRIBUTES[action]))

    def present(self, action: str) -> None:
        key, keycode = _keyboard_keys()
        if action == "blank":
            self._press(keycode.from_char("b"))
            return
        self._press(getattr(key, _PRESENT_ATTRIBUTES[action]))

    def system(self, action: str) -> None:
        if action == "lock":
            self._lock()
        elif action == "sleep":
            self._suspend()
        else:
            raise ValueError(f"unsupported system action: {action}")
