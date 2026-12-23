"""Proxy objects used by the service to delegate desktop work to an agent."""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any

from pocketdesk.input.base import (
    Injectors,
    KeyboardInjector,
    MediaInjector,
    MouseInjector,
    Rect,
)
from pocketdesk.screen.capture import (
    CapturedFrame,
    RawCapture,
    ScreenError,
    ScreenSource,
)

LOGGER = logging.getLogger("pocketdesk.agent_proxy")


def _call(server: Any, method: str, args: dict[str, Any] | None = None) -> Any:
    session = getattr(server, "agent_session", None)
    if session is None:
        return None
    loop = getattr(server, "_loop", None)
    if loop is None:
        return None
    try:
        future = asyncio.run_coroutine_threadsafe(
            session.call(method, args or {}), loop
        )
        return future.result(timeout=10.0)
    except Exception as exc:  # noqa: BLE001
        LOGGER.debug("agent RPC failed for %s: %s", method, exc)
        return None


class RemoteMouse(MouseInjector):
    def __init__(self, server: Any) -> None:
        self.server = server

    def move(self, dx: int, dy: int) -> None:
        _call(self.server, "mouse.move", {"dx": dx, "dy": dy})

    def click(self, button: str, count: int) -> None:
        _call(self.server, "mouse.click", {"button": button, "count": count})

    def down(self, button: str) -> None:
        _call(self.server, "mouse.down", {"button": button})

    def up(self, button: str) -> None:
        _call(self.server, "mouse.up", {"button": button})

    def scroll(self, dx: int, dy: int) -> None:
        _call(self.server, "mouse.scroll", {"dx": dx, "dy": dy})

    def zoom(self, steps: int) -> None:
        _call(self.server, "mouse.zoom", {"steps": steps})

    def tap_abs(
        self, x: float, y: float, button: str, rect: Rect | None = None
    ) -> None:
        _call(
            self.server,
            "mouse.tap_abs",
            {"x": x, "y": y, "button": button, "rect": rect},
        )

    def pointer_abs(
        self, action: str, x: float, y: float, button: str, rect: Rect
    ) -> None:
        _call(
            self.server,
            "mouse.pointer_abs",
            {"action": action, "x": x, "y": y, "button": button, "rect": rect},
        )


class RemoteKeyboard(KeyboardInjector):
    def __init__(self, server: Any) -> None:
        self.server = server

    def type_text(self, text: str) -> None:
        _call(self.server, "keyboard.type_text", {"text": text})

    def key(self, name: str, action: str) -> None:
        _call(self.server, "keyboard.key", {"name": name, "action": action})

    def hotkey(self, keys: list[str]) -> None:
        _call(self.server, "keyboard.hotkey", {"keys": keys})


class RemoteMedia(MediaInjector):
    def __init__(self, server: Any) -> None:
        self.server = server

    def media(self, action: str) -> None:
        _call(self.server, "media.media", {"action": action})

    def present(self, action: str) -> None:
        _call(self.server, "media.present", {"action": action})

    def system(self, action: str) -> None:
        _call(self.server, "media.system", {"action": action})


class RemoteInjectors:
    def __init__(self, server: Any) -> None:
        self.mouse = RemoteMouse(server)
        self.keyboard = RemoteKeyboard(server)
        self.media = RemoteMedia(server)


def make_remote_injectors(server: Any) -> Injectors:
    proxy = RemoteInjectors(server)
    return Injectors(mouse=proxy.mouse, keyboard=proxy.keyboard, media=proxy.media)


class RemoteScreenSource(ScreenSource):
    def __init__(self, server: Any) -> None:
        self.server = server
        self._handles: dict[int, str] = {}

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        result = _call(
            self.server,
            "screen.grab",
            {"monitor": monitor, "with_cursor": with_cursor},
        )
        if not isinstance(result, dict):
            raise ScreenError("screen capture is unavailable")
        raw = RawCapture(
            bgra=b"",
            width=int(result["width"]),
            height=int(result["height"]),
            left=int(result["left"]),
            top=int(result["top"]),
            monitor_width=int(result["monitor_width"]),
            monitor_height=int(result["monitor_height"]),
            desktop_width=int(result["desktop_width"]),
            desktop_height=int(result["desktop_height"]),
            monitors=int(result["monitors"]),
            cursor=tuple(result["cursor"])
            if result.get("cursor") is not None
            else None,
        )
        self._handles[id(raw)] = str(result["handle"])
        return raw

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        handle = self._handles.pop(id(raw), None)
        result = _call(
            self.server,
            "screen.encode",
            {"handle": handle, "scale": scale, "quality": quality},
        )
        if not isinstance(result, dict):
            raise ScreenError("screen encode is unavailable")
        return CapturedFrame(
            jpeg=base64.b64decode(result["jpeg"]),
            width=int(result["width"]),
            height=int(result["height"]),
            left=int(result["left"]),
            top=int(result["top"]),
            monitor_width=int(result["monitor_width"]),
            monitor_height=int(result["monitor_height"]),
            desktop_width=int(result["desktop_width"]),
            desktop_height=int(result["desktop_height"]),
            monitors=int(result["monitors"]),
        )

    def close(self) -> None:
        return None
