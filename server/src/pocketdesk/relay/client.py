"""PC-side client that registers with a relay and bridges bytes (R6)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from aiohttp import ClientSession, WSMsgType, web

from pocketdesk.auth.tls import ssl_context
from pocketdesk.transport.http_server import create_relay_app

LOGGER = logging.getLogger("pocketdesk.relay.client")


class RelayClient:
    """Registers a PC with a relay and bridges a relay session to the local server."""

    def __init__(self, server: Any, relay_url: str) -> None:
        self.server = server
        self.relay_url = relay_url.rstrip("/")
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
        try:
            await self._register()
        except Exception:
            LOGGER.exception("relay registration failed")
            await self._stop_local_listener()
            return
        if not self.pc_token or not self.pc_relay_url:
            await self._stop_local_listener()
            return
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
        while self._running:
            try:
                await self._session_once()
            except asyncio.CancelledError:
                break
            except Exception:
                LOGGER.exception("relay session ended; retrying")
                await asyncio.sleep(2.0)

    async def _register(self) -> None:
        async with ClientSession() as session:
            payload = {
                "device_id": getattr(self.server, "server_name", "pc"),
                "fingerprint": (
                    self.server.tls.fingerprint
                    if getattr(self.server, "tls", None) is not None
                    else ""
                ),
                "caps": list(getattr(self.server.ws_server, "capabilities", ())),
            }
            async with session.post(f"{self.relay_url}/register", json=payload) as resp:
                data = await resp.json()
            self.route_id = str(data.get("route_id", ""))
            self.pc_token = str(data.get("pc_token", ""))
            self.pc_relay_url = str(data.get("pc_relay_url", ""))

    async def _session_once(self) -> None:
        url = f"{self.pc_relay_url}?token={self.pc_token}&role=pc"
        async with ClientSession() as session:
            ws = await session.ws_connect(url)
            try:
                reader, writer = await asyncio.open_connection(
                    "127.0.0.1", self.local_port
                )
            except OSError:
                await ws.close()
                return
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
                    writer.write(msg.data.encode("utf-8"))
                    await writer.drain()
                elif msg.type in (
                    WSMsgType.CLOSE,
                    WSMsgType.ERROR,
                    WSMsgType.CLOSED,
                ):
                    break
            try:
                writer.close()
            except (OSError, RuntimeError):
                pass

        async def local_to_relay() -> None:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                await ws.send_bytes(data)

        await asyncio.gather(relay_to_local(), local_to_relay())
