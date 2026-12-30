"""Per-connection session state for one WebSocket client."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiohttp import web

    from pocketdesk.clock import Clock
    from pocketdesk.files.transfer import FileTransferService
    from pocketdesk.input.coalesce import MoveAccumulator
    from pocketdesk.screen.streamer import ScreenStreamer
    from pocketdesk.transport.rate_limit import RateLimiter


@dataclass
class ScreenState:
    streamer: ScreenStreamer | None = None
    held_pointer: str | None = None
    # Per-connection screen rect for tap_abs/pointer_abs mapping.
    # Set when screen streaming starts and cleared on stop.
    screen_rect: tuple[int, int, int, int] | None = None


@dataclass(frozen=True)
class ClientInfo:
    device: str
    digest: str
    streaming: bool
    last_activity: float
    presenting: bool = False


@dataclass
class FileState:
    service: FileTransferService
    last_progress: dict[str, float] = field(default_factory=dict)


@dataclass
class Session:
    """All mutable state owned by one WebSocket connection."""

    ws: web.WebSocketResponse
    peer: str
    clock: Clock
    moves: MoveAccumulator
    limiter: RateLimiter
    files: FileState
    device: str = ""
    device_id: str = ""
    digest: str = ""
    authenticated: bool = False
    streaming: bool = False
    last_activity: float = 0.0
    presenting: bool = False
    clipboard_watch: bool = False
    # Per-device permission set enforced in dispatch (R3).
    permissions: frozenset[str] | None = None
    is_controller: bool = True
    idle_handle: object | None = None
    # v2 session grant metadata (R5).
    session_id: str = ""
    granted_at: float = 0.0
    idle_timeout_s: float = 900.0
    held_buttons: set[str] = field(default_factory=set)
    held_keys: set[str] = field(default_factory=set)
    challenge_nonce: str = ""
    pre_auth_attempts: int = 0
    screen: ScreenState = field(default_factory=ScreenState)


class SessionRegistry:
    """Thread-safe registry of live sessions and authenticated sockets."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._connections: dict[str, set[web.WebSocketResponse]] = {}
        self._sessions: dict[web.WebSocketResponse, Session] = {}
        self._lock = threading.Lock()

    def register(self, session: Session, device: str, digest: str) -> None:
        with self._lock:
            session.device = device
            session.digest = digest
            session.last_activity = self._clock.now()
            self._sessions[session.ws] = session

    def connect(self, digest: str, ws: web.WebSocketResponse) -> None:
        with self._lock:
            self._connections.setdefault(digest, set()).add(ws)

    def touch(self, session: Session) -> None:
        with self._lock:
            session.last_activity = self._clock.now()

    def set_streaming(self, session: Session, value: bool) -> None:
        with self._lock:
            client = self._sessions.get(session.ws)
            if client is not None:
                client.streaming = value

    def set_presenting(self, session: Session, value: bool) -> None:
        with self._lock:
            client = self._sessions.get(session.ws)
            if client is not None:
                client.presenting = value

    def rename_device(self, device_id: str, name: str) -> None:
        with self._lock:
            for client in self._sessions.values():
                if client.device_id == device_id:
                    client.device = name

    def remove(self, session: Session) -> None:
        with self._lock:
            if session.digest:
                sockets = self._connections.get(session.digest)
                if sockets is not None:
                    sockets.discard(session.ws)
                    if not sockets:
                        self._connections.pop(session.digest, None)
            self._sessions.pop(session.ws, None)

    def sockets(self) -> tuple[web.WebSocketResponse, ...]:
        with self._lock:
            return tuple(self._sessions)

    def sessions(self) -> tuple[Session, ...]:
        with self._lock:
            return tuple(self._sessions.values())

    def sockets_for(self, digest: str) -> tuple[web.WebSocketResponse, ...]:
        with self._lock:
            return tuple(self._connections.get(digest, ()))

    def sockets_for_device(self, device_id: str) -> tuple[web.WebSocketResponse, ...]:
        with self._lock:
            return tuple(
                ws
                for ws, session in self._sessions.items()
                if session.device_id == device_id
            )

    def client_snapshot(self) -> tuple[ClientInfo, ...]:
        with self._lock:
            clients = tuple(self._sessions.values())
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
