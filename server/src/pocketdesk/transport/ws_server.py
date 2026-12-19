"""Single-port WSS handler: auth gate, keepalive, frame limits and routing."""

from __future__ import annotations

import asyncio
import logging
import platform
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from aiohttp import WSMsgType, web
from pydantic import BaseModel

from pocketdesk.auth.tokens import TokenStore
from pocketdesk.clock import Clock
from pocketdesk.files.transfer import FileTransferService, TransferError
from pocketdesk.input.coalesce import MoveAccumulator
from pocketdesk.network import is_lan_address
from pocketdesk.protocol.codec import (
    FILE_CHUNK,
    MAX_BINARY_FRAME,
    SCREEN_FRAME,
    CodecError,
    binary_type,
    decode_file_chunk,
)
from pocketdesk.protocol.messages import (
    PROTOCOL_VERSION,
    Caps,
    Click,
    Down,
    FileBegin,
    FileCancel,
    FileEnd,
    FileOk,
    FileProgress,
    Hello,
    HelloOk,
    Hotkey,
    Key,
    Media,
    Move,
    Ping,
    PointerAbs,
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
    from pathlib import Path

    from pocketdesk.config import Settings
    from pocketdesk.input.base import Injectors

LOGGER = logging.getLogger("pocketdesk.transport.ws")

# Transport guard: bounded memory per frame. The protocol limits (64 KiB text,
# header + 65,536 B file chunk, 512 KiB screen JPEG) are enforced by the
# application and close with 4409. Frames above this guard are rejected by
# aiohttp with 1009 rather than buffered forever.
WS_MAX_MESSAGE_BYTES = 1 << 20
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
    held_pointer: str | None = None
    # Per-connection screen rect for tap_abs/pointer_abs mapping
    # This is set when screen streaming starts and cleared on stop
    screen_rect: tuple[int, int, int, int] | None = None


@dataclass(frozen=True)
class ClientInfo:
    device: str
    digest: str
    streaming: bool
    last_activity: float
    presenting: bool = False


@dataclass
class _FileState:
    service: FileTransferService
    last_progress: dict[str, float] = field(default_factory=dict)


@dataclass
class _Client:
    device: str
    digest: str
    streaming: bool = False
    last_activity: float = 0.0
    presenting: bool = False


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
        received_dir: Path | None = None,
        hello_timeout: float = 5.0,
        idle_timeout: float = 15.0,
    ) -> None:
        self.settings = settings
        self.tokens = tokens
        self.clock = clock
        self.injectors = injectors
        self._capabilities = list(capabilities)
        self.screen_source = screen_source
        self.received_dir = received_dir
        self.on_file_received: Callable[[str, int], None] | None = None
        self.hello_timeout = hello_timeout
        self.idle_timeout = idle_timeout
        self.paused = False
        self.on_first_connection: Callable[[str], None] | None = None
        self._connections: dict[str, set[web.WebSocketResponse]] = {}
        self._clients: dict[web.WebSocketResponse, _Client] = {}
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        tokens.revoke_hook = self._on_revoke

    @property
    def capabilities(self) -> tuple[str, ...]:
        return tuple(self._capabilities)

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def set_capability(self, name: str, enabled: bool) -> None:
        """Add/remove a capability and push the new set to connected clients."""
        changed = False
        if enabled and name not in self._capabilities:
            self._capabilities.append(name)
            changed = True
        elif not enabled and name in self._capabilities:
            self._capabilities.remove(name)
            changed = True
        if changed:
            await self.broadcast_caps()

    async def broadcast_caps(self) -> None:
        payload = encode_message(Caps(caps=list(self._capabilities)))
        with self._lock:
            clients = tuple(self._clients)
        for ws in clients:
            if ws.closed:
                continue
            try:
                await ws.send_str(payload)
            except Exception:
                LOGGER.debug("caps broadcast failed", exc_info=True)

    async def disconnect_all(self, code: int = 1001) -> None:
        with self._lock:
            clients = tuple(self._clients)
        for ws in clients:
            await self._close(ws, code)

    async def disconnect_digest(self, digest: str, code: int = 1001) -> None:
        with self._lock:
            sockets = tuple(self._connections.get(digest, ()))
        for ws in sockets:
            await self._close(ws, code)

    def client_snapshot(self) -> tuple[ClientInfo, ...]:
        with self._lock:
            clients = tuple(self._clients.values())
        return tuple(
            sorted(
                (
                    ClientInfo(
                        device=client.device,
                        digest=client.digest,
                        streaming=client.streaming,
                        last_activity=client.last_activity,
                        presenting=client.presenting,
                    )
                    for client in clients
                ),
                key=lambda info: info.last_activity,
                reverse=True,
            )
        )

    async def _close(self, ws: web.WebSocketResponse, code: int) -> None:
        if not ws.closed:
            await ws.close(code=code)

    def _on_revoke(self, digest: str) -> None:
        """Close live sockets whose token was revoked (SECURITY.md §5)."""
        loop = self._loop
        if loop is None:
            return

        def close() -> None:
            with self._lock:
                sockets = tuple(self._connections.get(digest, ()))
            for ws in sockets:
                asyncio.create_task(self._close(ws, 4401))

        loop.call_soon_threadsafe(close)

    async def handle(self, request: web.Request) -> web.StreamResponse:
        peer = request.remote or ""
        if not is_private_ip(peer):
            LOGGER.warning("refused_foreign_ip ip=%s", peer)
            return web.json_response(
                encode_message(error("forbidden", "connection refused")), status=403
            )
        if self.paused:
            return web.json_response(
                encode_message(error("not_available", "server is paused")), status=503
            )

        ws = web.WebSocketResponse(max_msg_size=WS_MAX_MESSAGE_BYTES, compress=False)
        await ws.prepare(request)
        loop = asyncio.get_running_loop()
        self._loop = loop
        authenticated = False
        digest: str | None = None
        held_buttons: set[str] = set()
        held_keys: set[str] = set()
        moves = MoveAccumulator(self.injectors.mouse.move)
        limiter = RateLimiter(self.clock)
        screen_state = _ScreenState()
        file_state = _FileState(FileTransferService(self.settings, self.received_dir))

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
                                # The idle timeout applies to authenticated
                                # sockets; start it after hello completes.
                                idle_handle.cancel()
                                idle_handle = loop.call_later(
                                    self.idle_timeout,
                                    lambda: asyncio.create_task(self._close(ws, 4000)),
                                )
                                with self._lock:
                                    self._connections.setdefault(digest, set()).add(ws)
                                if self.paused:
                                    await self._close(ws, 1001)
                                    break
                        continue

                    with self._lock:
                        client = self._clients.get(ws)
                        if client is not None:
                            client.last_activity = self.clock.now()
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
                            file_state,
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
                    elif frame_type == FILE_CHUNK:
                        try:
                            chunk = decode_file_chunk(msg.data)
                        except CodecError:
                            await ws.send_str(
                                encode_message(
                                    error("bad_message", "invalid file chunk")
                                )
                            )
                            continue
                        try:
                            received = await asyncio.to_thread(
                                file_state.service.chunk, chunk.id, chunk.data
                            )
                        except TransferError as exc:
                            await ws.send_str(
                                encode_message(error(exc.code, exc.msg, chunk.id))
                            )
                            continue
                        now = self.clock.now()
                        last = file_state.last_progress.get(chunk.id)
                        if last is None or now - last >= 0.5:
                            file_state.last_progress[chunk.id] = now
                            await ws.send_str(
                                encode_message(
                                    FileProgress(id=chunk.id, bytes=received)
                                )
                            )
                    else:
                        await ws.send_str(
                            encode_message(error("bad_message", "unknown binary type"))
                        )

                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE, WSMsgType.CLOSED):
                    break
        finally:
            hello_handle.cancel()
            idle_handle.cancel()
            with self._lock:
                if digest is not None:
                    self._connections.get(digest, set()).discard(ws)
                self._clients.pop(ws, None)
            await self._release_pointer(screen_state)
            if screen_state.streamer is not None:
                try:
                    await screen_state.streamer.stop()
                except Exception:
                    LOGGER.exception("screen streamer stop failed")
                screen_state.streamer = None
            await asyncio.to_thread(file_state.service.cleanup_all)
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
        record, first_use = await asyncio.to_thread(
            self.tokens.authenticate, hello.token
        )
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
                    caps=list(self._capabilities),
                )
            )
        )
        with self._lock:
            self._clients[ws] = _Client(
                device=record.device,
                digest=record.hash,
                last_activity=self.clock.now(),
            )
        LOGGER.info("client connected device=%s ip=%s", record.device, peer)
        if first_use and self.on_first_connection is not None:
            try:
                self.on_first_connection(record.device)
            except Exception:
                LOGGER.debug("first-connection notifier failed", exc_info=True)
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
        await self._release_pointer(state)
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
            self._set_streaming(ws, False)
            if state.streamer is holder[0]:
                state.streamer = None
                state.screen_rect = None
                try:
                    asyncio.get_running_loop().create_task(self._release_pointer(state))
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
        self._set_streaming(ws, True)

    def _set_streaming(self, ws: web.WebSocketResponse, value: bool) -> None:
        with self._lock:
            client = self._clients.get(ws)
            if client is not None:
                client.streaming = value

    async def _pointer_abs(
        self, ws: web.WebSocketResponse, message: PointerAbs, state: _ScreenState
    ) -> None:
        rect = self._active_rect(state)
        if rect is None:
            await ws.send_str(
                encode_message(error("forbidden", "screen view is not active"))
            )
            return
        mouse = self.injectors.mouse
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

    async def _release_pointer(self, state: _ScreenState) -> None:
        button = state.held_pointer
        if button is None:
            return
        state.held_pointer = None
        try:
            self.injectors.mouse.up(button)
        except Exception:
            LOGGER.exception("pointer_abs release failed")

    def _active_rect(self, state: _ScreenState) -> tuple[int, int, int, int] | None:
        """Return this connection's monitor rect only while its own stream is live."""
        streamer = state.streamer
        if streamer is None or not streamer.active:
            return None
        return state.screen_rect

    async def _update_screen(
        self,
        ws: web.WebSocketResponse,
        message: ScreenUpdate,
        state: _ScreenState,
    ) -> None:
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
            await self._release_pointer(state)
            # Reject taps until the streamer emits the new monitor geometry.
            state.screen_rect = None

    async def _stop_screen(
        self, ws: web.WebSocketResponse, state: _ScreenState
    ) -> None:
        await self._release_pointer(state)
        if state.streamer is not None:
            await state.streamer.stop()
            state.streamer = None
        state.screen_rect = None
        self._set_streaming(ws, False)

    async def _begin_file(
        self,
        ws: web.WebSocketResponse,
        message: FileBegin,
        state: _FileState,
    ) -> None:
        try:
            await asyncio.to_thread(
                state.service.begin, message.id, message.name, message.size
            )
        except TransferError as exc:
            await ws.send_str(encode_message(error(exc.code, exc.msg, message.id)))

    async def _end_file(
        self,
        ws: web.WebSocketResponse,
        message: FileEnd,
        state: _FileState,
    ) -> None:
        try:
            name, size = await asyncio.to_thread(
                state.service.end, message.id, message.sha256
            )
        except TransferError as exc:
            state.last_progress.pop(message.id, None)
            await ws.send_str(encode_message(error(exc.code, exc.msg, message.id)))
            return
        state.last_progress.pop(message.id, None)
        await ws.send_str(encode_message(FileOk(id=message.id, size=size)))
        if self.on_file_received is not None:
            try:
                self.on_file_received(name, size)
            except Exception:
                LOGGER.debug("file notification failed", exc_info=True)

    async def _cancel_file(
        self,
        ws: web.WebSocketResponse,
        message: FileCancel,
        state: _FileState,
    ) -> None:
        state.last_progress.pop(message.id, None)
        try:
            await asyncio.to_thread(state.service.cancel, message.id)
        except TransferError as exc:
            await ws.send_str(encode_message(error(exc.code, exc.msg, message.id)))

    async def _dispatch(
        self,
        ws: web.WebSocketResponse,
        message: BaseModel,
        held_buttons: set[str],
        held_keys: set[str],
        moves: MoveAccumulator,
        screen_state: _ScreenState,
        file_state: _FileState,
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
            rect = self._active_rect(screen_state)
            if rect is not None:
                mouse.tap_abs(message.x, message.y, message.b, rect)
            else:
                await ws.send_str(
                    encode_message(error("forbidden", "screen view is not active"))
                )
        elif isinstance(message, PointerAbs):
            await self._pointer_abs(ws, message, screen_state)
        elif isinstance(message, ScreenStart):
            await self._start_screen(ws, message, screen_state)
        elif isinstance(message, ScreenUpdate):
            await self._update_screen(ws, message, screen_state)
        elif isinstance(message, ScreenStop):
            await self._stop_screen(ws, screen_state)
        elif isinstance(message, ScreenAck):
            if screen_state.streamer is not None:
                screen_state.streamer.ack(message.seq)
        elif isinstance(message, FileBegin):
            await self._begin_file(ws, message, file_state)
        elif isinstance(message, FileEnd):
            await self._end_file(ws, message, file_state)
        elif isinstance(message, FileCancel):
            await self._cancel_file(ws, message, file_state)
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
            if "media" not in self._capabilities:
                await ws.send_str(
                    encode_message(error("forbidden", "media controls are disabled"))
                )
            else:
                media.present(message.a)
                with self._lock:
                    client = self._clients.get(ws)
                    if client is not None:
                        if message.a == "start":
                            client.presenting = True
                        elif message.a == "end":
                            client.presenting = False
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
