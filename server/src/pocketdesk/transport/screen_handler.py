"""Screen stream lifecycle and pointer-mapping handler for one session."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from aiohttp import web

from pocketdesk.protocol.messages import (
    ScreenInfo,
    ScreenStart,
    ScreenUpdate,
    encode_message,
    error,
)
from pocketdesk.screen.capture import ScreenError, ScreenSource
from pocketdesk.screen.streamer import ScreenSettings, ScreenStreamer

if TYPE_CHECKING:
    from collections.abc import Callable

    from pocketdesk.config import Settings
    from pocketdesk.input.base import MouseInjector
    from pocketdesk.transport.session import Session

LOGGER = logging.getLogger("pocketdesk.transport.ws")
# Skip a screen frame when the TLS socket already has this much unsent data
# waiting (PROTOCOL.md §4.4: skip, never queue).
SCREEN_SEND_BUFFER_LIMIT = 256 * 1024


def screen_send_buffer_size(ws: web.WebSocketResponse) -> int:
    """Return the socket's queued outbound bytes, or 0 when unavailable."""
    writer = getattr(ws, "_writer", None)
    transport = getattr(writer, "transport", None)
    if transport is None:
        return 0
    try:
        return int(transport.get_write_buffer_size())
    except (AttributeError, NotImplementedError, OSError):
        return 0


class ScreenHandler:
    """Starts, updates and stops screen streams for a session."""

    def __init__(
        self,
        settings: Settings,
        screen_source: ScreenSource | None,
        mouse: MouseInjector,
        set_streaming: Callable[[Session, bool], None],
    ) -> None:
        self.settings = settings
        self.screen_source = screen_source
        self._mouse = mouse
        self._set_streaming_callback = set_streaming

    async def start(self, session: Session, message: ScreenStart) -> None:
        ws = session.ws
        state = session.screen
        if self.screen_source is None:
            await ws.send_str(
                encode_message(error("not_available", "screen capture is unavailable"))
            )
            return
        await self.release_pointer(session)
        state.screen_rect = None
        if state.streamer is not None:
            await state.streamer.stop()
            state.streamer = None

        async def send_info(info: ScreenInfo) -> None:
            await ws.send_str(encode_message(info))

        async def send_frame(data: bytes) -> None:
            if screen_send_buffer_size(ws) > SCREEN_SEND_BUFFER_LIMIT:
                # Skip rather than queue behind a slow phone (PROTOCOL.md §4.4).
                return
            await ws.send_bytes(data)

        async def send_error(code: str, text: str) -> None:
            await ws.send_str(encode_message(error(code, text)))

        holder: list[ScreenStreamer | None] = [None]

        def on_stopped() -> None:
            self._set_streaming(session, False)
            if state.streamer is holder[0]:
                state.streamer = None
                state.screen_rect = None
                try:
                    asyncio.get_running_loop().create_task(
                        self.release_pointer(session)
                    )
                except RuntimeError:
                    LOGGER.debug("no loop to release pointer_abs")

        def on_geometry(rect: tuple[int, int, int, int]) -> None:
            # Geometry is per connection and per streamer; ignore a stale
            # streamer's late callback.
            if state.streamer is None or state.streamer is holder[0]:
                state.screen_rect = rect

        streamer = ScreenStreamer(
            self.screen_source,
            ScreenSettings(
                fps=message.fps,
                quality=message.quality,
                scale=message.scale,
                monitor=message.monitor,
            ),
            send_info,
            send_frame,
            send_error,
            on_geometry,
            on_stopped=on_stopped,
            capture_cursor=self.settings.screen_capture_cursor,
        )
        holder[0] = streamer
        try:
            await streamer.start()
        except ScreenError as exc:
            state.screen_rect = None
            await streamer.stop()
            await ws.send_str(encode_message(error(exc.code, str(exc))))
            return
        except Exception:
            LOGGER.exception("screen start failed")
            state.screen_rect = None
            await streamer.stop()
            if not ws.closed:
                await ws.send_str(
                    encode_message(error("internal", "screen start failed"))
                )
            return
        state.streamer = streamer
        state.screen_rect = streamer.rect
        self._set_streaming(session, True)

    def _set_streaming(self, session: Session, value: bool) -> None:
        self._set_streaming_callback(session, value)

    async def update(self, session: Session, message: ScreenUpdate) -> None:
        ws = session.ws
        state = session.screen
        streamer = state.streamer
        if streamer is None or not streamer.active:
            await ws.send_str(
                encode_message(error("not_available", "screen view is not active"))
            )
            return
        monitor_changed = (
            message.monitor is not None and message.monitor != streamer.settings_monitor
        )
        applied = await streamer.update(
            fps=message.fps,
            quality=message.quality,
            scale=message.scale,
            monitor=message.monitor,
        )
        if not applied:
            return
        if monitor_changed:
            await self.release_pointer(session)
            # Reject taps until the streamer emits the new monitor geometry.
            state.screen_rect = None

    async def stop(self, session: Session) -> None:
        await self.release_pointer(session)
        state = session.screen
        if state.streamer is not None:
            await state.streamer.stop()
            state.streamer = None
        state.screen_rect = None
        self._set_streaming(session, False)

    async def cleanup(self, session: Session) -> None:
        state = session.screen
        await self.release_pointer(session)
        if state.streamer is not None:
            try:
                await state.streamer.stop()
            except Exception:
                LOGGER.exception("screen streamer stop failed")
            state.streamer = None

    def ack(self, session: Session, seq: int) -> None:
        streamer = session.screen.streamer
        if streamer is not None:
            streamer.ack(seq)

    async def release_pointer(self, session: Session) -> None:
        state = session.screen
        button = state.held_pointer
        if button is None:
            return
        state.held_pointer = None
        try:
            self._mouse.up(button)
        except Exception:
            LOGGER.exception("pointer_abs release failed")

    def active_rect(self, session: Session) -> tuple[int, int, int, int] | None:
        """Return this connection's monitor rect only while its stream is live."""
        state = session.screen
        streamer = state.streamer
        if streamer is None or not streamer.active:
            return None
        return state.screen_rect
