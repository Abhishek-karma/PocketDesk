"""Global panic hotkey registration (SECURITY.md §9)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol

LOGGER = logging.getLogger("pocketdesk.input.hotkeys")

_MODIFIERS = {
    "ctrl": "<ctrl>",
    "alt": "<alt>",
    "shift": "<shift>",
    "win": "<cmd>",
    "cmd": "<cmd>",
}
_NAMED = {
    "enter": "<enter>",
    "esc": "<esc>",
    "tab": "<tab>",
    "space": "<space>",
    "backspace": "<backspace>",
    "delete": "<delete>",
    "home": "<home>",
    "end": "<end>",
    "pageup": "<page_up>",
    "pagedown": "<page_down>",
    "up": "<up>",
    "down": "<down>",
    "left": "<left>",
    "right": "<right>",
    "insert": "<insert>",
    "printscreen": "<print_screen>",
    "capslock": "<caps_lock>",
}


def to_pynput_hotkey(hotkey: str) -> str:
    """Convert ``ctrl+alt+shift+p`` to pynput's ``<ctrl>+<alt>+<shift>+p``."""
    parts: list[str] = []
    for raw in hotkey.split("+"):
        name = raw.strip().lower()
        if not name:
            continue
        if name in _MODIFIERS:
            parts.append(_MODIFIERS[name])
        elif len(name) == 1:
            parts.append(name)
        elif name.startswith("f") and name[1:].isdigit():
            parts.append(f"<{name}>")
        elif name in _NAMED:
            parts.append(_NAMED[name])
        else:
            raise ValueError(f"unsupported hotkey key: {name}")
    if not parts:
        raise ValueError("empty hotkey")
    return "+".join(parts)


class HotkeyListener(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...


class PynputHotkeyListener:
    """Registers one global hotkey on a pynput listener thread."""

    def __init__(self, hotkey: str, callback: Callable[[], None]) -> None:
        self._combo = to_pynput_hotkey(hotkey)
        self._callback = callback
        self._listener: Any = None

    def start(self) -> None:
        from pynput import keyboard

        self._listener = keyboard.GlobalHotKeys({self._combo: lambda: self._callback()})
        self._listener.start()
        LOGGER.info("panic hotkey registered")

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
