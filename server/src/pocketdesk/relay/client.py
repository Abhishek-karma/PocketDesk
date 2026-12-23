"""PC-side client that registers with a relay and bridges bytes (R6)."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlparse

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

from pocketdesk.auth.tls import ssl_context
from pocketdesk.relay.tokens import (
    TokenError,
    b64u_encode,
    derive_route_id,
    encode_registration_proof,
    public_key_from_b64,
    verify_token,
)
from pocketdesk.transport.http_server import create_relay_app

LOGGER = logging.getLogger("pocketdesk.relay.client")

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _is_local_host(host: str) -> bool:
    """Allow plain HTTP only for loopback or private-network dev relays."""
    if host.lower() in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def _require_secure_url(url: str, *, ws: bool = False) -> str:
    parsed = urlparse(url)
    allowed = {"wss", "ws"} if ws else {"https", "http"}
    if parsed.scheme not in allowed or not parsed.hostname:
        raise ValueError("invalid relay URL")
    if parsed.scheme in {"http", "ws"} and not _is_local_host(parsed.hostname):
        raise ValueError("relay URL must use HTTPS/WSS unless it is loopback/private")
    return url


class RelayClient:
    """Registers a PC with a relay and bridges relay sessions to the server."""

    def __init__(
        self,
        server: Any,
        relay_url: str,
        *,
        relay_signing_key: str = "",
        base_retry: float = 1.0,
        max_retry: float = 10.0,
        request_timeout: float = 5.0,
    ) -> None:
        self.server = server
        parsed = urlparse(relay_url.rstrip("/"))
        if parsed.scheme == "wss":
            relay_url = "https://" + relay_url[len("wss://") :]
        elif parsed.scheme == "ws":
            relay_url = "http://" + relay_url[len("ws://") :]
        self.relay_url = _require_secure_url(relay_url.rstrip("/"))
        self.relay_signing_key = relay_signing_key
        self._base_retry = float(base_retry)
        self._max_retry = float(max_retry)
        self._request_timeout = float(request_timeout)
        self._running = False
        self._task: asyncio.Task[Any] | None = None
        self.route_id: str = ""
        self.pc_token: str = ""
        self.pc_relay_url: str = ""
        self.local_port: int = 0
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None

    async def start(self) -> None:
        self._running = True
        try:
            await self._start_local_listener()
        except Exception:
            LOGGER.exception("relay local listener failed")
            self._running = False
            return
        # The background loop keeps retrying registration/attach even when
        # the relay is down at startup or restarts later.
        self._task = asyncio.ensure_future(self._session_loop())

    async def _start_local_listener(self) -> None:
        """Open a loopback TLS listener marked as the internet profile."""
        tls = getattr(self.server, "tls", None)
        ws_server = getattr(self.server, "ws_server", None)
        if tls is None or ws_server is None:
            raise RuntimeError("relay listener needs TLS and ws server")
        self._runner = web.AppRunner(create_relay_app(ws_server), access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(
            self._runner,
            host="127.0.0.1",
            port=0,
            ssl_context=ssl_context(tls),
        )
        await self._site.start()
        server = getattr(self._site, "_server", None)
        sockets = getattr(server, "sockets", None)
        if not sockets:
            raise RuntimeError("relay listener did not bind")
        self.local_port = int(sockets[0].getsockname()[1])

    async def _stop_local_listener(self) -> None:
        self._site = None
        runner = self._runner
        self._runner = None
        self.local_port = 0
        if runner is not None:
            await runner.cleanup()

    async def stop(self) -> None:
        self._running = False
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, OSError, RuntimeError):
                pass
        self._task = None
        await self._stop_local_listener()

    async def _session_loop(self) -> None:
        delay = self._base_retry
        while self._running:
            progressed = False
            try:
                await self._session_once()
                progressed = True
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("relay session failed: %s", type(exc).__name__)
            if not self._running:
                break
            if progressed:
                delay = self._base_retry
                await asyncio.sleep(0.1)
                continue
            await asyncio.sleep(delay)
            delay = min(self._max_retry, delay * 2)

    async def _register(self) -> None:
        identity = getattr(self.server, "server_identity", None)
        if identity is None:
            raise RuntimeError("relay requires a server identity key")
        public_b64 = b64u_encode(identity.public_bytes)
        route_id = derive_route_id(identity.public_bytes)
        now = int(time.time())
        nonce = secrets.token_urlsafe(18)
        settings = getattr(self.server, "settings", None)
        device_id = getattr(settings, "server_name", "pc") if settings else "pc"
        payload = {
            "v": 1,
            "route_id": route_id,
            "server_identity": public_b64,
            "fingerprint": identity.fingerprint,
            "device_id": device_id,
            "nonce": nonce,
            "timestamp": now,
            "signature": encode_registration_proof(
                identity.private_key, route_id, nonce, now
            ),
        }
        timeout = ClientTimeout(total=self._request_timeout)
        async with (
            ClientSession(timeout=timeout) as session,
            session.post(f"{self.relay_url}/register", json=payload) as resp,
        ):
            if resp.status != 200:
                raise RuntimeError(f"relay register HTTP {resp.status}")
            data = await resp.json()
        route_id = str(data.get("route_id", ""))
        token = str(data.get("pc_token", ""))
        ws_url = str(data.get("pc_relay_url", ""))
        if not route_id or not token or not ws_url:
            raise RuntimeError("relay register response is missing fields")
        if route_id != payload["route_id"]:
            raise RuntimeError("relay returned a different route id")
        _require_secure_url(ws_url, ws=True)
        if self.relay_signing_key:
            claims = verify_token(
                token,
                public_key_from_b64(self.relay_signing_key),
                now=time.time(),
                expected_typ="pc",
                expected_route=route_id,
            )
            if claims.get("route_id") != route_id:
                raise TokenError("wrong_route")
        self.route_id = route_id
        self.pc_token = token
        self.pc_relay_url = ws_url

    async def _session_once(self) -> None:
        await self._register()
        headers = {"Authorization": f"Bearer {self.pc_token}"}
        timeout = ClientTimeout(total=self._request_timeout)
        async with ClientSession(timeout=timeout) as session:
            ws = await session.ws_connect(
                self.pc_relay_url, headers=headers, heartbeat=None
            )
            try:
                reader, writer = await asyncio.open_connection(
                    "127.0.0.1", self.local_port
                )
            except OSError as exc:
                await ws.close()
                # Raise so the retry loop treats this as a failure and keeps
                # its exponential backoff instead of resetting to base_retry.
                raise RuntimeError("local bridge connection failed") from exc
            try:
                await self._bridge(ws, reader, writer)
            finally:
                writer.close()
                with contextlib.suppress(Exception):
                    await writer.wait_closed()
                await ws.close()

    async def _bridge(
        self,
        ws: Any,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        async def relay_to_local() -> None:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    writer.write(msg.data)
                    await writer.drain()
                elif msg.type == WSMsgType.TEXT:
                    # Relay forwards opaque bytes only; text is a violation.
                    with contextlib.suppress(Exception):
                        await ws.close(code=4409)
                    break
                elif msg.type in (
                    WSMsgType.CLOSE,
                    WSMsgType.ERROR,
                    WSMsgType.CLOSED,
                ):
                    break
            with contextlib.suppress(OSError, RuntimeError):
                writer.close()

        async def local_to_relay() -> None:
            while True:
                data = await reader.read(65_536)
                if not data:
                    break
                await ws.send_bytes(data)
            with contextlib.suppress(Exception):
                await ws.close()

        await asyncio.gather(relay_to_local(), local_to_relay())
