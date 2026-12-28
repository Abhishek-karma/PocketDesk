"""Windows mouse injection via pynput, with injectable seams for tests."""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from typing import Any, Protocol

from pocketdesk.input.base import Rect


class _MouseController(Protocol):
    def move(self, dx: int, dy: int) -> None: ...

    def click(self, button: Any, count: int = 1) -> None: ...

    def press(self, button: Any) -> None: ...

    def release(self, button: Any) -> None: ...

    def scroll(self, dx: int, dy: int) -> None: ...

    @property
    def position(self) -> Any: ...

    @position.setter
    def position(self, value: Any) -> None: ...


class _KeyboardController(Protocol):
    def press(self, key: Any) -> None: ...

    def release(self, key: Any) -> None: ...


def _primary_screen_size() -> tuple[int, int]:
    """Return the primary monitor size in physical pixels."""
    user32 = ctypes.windll.user32
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def _send_relative_move_windows(dx: int, dy: int) -> None:
    """Send a relative mouse move via ``SendInput(MOUSEEVENTF_MOVE)``.

    Uses a private ``WinDLL`` handle so pynput's shared ``SendInput``
    prototype is never mutated (QA-001). Unlike ``pynput``'s ``SetCursorPos``
    move, ``SendInput`` clears Windows' ``SPI_GETMOUSEVANISH`` hidden-cursor
    state after typing (including unlocking from the password screen).
    """
    from ctypes import wintypes

    class _MouseInput(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _InputUnion(ctypes.Union):
        _fields_ = [("mi", _MouseInput)]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    event = _Input()
    event.type = 0  # INPUT_MOUSE
    event.u.mi = _MouseInput(int(dx), int(dy), 0, 0x0001, 0, 0)  # MOUSEEVENTF_MOVE
    user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_Input))


def restore_hidden_cursor_windows() -> bool:
    """If Windows hid the cursor (``mouse_vanish``), nudge via ``SendInput``."""
    import sys

    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    class _Point(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class _CursorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("hCursor", wintypes.HANDLE),
            ("ptScreenPos", _Point),
        ]

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CursorInfo)]
        user32.GetCursorInfo.restype = wintypes.BOOL
        info = _CursorInfo()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetCursorInfo(ctypes.byref(info)):
            return False
        if (info.flags & 0x0001) and info.hCursor:
            return False
        _send_relative_move_windows(1, 0)
        _send_relative_move_windows(-1, 0)
        return True
    except OSError:
        return False


class PynputMouse:
    """Real mouse injector. All OS calls go through pynput."""

    def __init__(
        self,
        controller: _MouseController | None = None,
        keyboard: _KeyboardController | None = None,
        buttons: dict[str, Any] | None = None,
        ctrl_key: Any | None = None,
        screen_size: Callable[[], tuple[int, int]] | None = None,
        relative_move: Callable[[int, int], None] | None = None,
    ) -> None:
        is_real = controller is None
        if controller is None:
            from pynput.mouse import Button, Controller

            controller = Controller()
            buttons = {
                "left": Button.left,
                "right": Button.right,
                "middle": Button.middle,
            }
            if keyboard is None:
                from pynput.keyboard import Controller as KeyboardController
                from pynput.keyboard import Key

                keyboard = KeyboardController()
                ctrl_key = Key.ctrl
        self._controller = controller
        self._keyboard = keyboard
        self._buttons = buttons or {
            "left": "left",
            "right": "right",
            "middle": "middle",
        }
        self._ctrl_key = ctrl_key if ctrl_key is not None else "ctrl"
        self._screen_size = screen_size or _primary_screen_size
        self._relative_move = (
            relative_move
            if relative_move is not None
            else (_send_relative_move_windows if is_real else None)
        )

    def _button(self, name: str) -> Any:
        return self._buttons[name]

    def _to_pixels(self, x: float, y: float, rect: Rect | None) -> tuple[int, int]:
        if rect is not None:
            left, top, width, height = rect
        else:
            width, height = self._screen_size()
            left, top = 0, 0
        return (
            left + round(x * max(0, width - 1)),
            top + round(y * max(0, height - 1)),
        )

    def move(self, dx: int, dy: int) -> None:
        ix, iy = int(dx), int(dy)
        if self._relative_move is not None:
            try:
                self._relative_move(ix, iy)
                return
            except OSError:
                pass
        try:
            self._controller.move(ix, iy)
        except TypeError:
            # pynput raises TypeError('NoneType' object is not iterable) when
            # GetCursorPos returns None on a locked/secure desktop without the
            # optional helper service.
            return

    def click(self, button: str, count: int) -> None:
        self._controller.click(self._button(button), count)

    def down(self, button: str) -> None:
        self._controller.press(self._button(button))

    def up(self, button: str) -> None:
        self._controller.release(self._button(button))

    def scroll(self, dx: int, dy: int) -> None:
        self._controller.scroll(int(dx), int(dy))

    def zoom(self, steps: int) -> None:
        if steps == 0 or self._keyboard is None:
            return
        direction = 1 if steps > 0 else -1
        self._keyboard.press(self._ctrl_key)
        try:
            for _ in range(abs(int(steps))):
                self._controller.scroll(0, direction)
        finally:
            self._keyboard.release(self._ctrl_key)

    def tap_abs(
        self, x: float, y: float, button: str, rect: Rect | None = None
    ) -> None:
        self._controller.position = self._to_pixels(x, y, rect)
        self._controller.click(self._button(button))

    def pointer_abs(
        self, action: str, x: float, y: float, button: str, rect: Rect
    ) -> None:
        """Move to the normalized point on ``rect`` and press/release/move."""
        self._controller.position = self._to_pixels(x, y, rect)
        if action == "down":
            self._controller.press(self._button(button))
        elif action == "up":
            self._controller.release(self._button(button))
