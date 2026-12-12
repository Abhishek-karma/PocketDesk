"""Single-port WSS handler: auth gate, keepalive, frame limits and routing."""

from __future__ import annotations

import asyncio
import logging
import platform
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from aiohttp import WSMsgType, web
from pydantic import BaseModel

from pocketdesk.auth.tokens import TokenStore
from pocketdesk.clock import Clock
from pocketdesk.input.coalesce import MoveAccumulator
from pocketdesk.network import is_lan_address
from pocketdesk.protocol.codec import (
    FILE_CHUNK,
    MAX_BINARY_FRAME,
    SCREEN_FRAME,
    binary_type,
)
from pocketdesk.protocol.messages import (
    PROTOCOL_VERSION,
    Click,
    Down,
    Hello,
    HelloOk,
    Hotkey,
    Key,
    Media,
    Move,
    Ping,
    Pong,
    Present,
    ProtocolError,
    ScreenAck,
    ScreenInfo,
    ScreenStart,
    ScreenStop,
    ScreenUpdate,
    Scroll,
    System,
    TapAbs,
    Text,
    Up,
    Zoom,
    encode_message,
    error,
    parse_client_message,
)
from pocketdesk.screen.capture import ScreenError, ScreenSource
from pocketdesk.screen.streamer import ScreenSettings, ScreenStreamer
from pocketdesk.transport.rate_limit import RateLimiter

if TYPE_CHECKING:
    from pocketdesk.config import Settings
    from pocketdesk.input.base import Injectors

LOGGER = logging.getLogger("pocketdesk.transport.ws")

# Transport guard: bounded memory per frame. The protocol limits (64 KiB text,
# header + 65,536 B binary) are enforced below and close with 4409. Frames above
# this guard are rejected by aiohttp with 1009 rather than buffered forever.
WS_MAX_MESSAGE_BYTES = 1 << 20


def is_private_ip(value: str | None) -> bool:
    """Allow only LAN/loopback source addresses (SECURITY.md §6)."""
    return is_lan_address(value)


def current_os() -> Literal["windows", "macos", "linux"]:
    name = platform.system()
    if name == "Windows":
        return "windows"
    if name == "Darwin":
        return "macos"
    return "linux"


@dataclass
class _ScreenState:
    streamer: ScreenStreamer | None = None


class WebSocketServer:
    """Handles one WSS connection at a time through :meth:`handle`."""

    def __init__(
        self,
        settings: Settings,
        tokens: TokenStore,
        clock: Clock,
        injectors: Injectors,
        capabilities: tuple[str, ...],
        screen_source: ScreenSource | None = None,
        hello_timeout: float = 5.0,
        idle_timeout: float = 15.0,
    ) -> None:
        self.settings = settings
        self.tokens = tokens
        self.clock = clock
        self.injectors = injectors
        self.capabilities = capabilities
        self.screen_source = screen_source
        self.hello_timeout = hello_timeout
        self.idle_timeout = idle_timeout
        self._connections: dict[str, set[web.WebSocketResponse]] = {}
        tokens.revoke_hook = self._on_revoke

    async def _close(self, ws: web.WebSocketResponse, code: int) -> None:
        if not ws.closed:
            await ws.close(code=code)

    def _on_revoke(self, digest: str) -> None:
        """Close live sockets whose token was revoked (SECURITY.md §5)."""
        for ws in tuple(self._connections.get(digest, ())):
            asyncio.create_task(self._close(ws, 4401))

    async def handle(self, request: web.Request) -> web.StreamResponse:
        peer = request.remote or ""
        if not is_private_ip(peer):
            LOGGER.warning("refused_foreign_ip ip=%s", peer)
            return web.json_response(
                encode_message(error("forbidden", "connection refused")), status=403
            )

        ws = web.WebSocketResponse(max_msg_size=WS_MAX_MESSAGE_BYTES, compress=False)
        await ws.prepare(request)
        loop = asyncio.get_running_loop()
        authenticated = False
        digest: str | None = None
        held_buttons: set[str] = set()
        held_keys: set[str] = set()
        moves = MoveAccumulator(self.injectors.mouse.move)
        limiter = RateLimiter(self.clock)
        screen_state = _ScreenState()

        hello_handle = loop.call_later(
            self.hello_timeout,
            lambda: asyncio.create_task(self._close(ws, 4401)),
        )
        idle_handle = loop.call_later(
            self.idle_timeout,
            lambda: asyncio.create_task(self._close(ws, 4000)),
        )

        try:
            async for msg in ws:
                idle_handle.cancel()
                idle_handle = loop.call_later(
                    self.idle_timeout,
                    lambda: asyncio.create_task(self._close(ws, 4000)),
                )

                if msg.type is WSMsgType.TEXT:
                    try:
                        text_bytes = len(msg.data.encode("utf-8"))
                    except UnicodeEncodeError:
                        await ws.send_str(
                            encode_message(error("bad_message", "invalid UTF-8"))
                        )
                        continue
                    if text_bytes > 65_536:
                        await self._close(ws, 4409)
                        break
                    try:
                        parsed = parse_client_message(msg.data)
                    except ProtocolError as exc:
                        if authenticated:
                            await ws.send_str(encode_message(error(exc.code, exc.msg)))
                        continue

                    if not authenticated:
                        if isinstance(parsed, Hello):
                            digest = await self._hello(ws, parsed, peer)
                            if digest is not None:
                                authenticated = True
                                hello_handle.cancel()
                                self._connections.setdefault(digest, set()).add(ws)
                        continue

                    message_type = str(getattr(parsed, "t", ""))
                    decision = limiter.check(message_type)
                    if decision.close:
                        if decision.emit_error:
                            await ws.send_str(
                                encode_message(
                                    error("rate_limited", "too many messages")
                                )
                            )
                        await self._close(ws, 4413)
                        break
                    if not decision.allowed:
                        if decision.emit_error:
                            await ws.send_str(
                                encode_message(
                                    error("rate_limited", "too many messages")
                                )
                            )
                        continue
                    try:
                        await self._dispatch(
                            ws,
                            parsed,
                            held_buttons,
                            held_keys,
                            moves,
                            screen_state,
                        )
                    except Exception:
                        LOGGER.exception("input injection failed")
                        if not ws.closed:
                            await ws.send_str(
                                encode_message(
                                    error("internal", "input injection failed")
                                )
                            )

                elif msg.type is WSMsgType.BINARY:
                    if not authenticated:
                        continue
                    if len(msg.data) > MAX_BINARY_FRAME:
                        await self._close(ws, 4409)
                        break
                    frame_type = binary_type(msg.data)
                    if frame_type == SCREEN_FRAME:
                        await ws.send_str(
                            encode_message(
                                error(
                                    "bad_message",
                                    "screen frames are server-to-client",
                                )
                            )
                        )
                    elif frame_type != FILE_CHUNK:
                        await ws.send_str(
                            encode_message(error("bad_message", "unknown binary type"))
                        )
                    # File chunks are routed in M5; screen frames are sent in M3.

                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE, WSMsgType.CLOSED):
                    break
        finally:
            hello_handle.cancel()
            idle_handle.cancel()
            if digest is not None:
                self._connections.get(digest, set()).discard(ws)
            if screen_state.streamer is not None:
                try:
                    await screen_state.streamer.stop()
                except Exception:
                    LOGGER.exception("screen streamer stop failed")
                screen_state.streamer = None
            try:
                moves.flush()
            except Exception:
                LOGGER.exception("mouse move injection failed")
            for button in held_buttons:
                try:
                    self.injectors.mouse.up(button)
                except Exception:
                    LOGGER.exception("mouse release failed")
            for key in held_keys:
                try:
                    self.injectors.keyboard.key(key, "up")
                except Exception:
                    LOGGER.exception("key release failed")

        return ws

    async def _hello(
        self, ws: web.WebSocketResponse, hello: Hello, peer: str
    ) -> str | None:
        if hello.v != PROTOCOL_VERSION:
            await ws.send_str(
                encode_message(error("unsupported", "unsupported version"))
            )
            await self._close(ws, 4402)
            return None
        record = self.tokens.verify(hello.token)
        if record is None:
            await ws.send_str(encode_message(error("auth_failed", "invalid token")))
            await self._close(ws, 4401)
            return None
        await ws.send_str(
            encode_message(
                HelloOk(
                    v=PROTOCOL_VERSION,
                    server=self.settings.server_name,
                    os=current_os(),
                    caps=list(self.capabilities),
                )
            )
        )
        LOGGER.info("client connected device=%s ip=%s", record.device, peer)
        return record.hash

    async def _start_screen(
        self,
        ws: web.WebSocketResponse,
        message: ScreenStart,
        state: _ScreenState,
    ) -> None:
        if self.screen_source is None:
            await ws.send_str(
                encode_message(error("not_available", "screen capture is unavailable"))
            )
            return
        if state.streamer is not None:
            await state.streamer.stop()
            state.streamer = None

        async def send_info(info: ScreenInfo) -> None:
            await ws.send_str(encode_message(info))

        async def send_frame(data: bytes) -> None:
            await ws.send_bytes(data)

        async def send_error(code: str, text: str) -> None:
            await ws.send_str(encode_message(error(code, text)))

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
            lambda rect: self.injectors.mouse.set_screen_rect(*rect),
        )
        try:
            await streamer.start()
        except ScreenError as exc:
            await streamer.stop()
            await ws.send_str(encode_message(error("not_available", str(exc))))
            return
        except Exception:
            LOGGER.exception("screen start failed")
            await streamer.stop()
            if not ws.closed:
                await ws.send_str(
                    encode_message(error("internal", "screen start failed"))
                )
            return
        state.streamer = streamer

    async def _update_screen(
        self,
        ws: web.WebSocketResponse,
        message: ScreenUpdate,
        state: _ScreenState,
    ) -> None:
        if state.streamer is None:
            await ws.send_str(
                encode_message(error("not_available", "screen view is not active"))
            )
            return
        await state.streamer.update(
            fps=message.fps,
            quality=message.quality,
            scale=message.scale,
            monitor=message.monitor,
        )

    async def _stop_screen(self, state: _ScreenState) -> None:
        if state.streamer is not None:
            await state.streamer.stop()
            state.streamer = None

    async def _dispatch(
        self,
        ws: web.WebSocketResponse,
        message: BaseModel,
        held_buttons: set[str],
        held_keys: set[str],
        moves: MoveAccumulator,
        screen_state: _ScreenState,
    ) -> None:
        mouse = self.injectors.mouse
        keyboard = self.injectors.keyboard
        media = self.injectors.media

        if not isinstance(message, Move):
            moves.flush()

        if isinstance(message, Ping):
            await ws.send_str(encode_message(Pong(n=message.n)))
        elif isinstance(message, Move):
            moves.add(message.dx, message.dy)
        elif isinstance(message, Click):
            mouse.click(message.b, message.n)
        elif isinstance(message, Down):
            mouse.down(message.b)
            held_buttons.add(message.b)
        elif isinstance(message, Up):
            mouse.up(message.b)
            held_buttons.discard(message.b)
        elif isinstance(message, Scroll):
            mouse.scroll(message.dx, message.dy)
        elif isinstance(message, Zoom):
            mouse.zoom(message.d)
        elif isinstance(message, TapAbs):
            streamer = screen_state.streamer
            if streamer is not None and streamer.active and streamer.rect is not None:
                mouse.tap_abs(message.x, message.y, message.b)
            else:
                await ws.send_str(
                    encode_message(error("forbidden", "screen view is not active"))
                )
        elif isinstance(message, ScreenStart):
            await self._start_screen(ws, message, screen_state)
        elif isinstance(message, ScreenUpdate):
            await self._update_screen(ws, message, screen_state)
        elif isinstance(message, ScreenStop):
            await self._stop_screen(screen_state)
        elif isinstance(message, ScreenAck):
            if screen_state.streamer is not None:
                screen_state.streamer.ack(message.seq)
        elif isinstance(message, Text):
            keyboard.type_text(message.s)
        elif isinstance(message, Key):
            keyboard.key(message.k, message.a)
            if message.a == "down":
                held_keys.add(message.k)
            elif message.a == "up":
                held_keys.discard(message.k)
        elif isinstance(message, Hotkey):
            keyboard.hotkey(message.keys)
        elif isinstance(message, Media):
            if "media" not in self.capabilities:
                await ws.send_str(
                    encode_message(error("forbidden", "media controls are disabled"))
                )
            else:
                media.media(message.a)
        elif isinstance(message, Present):
            if "media" not in self.capabilities:
                await ws.send_str(
                    encode_message(error("forbidden", "media controls are disabled"))
                )
            else:
                media.present(message.a)
        elif isinstance(message, System):
            if "system" not in self.capabilities:
                await ws.send_str(
                    encode_message(error("forbidden", "system actions are disabled"))
                )
            else:
                media.system(message.a)
        else:
            await ws.send_str(
                encode_message(error("not_available", "feature not ready"))
            )
