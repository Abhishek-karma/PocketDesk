"""Injector interfaces and in-memory fakes used by tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

Rect = tuple[int, int, int, int]


class MouseInjector(Protocol):
    def move(self, dx: int, dy: int) -> None: ...

    def click(self, button: str, count: int) -> None: ...

    def down(self, button: str) -> None: ...

    def up(self, button: str) -> None: ...

    def scroll(self, dx: int, dy: int) -> None: ...

    def zoom(self, steps: int) -> None: ...

    def tap_abs(
        self, x: float, y: float, button: str, rect: Rect | None = None
    ) -> None: ...

    def pointer_abs(
        self, action: str, x: float, y: float, button: str, rect: Rect
    ) -> None: ...


class KeyboardInjector(Protocol):
    def type_text(self, text: str) -> None: ...

    def key(self, name: str, action: str) -> None: ...

    def hotkey(self, keys: list[str]) -> None: ...


class MediaInjector(Protocol):
    def media(self, action: str) -> None: ...

    def present(self, action: str) -> None: ...

    def system(self, action: str) -> None: ...


class ClipboardBackend(Protocol):
    def get_text(self) -> str: ...

    def set_text(self, text: str) -> None: ...


@dataclass
class FakeMouseInjector:
    calls: list[tuple[object, ...]] = field(default_factory=list)

    def move(self, dx: int, dy: int) -> None:
        self.calls.append(("move", dx, dy))

    def click(self, button: str, count: int) -> None:
        self.calls.append(("click", button, count))

    def down(self, button: str) -> None:
        self.calls.append(("down", button))

    def up(self, button: str) -> None:
        self.calls.append(("up", button))

    def scroll(self, dx: int, dy: int) -> None:
        self.calls.append(("scroll", dx, dy))

    def zoom(self, steps: int) -> None:
        self.calls.append(("zoom", steps))

    def tap_abs(
        self, x: float, y: float, button: str, rect: Rect | None = None
    ) -> None:
        self.calls.append(("tap_abs", x, y, button, rect))

    def pointer_abs(
        self, action: str, x: float, y: float, button: str, rect: Rect
    ) -> None:
        self.calls.append(("pointer_abs", action, x, y, button, rect))


@dataclass
class FakeKeyboardInjector:
    calls: list[tuple[object, ...]] = field(default_factory=list)

    def type_text(self, text: str) -> None:
        self.calls.append(("text", text))

    def key(self, name: str, action: str) -> None:
        self.calls.append(("key", name, action))

    def hotkey(self, keys: list[str]) -> None:
        self.calls.append(("hotkey", tuple(keys)))


@dataclass
class FakeMediaInjector:
    calls: list[tuple[object, ...]] = field(default_factory=list)

    def media(self, action: str) -> None:
        self.calls.append(("media", action))

    def present(self, action: str) -> None:
        self.calls.append(("present", action))

    def system(self, action: str) -> None:
        self.calls.append(("system", action))


@dataclass
class FakeClipboardBackend:
    """In-memory clipboard fake used by tests; never logs contents."""

    text: str = ""
    sequence: int = 0
    sensitive: bool = False
    calls: list[tuple[object, ...]] = field(default_factory=list)

    def get_text(self) -> str:
        self.calls.append(("get", len(self.text)))
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text
        self.sequence += 1
        self.calls.append(("set", len(text)))

    def sequence_number(self) -> int:
        return self.sequence

    def is_sensitive(self) -> bool:
        return self.sensitive


@dataclass
class Injectors:
    mouse: MouseInjector = field(default_factory=FakeMouseInjector)
    keyboard: KeyboardInjector = field(default_factory=FakeKeyboardInjector)
    media: MediaInjector = field(default_factory=FakeMediaInjector)
    clipboard: ClipboardBackend | None = field(default_factory=FakeClipboardBackend)
