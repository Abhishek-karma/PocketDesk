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


class PynputMouse:
    """Real mouse injector. All OS calls go through pynput."""

    def __init__(
        self,
        controller: _MouseController | None = None,
        keyboard: _KeyboardController | None = None,
        buttons: dict[str, Any] | None = None,
        ctrl_key: Any | None = None,
        screen_size: Callable[[], tuple[int, int]] | None = None,
    ) -> None:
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
        try:
            self._controller.move(int(dx), int(dy))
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
