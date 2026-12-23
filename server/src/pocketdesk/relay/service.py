"""Self-hostable rendezvous and opaque byte relay (R6, hardened).

The relay authenticates PC registration with a server identity proof, issues
signed short-lived role/route-bound tokens, and copies only binary WebSocket
frames between one phone and one PC socket. It never inspects TLS payload.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from aiohttp import WSMsgType, web
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from pocketdesk.relay.limits import (
    BoundedReplayCache,
    ReplayCacheFull,
    SlidingWindowLimiter,
)
from pocketdesk.relay.maintenance import RelayMaintenance, _PCConn
from pocketdesk.relay.pump import Tunnel, force_close
from pocketdesk.relay.rendezvous import RendezvousMixin
from pocketdesk.relay.tokens import (
    b64u_encode,
)
from pocketdesk.relay.validation import (
    bearer_token,
    validate_public_url,
)

__all__ = ["RelayService", "create_app"]

MAX_CLOCK_SKEW_S = 300
PC_TOKEN_TTL_S = 300
SESSION_TOKEN_TTL_S = 60


class RelayService(RendezvousMixin, RelayMaintenance):
    def __init__(
        self,
        *,
        signing_key: Ed25519PrivateKey | None = None,
        require_tls: bool = True,
        public_url: str = "",
        trust_proxy_headers: bool = False,
        register_rate_per_min: int = 20,
        match_rate_per_min: int = 20,
        match_route_rate_per_min: int = 10,
        global_rate_per_min: int = 120,
        max_tracked_keys: int = 4096,
        max_token_replays: int = 4096,
        max_nonces: int = 4096,
        pc_token_ttl_s: int = PC_TOKEN_TTL_S,
        session_token_ttl_s: int = SESSION_TOKEN_TTL_S,
        max_pc_sockets: int = 500,
        max_relays: int = 100,
        max_relays_per_pc: int = 4,
        idle_timeout: float = 30.0,
        max_message_bytes: int = 1_048_576,
        max_session_bytes: int = 600_000_000,
        max_bytes_per_second: int = 5_000_000,
        max_frames_per_second: int = 1000,
        sweep_interval: float = 1.0,
    ) -> None:
        self._signing_key = signing_key or Ed25519PrivateKey.generate()
        self._public_key: Ed25519PublicKey = self._signing_key.public_key()
        self._require_tls = bool(require_tls)
        self._public_url = validate_public_url(public_url)
        if self._require_tls and self._public_url.startswith("http://"):
            raise ValueError("public_url must use https when require_tls is on")
        self._trust_proxy_headers = bool(trust_proxy_headers)
        self._register_limit = int(register_rate_per_min)
        self._match_limit = int(match_rate_per_min)
        self._match_route_limit = int(match_route_rate_per_min)
        self._global_limit = int(global_rate_per_min)
        self._limiter = SlidingWindowLimiter(60.0, max_tracked_keys)
        self._token_replays = BoundedReplayCache(max_token_replays)
        self._nonces = BoundedReplayCache(max_nonces)
        self._pc_ttl = int(pc_token_ttl_s)
        self._session_ttl = int(session_token_ttl_s)
        self._max_pc_sockets = int(max_pc_sockets)
        self._max_relays = int(max_relays)
        self._max_relays_per_pc = int(max_relays_per_pc)
        self._idle_timeout = float(idle_timeout)
        self._max_message_bytes = int(max_message_bytes)
        self._max_session_bytes = int(max_session_bytes)
        self._max_bytes_per_second = int(max_bytes_per_second)
        if int(max_frames_per_second) < 1:
            raise ValueError("max_frames_per_second must be at least 1")
        self._max_frames_per_second = int(max_frames_per_second)
        self._sweep_interval = max(0.05, float(sweep_interval))
        self._lock = asyncio.Lock()
        self._routes: dict[str, _PCConn] = {}
        self._active_relays = 0
        self._route_relays: dict[str, int] = {}
        self._active_pairs: set[web.WebSocketResponse] = set()
        self._killed = False
        self._sweeper: asyncio.Task[Any] | None = None

    @property
    def public_key_b64(self) -> str:
        return b64u_encode(self._public_key.public_bytes_raw())

    @property
    def active_relays(self) -> int:
        return self._active_relays

    @property
    def active_routes(self) -> tuple[str, ...]:
        return tuple(self._routes)

    async def _prepare_relay(
        self, request: web.Request, expected_typ: str
    ) -> tuple[web.WebSocketResponse, dict[str, Any] | None, str]:
        ws = web.WebSocketResponse(
            max_msg_size=self._max_message_bytes + 65_536, compress=False
        )
        await ws.prepare(request)
        if request.query:
            await force_close(ws, 4401, b"header auth required")
            return ws, None, ""
        if self._require_tls and not self._secure(request):
            await force_close(ws, 4413, b"tls required")
            return ws, None, ""
        if self._killed:
            await force_close(ws, 4413, b"relay killed")
            return ws, None, ""
        claims, error_code = self._authorize(bearer_token(request), expected_typ)
        if claims is None:
            await force_close(ws, 4401, error_code.encode())
            return ws, None, ""
        return ws, claims, ""

    async def relay_pc(self, request: web.Request) -> web.WebSocketResponse:
        ws, claims, _ = await self._prepare_relay(request, "pc")
        if claims is None:
            return ws
        route_id = str(claims["route_id"])
        old: _PCConn | None = None
        conn: _PCConn | None = None
        close: tuple[int, bytes] | None = None
        async with self._lock:
            if self._killed:
                close = (4413, b"relay killed")
            else:
                try:
                    token_added = self._token_replays.check_and_add(
                        f"pc:{claims['jti']}",
                        time.time(),
                        expires_at=claims["exp"],
                    )
                except ReplayCacheFull:
                    close = (4413, b"replay_cache_full")
                else:
                    if not token_added:
                        close = (4401, b"token_reused")
                    elif (
                        len(self._routes) + self._active_relays
                        >= self._max_pc_sockets
                    ):
                        close = (4413, b"too many pc sockets")
                    else:
                        old = self._routes.pop(route_id, None)
                        conn = _PCConn(route_id=route_id, ws=ws)
                        self._routes[route_id] = conn
        if close is not None:
            await force_close(ws, close[0], close[1])
            return ws
        assert conn is not None
        try:
            if old is not None:
                await force_close(old.ws, 4413, b"replaced")
            while True:
                tunnel = conn.tunnel
                try:
                    msg = await asyncio.wait_for(
                        ws.receive(), timeout=self._idle_timeout
                    )
                except TimeoutError:
                    if tunnel is not None:
                        await tunnel.fail(4413, b"idle timeout")
                    else:
                        await force_close(ws, 4413, b"idle timeout")
                    break
                if msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR, WSMsgType.CLOSED):
                    break
                tunnel = conn.tunnel
                if tunnel is None:
                    await force_close(ws, 4413, b"unexpected frame")
                    break
                if not await tunnel.forward(ws, tunnel.phone_ws, msg):
                    break
        finally:
            try:
                if conn.tunnel is not None:
                    await conn.tunnel.fail(1000, b"")
            finally:
                self._active_pairs.discard(ws)
                async with self._lock:
                    if self._routes.get(route_id) is conn:
                        self._routes.pop(route_id, None)
                await force_close(ws)
        return ws

    async def relay_phone(self, request: web.Request) -> web.WebSocketResponse:
        ws, claims, _ = await self._prepare_relay(request, "relay")
        if claims is None:
            return ws
        route_id = str(claims["route_id"])
        conn: _PCConn | None = None
        tunnel: Tunnel | None = None
        close: tuple[int, bytes] | None = None
        async with self._lock:
            if self._killed:
                close = (4413, b"relay killed")
            else:
                try:
                    token_added = self._token_replays.check_and_add(
                        f"relay:{claims['jti']}",
                        time.time(),
                        expires_at=claims["exp"],
                    )
                except ReplayCacheFull:
                    close = (4413, b"replay_cache_full")
                else:
                    if not token_added:
                        close = (4401, b"token_reused")
                    else:
                        conn = self._routes.get(route_id)
                        if conn is None or conn.ws.closed:
                            if conn is not None:
                                self._routes.pop(route_id, None)
                            close = (4404, b"pc offline")
                        elif self._active_relays >= self._max_relays:
                            close = (4413, b"max relays")
                        elif (
                            self._route_relays.get(route_id, 0)
                            >= self._max_relays_per_pc
                        ):
                            close = (4413, b"too many relays for pc")
                        else:
                            self._routes.pop(route_id, None)
                            tunnel = Tunnel(
                                conn.ws,
                                ws,
                                idle_timeout=self._idle_timeout,
                                max_message_bytes=self._max_message_bytes,
                                max_session_bytes=self._max_session_bytes,
                                max_bytes_per_second=self._max_bytes_per_second,
                                max_frames_per_second=self._max_frames_per_second,
                            )
                            conn.tunnel = tunnel
                            self._active_relays += 1
                            self._route_relays[route_id] = (
                                self._route_relays.get(route_id, 0) + 1
                            )
                            self._active_pairs.add(ws)
                            self._active_pairs.add(conn.ws)
        if close is not None:
            await force_close(ws, close[0], close[1])
            return ws
        assert conn is not None and tunnel is not None
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(
                        ws.receive(), timeout=self._idle_timeout
                    )
                except TimeoutError:
                    await tunnel.fail(4413, b"idle timeout")
                    break
                if msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR, WSMsgType.CLOSED):
                    break
                if not await tunnel.forward(ws, conn.ws, msg):
                    break
        finally:
            try:
                await tunnel.fail(1000, b"")
            finally:
                self._active_pairs.discard(ws)
                self._active_pairs.discard(conn.ws)
                async with self._lock:
                    self._active_relays = max(0, self._active_relays - 1)
                    remaining = self._route_relays.get(route_id, 0) - 1
                    if remaining > 0:
                        self._route_relays[route_id] = remaining
                    else:
                        self._route_relays.pop(route_id, None)
                await force_close(ws)
        return ws

    def app(self) -> web.Application:
        application = web.Application()
        application.on_startup.append(self._on_startup)
        application.on_shutdown.append(self._on_shutdown)
        application.on_cleanup.append(self._on_cleanup)
        application.router.add_post("/register", self.register)
        application.router.add_post("/match", self.match)
        application.router.add_get("/relay/pc", self.relay_pc)
        application.router.add_get("/relay/phone", self.relay_phone)
        return application


def create_app() -> web.Application:
    return RelayService().app()
