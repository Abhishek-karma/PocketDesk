"""Input, media and system message handlers for one session."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from pydantic import BaseModel

from pocketdesk.protocol.messages import (
    Click,
    ClipboardData,
    ClipboardGet,
    ClipboardOk,
    ClipboardSet,
    ClipboardWatch,
    Down,
    Hotkey,
    Key,
    KeyBatch,
    Media,
    Move,
    Ping,
    PointerAbs,
    Pong,
    Present,
    Scroll,
    System,
    TapAbs,
    Text,
    Up,
    Zoom,
    encode_message,
    error,
    sanitize_clipboard_output,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from pocketdesk.input.base import Injectors
    from pocketdesk.transport.screen_handler import ScreenHandler
    from pocketdesk.transport.session import Session

LOGGER = logging.getLogger("pocketdesk.transport.ws")


class InputHandler:
    """Dispatches pointer, keyboard, media and system messages."""

    def __init__(
        self,
        injectors: Injectors,
        capabilities: Callable[[], tuple[str, ...]],
        screen: ScreenHandler,
        set_presenting: Callable[[Session, bool], None],
        on_clipboard_written: Callable[[str], None] | None = None,
    ) -> None:
        self._injectors = injectors
        self._capabilities = capabilities
        self._screen = screen
        self._set_presenting_callback = set_presenting
        self._on_clipboard_written = on_clipboard_written

    async def dispatch(self, session: Session, message: BaseModel) -> None:
        ws = session.ws
        mouse = self._injectors.mouse
        keyboard = self._injectors.keyboard
        media = self._injectors.media

        if isinstance(message, Ping):
            await ws.send_str(encode_message(Pong(n=message.n)))
        elif isinstance(message, Move):
            session.moves.add(message.dx, message.dy)
        elif isinstance(message, Click):
            mouse.click(message.b, message.n)
        elif isinstance(message, Down):
            mouse.down(message.b)
            session.held_buttons.add(message.b)
        elif isinstance(message, Up):
            mouse.up(message.b)
            session.held_buttons.discard(message.b)
        elif isinstance(message, Scroll):
            mouse.scroll(message.dx, message.dy)
        elif isinstance(message, Zoom):
            mouse.zoom(message.d)
        elif isinstance(message, TapAbs):
            rect = self._screen.active_rect(session)
            if rect is not None:
                mouse.tap_abs(message.x, message.y, message.b, rect)
            else:
                await ws.send_str(
                    encode_message(error("forbidden", "screen view is not active"))
                )
        elif isinstance(message, PointerAbs):
            await self._pointer_abs(session, message)
        elif isinstance(message, Text):
            keyboard.type_text(message.s)
        elif isinstance(message, Key):
            keyboard.key(message.k, message.a)
            if message.a == "down":
                session.held_keys.add(message.k)
            elif message.a == "up":
                session.held_keys.discard(message.k)
        elif isinstance(message, KeyBatch):
            for key in message.keys:
                keyboard.key(key, "press")
        elif isinstance(message, Hotkey):
            keyboard.hotkey(message.keys)
        elif isinstance(message, Media):
            if "media" not in self._capabilities():
                await ws.send_str(
                    encode_message(error("forbidden", "media controls are disabled"))
                )
            else:
                media.media(message.a)
        elif isinstance(message, Present):
            if "media" not in self._capabilities():
                await ws.send_str(
                    encode_message(error("forbidden", "media controls are disabled"))
                )
            else:
                media.present(message.a)
                if message.a == "start":
                    self._set_presenting(session, True)
                elif message.a == "end":
                    self._set_presenting(session, False)
        elif isinstance(message, System):
            if "system" not in self._capabilities():
                await ws.send_str(
                    encode_message(error("forbidden", "system actions are disabled"))
                )
            else:
                media.system(message.a)
        elif isinstance(message, ClipboardSet):
            await self._clipboard_set(session, message)
        elif isinstance(message, ClipboardGet):
            await self._clipboard_get(session)
        elif isinstance(message, ClipboardWatch):
            await self._clipboard_watch(session, message)
        else:
            await ws.send_str(
                encode_message(error("not_available", "feature not ready"))
            )

    async def _clipboard_watch(self, session: Session, message: ClipboardWatch) -> None:
        if not message.enabled:
            session.clipboard_watch = False
            return
        if self._injectors.clipboard is None or "clipboard" not in self._capabilities():
            session.clipboard_watch = False
            await session.ws.send_str(
                encode_message(error("not_available", "clipboard is unavailable"))
            )
            return
        session.clipboard_watch = True

    async def _clipboard_set(self, session: Session, message: ClipboardSet) -> None:
        ws = session.ws
        backend = self._injectors.clipboard
        if backend is None or "clipboard" not in self._capabilities():
            await ws.send_str(
                encode_message(error("not_available", "clipboard is unavailable"))
            )
            return
        # Record hash before writing so the watcher never echoes it back.
        if self._on_clipboard_written is not None:
            self._on_clipboard_written(message.s)
        try:
            await asyncio.to_thread(backend.set_text, message.s)
        except (OSError, RuntimeError):
            LOGGER.warning("clipboard write failed")
            await ws.send_str(
                encode_message(error("not_available", "clipboard write failed"))
            )
            return
        await ws.send_str(encode_message(ClipboardOk()))

    async def _clipboard_get(self, session: Session) -> None:
        ws = session.ws
        backend = self._injectors.clipboard
        if backend is None or "clipboard" not in self._capabilities():
            await ws.send_str(
                encode_message(error("not_available", "clipboard is unavailable"))
            )
            return
        try:
            atomic_fn = getattr(backend, "get_text_if_allowed", None)
            if callable(atomic_fn):
                raw, skipped = await asyncio.to_thread(atomic_fn)
                if skipped:
                    await ws.send_str(
                        encode_message(error("forbidden", "clipboard item is private"))
                    )
                    return
            else:
                sensitive_fn = getattr(backend, "is_sensitive", None)
                if callable(sensitive_fn) and bool(
                    await asyncio.to_thread(sensitive_fn)
                ):
                    await ws.send_str(
                        encode_message(error("forbidden", "clipboard item is private"))
                    )
                    return
                raw = await asyncio.to_thread(backend.get_text)
        except (OSError, RuntimeError):
            LOGGER.warning("clipboard read failed")
            await ws.send_str(
                encode_message(error("not_available", "clipboard read failed"))
            )
            return
        sanitized, truncated = sanitize_clipboard_output(raw)
        await ws.send_str(
            encode_message(ClipboardData(s=sanitized, truncated=truncated))
        )

    def _set_presenting(self, session: Session, value: bool) -> None:
        self._set_presenting_callback(session, value)

    async def _pointer_abs(self, session: Session, message: PointerAbs) -> None:
        ws = session.ws
        state = session.screen
        rect = self._screen.active_rect(session)
        if rect is None:
            await ws.send_str(
                encode_message(error("forbidden", "screen view is not active"))
            )
            return
        mouse = self._injectors.mouse
        if message.a == "down":
            if message.b is None:
                await ws.send_str(
                    encode_message(error("bad_message", "down requires a button"))
                )
                return
            if state.held_pointer is not None:
                await ws.send_str(
                    encode_message(error("bad_message", "a button is already held"))
                )
                return
            mouse.pointer_abs("down", message.x, message.y, message.b, rect)
            state.held_pointer = message.b
        elif message.a == "move":
            if state.held_pointer is None:
                await ws.send_str(
                    encode_message(error("bad_message", "move without a held button"))
                )
                return
            mouse.pointer_abs("move", message.x, message.y, state.held_pointer, rect)
        else:
            if state.held_pointer is None:
                await ws.send_str(
                    encode_message(error("bad_message", "up without a held button"))
                )
                return
            button = state.held_pointer
            mouse.pointer_abs("up", message.x, message.y, button, rect)
            state.held_pointer = None

    async def cleanup(self, session: Session) -> None:
        """Flush moves and release every held button and key."""
        try:
            session.moves.flush()
        except Exception:
            LOGGER.exception("mouse move injection failed")
        for button in list(session.held_buttons):
            try:
                self._injectors.mouse.up(button)
            except Exception:
                LOGGER.exception("mouse release failed")
        session.held_buttons.clear()
        for key in list(session.held_keys):
            try:
                self._injectors.keyboard.key(key, "up")
            except Exception:
                LOGGER.exception("key release failed")
        session.held_keys.clear()
