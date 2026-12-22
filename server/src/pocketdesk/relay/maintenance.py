"""Relay maintenance mixin: kill switch, stale socket sweep and app cleanup."""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass
from typing import Any

from aiohttp import web

from pocketdesk.relay.limits import SlidingWindowLimiter
from pocketdesk.relay.pump import Tunnel, force_close


@dataclass
class _PCConn:
    route_id: str
    ws: web.WebSocketResponse
    tunnel: Tunnel | None = None


class RelayMaintenance:
    _routes: dict[str, _PCConn]
    _active_pairs: set[web.WebSocketResponse]
    _killed: bool
    _sweeper: asyncio.Task[Any] | None
    _sweep_interval: float
    _limiter: SlidingWindowLimiter
    _lock: asyncio.Lock

    def kill(self) -> None:
        """Kill switch: reject new work and close live routes/relays."""
        self._killed = True
        for conn in list(self._routes.values()):
            self._schedule_close(conn.ws, b"relay killed")
        for ws in list(self._active_pairs):
            self._schedule_close(ws, b"relay killed")

    @staticmethod
    def _schedule_close(ws: web.WebSocketResponse, reason: bytes) -> None:
        try:
            asyncio.ensure_future(force_close(ws, 4413, reason))
        except RuntimeError:
            pass

    async def _sweep_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._sweep_interval)
                self._limiter.purge(time.monotonic())
                async with self._lock:
                    for route_id, conn in list(self._routes.items()):
                        if conn.ws.closed:
                            self._routes.pop(route_id, None)
        except asyncio.CancelledError:
            return

    async def _on_startup(self, _app: web.Application) -> None:
        self._sweeper = asyncio.ensure_future(self._sweep_loop())

    async def _on_cleanup(self, _app: web.Application) -> None:
        if self._sweeper is not None:
            self._sweeper.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._sweeper
            self._sweeper = None
        for conn in list(self._routes.values()):
            await force_close(conn.ws, 1001)
        self._routes.clear()
