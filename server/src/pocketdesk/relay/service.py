"""Self-hosted rendezvous and opaque byte relay (R6)."""

from __future__ import annotations

import asyncio
import collections
import contextlib
import secrets
import time
import uuid
from typing import Any

from aiohttp import WSMsgType, web

__all__ = ["RelayService", "create_app"]


class RelayService:
    def __init__(
        self,
        rate_limit: int = 20,
        max_relays: int = 100,
        max_relays_per_pc: int = 4,
        idle_timeout: float = 30.0,
        max_message_bytes: int = 1_048_576,
        max_session_bytes: int = 100_000_000,
        max_bytes_per_second: int = 5_000_000,
    ) -> None:
        self._pc_sockets: dict[str, web.WebSocketResponse] = {}
        self._pc_events: dict[str, asyncio.Event] = {}
        self._pc_tokens: dict[str, str] = {}
        self._sessions: dict[str, str] = {}
        self._rate_limit = rate_limit
        self._rate_hits: dict[str, list[float]] = {}
        self._max_relays = max_relays
        self._max_relays_per_pc = max_relays_per_pc
        self._idle_timeout = idle_timeout
        self._max_message_bytes = max_message_bytes
        self._max_session_bytes = max_session_bytes
        self._max_bytes_per_second = max_bytes_per_second
        self._active_relays = 0
        self._route_relays: dict[str, int] = {}
        self._killed = False
        self._pc_tasks: dict[str, asyncio.Task[Any]] = {}
        self._pc_watchers: dict[str, asyncio.Task[Any]] = {}

    def kill(self) -> None:
        self._killed = True
        for ws in list(self._pc_sockets.values()):
            try:
                asyncio.ensure_future(ws.close(code=4413, message=b"relay killed"))
            except RuntimeError:
                pass

    def _allow(self, key: str) -> bool:
        now = time.monotonic()
        window = 60.0
        hits = [h for h in self._rate_hits.get(key, []) if now - h < window]
        if len(hits) >= self._rate_limit:
            self._rate_hits[key] = hits
            return False
        hits.append(now)
        self._rate_hits[key] = hits
        return True

    async def _watch_pc(self, ws: web.WebSocketResponse, route_id: str) -> None:
        try:
            while True:
                msg = await ws.receive()
                if msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR, WSMsgType.CLOSED):
                    break
        except asyncio.CancelledError:
            return
        task = self._pc_tasks.get(route_id)
        if task is not None and not task.done():
            task.cancel()

    async def register(self, request: web.Request) -> web.Response:
        peer = request.remote or "unknown"
        if self._killed:
            return web.json_response({"error": "relay_killed"}, status=503)
        if not self._allow(f"register:{peer}"):
            return web.json_response({"error": "rate_limited"}, status=429)
        try:
            await request.json()
        except (ValueError, TypeError, web.HTTPException):
            return web.json_response({"error": "bad_json"}, status=400)
        route_id = uuid.uuid4().hex
        pc_token = secrets.token_urlsafe(32)
        self._pc_tokens[pc_token] = route_id
        self._pc_events[route_id] = asyncio.Event()
        host = request.host or "127.0.0.1"
        return web.json_response(
            {
                "route_id": route_id,
                "pc_token": pc_token,
                "pc_relay_url": f"ws://{host}/relay",
            }
        )

    async def match(self, request: web.Request) -> web.Response:
        peer = request.remote or "unknown"
        if self._killed:
            return web.json_response({"error": "relay_killed"}, status=503)
        if not self._allow(f"match:{peer}"):
            return web.json_response({"error": "rate_limited"}, status=429)
        try:
            payload = await request.json()
        except (ValueError, TypeError, web.HTTPException):
            return web.json_response({"error": "bad_json"}, status=400)
        route_id = str(payload.get("route_id", ""))
        if route_id not in self._pc_events:
            return web.json_response({"error": "unknown_route"}, status=404)
        token = secrets.token_urlsafe(32)
        self._sessions[token] = route_id
        host = request.host or "127.0.0.1"
        return web.json_response(
            {"session_token": token, "relay_url": f"ws://{host}/relay"}
        )

    async def relay(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if self._killed:
            await ws.close(code=4413, message=b"relay killed")
            return ws
        token = request.query.get("token", "")
        role = request.query.get("role", "phone")
        if role == "pc":
            route_id = self._pc_tokens.get(token)
            if route_id is None:
                await ws.close(code=4401, message=b"unknown token")
                return ws
            existing = self._pc_sockets.get(route_id)
            if existing is not None and not existing.closed:
                await ws.close(code=4413, message=b"duplicate pc")
                return ws
            self._pc_sockets[route_id] = ws
            ev = self._pc_events.get(route_id)
            if ev is not None:
                ev.set()
            watcher = asyncio.ensure_future(self._watch_pc(ws, route_id))
            self._pc_watchers[route_id] = watcher
            _current = asyncio.current_task()
            assert _current is not None
            self._pc_tasks[route_id] = _current
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                pass
            finally:
                watcher.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await watcher
                self._pc_watchers.pop(route_id, None)
                self._pc_tasks.pop(route_id, None)
                self._pc_sockets.pop(route_id, None)
                with contextlib.suppress(Exception):
                    await ws.close()
            return ws

        route_id = self._sessions.get(token)
        if route_id is None:
            await ws.close(code=4401, message=b"unknown token")
            return ws
        ev = self._pc_events.get(route_id)
        if ev is not None:
            try:
                await asyncio.wait_for(ev.wait(), timeout=10.0)
            except TimeoutError:
                await ws.close(code=4404, message=b"pc offline")
                return ws
        pc_ws = self._pc_sockets.get(route_id)
        if pc_ws is None or pc_ws.closed:
            await ws.close(code=4404, message=b"pc offline")
            return ws
        pc_watcher: asyncio.Task[Any] | None = self._pc_watchers.get(route_id)
        if pc_watcher is not None:
            self._pc_watchers.pop(route_id, None)
            pc_watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pc_watcher
        if self._active_relays >= self._max_relays:
            await ws.close(code=4413)
            return ws
        if self._route_relays.get(route_id, 0) >= self._max_relays_per_pc:
            await ws.close(code=4413, message=b"too many relays for pc")
            return ws
        self._active_relays += 1
        self._route_relays[route_id] = self._route_relays.get(route_id, 0) + 1
        try:
            await self._pair(route_id, pc_ws, ws)
        finally:
            self._active_relays = max(0, self._active_relays - 1)
            self._route_relays[route_id] = max(
                0, self._route_relays.get(route_id, 0) - 1
            )
            pc_task = self._pc_tasks.get(route_id)
            if pc_task is not None:
                self._pc_tasks.pop(route_id, None)
                if not pc_task.done():
                    pc_task.cancel()
            with contextlib.suppress(Exception):
                await ws.close()
        return ws

    async def _pair(
        self, route_id: str, pc_ws: web.WebSocketResponse, phone_ws: web.WebSocketResponse
    ) -> None:
        recent: collections.deque[tuple[float, int]] = collections.deque()
        total_bytes = 0

        async def pump(src: web.WebSocketResponse, dst: web.WebSocketResponse) -> None:
            nonlocal total_bytes
            try:
                while not src.closed and not dst.closed:
                    try:
                        msg = await asyncio.wait_for(
                            src.receive(), timeout=self._idle_timeout
                        )
                    except TimeoutError:
                        await dst.close(code=4413)
                        return
                    if msg.type == WSMsgType.BINARY:
                        if len(msg.data) > self._max_message_bytes:
                            await dst.close(code=4409)
                            return
                        now = time.monotonic()
                        recent.append((now, len(msg.data)))
                        while recent and now - recent[0][0] > 1.0:
                            recent.popleft()
                        recent_bytes = sum(item[1] for item in recent)
                        total_bytes += len(msg.data)
                        if recent_bytes > self._max_bytes_per_second:
                            await dst.close(code=4413)
                            return
                        if total_bytes > self._max_session_bytes:
                            await dst.close(code=4413)
                            return
                        await dst.send_bytes(msg.data)
                    elif msg.type == WSMsgType.TEXT:
                        if len(msg.data) > self._max_message_bytes:
                            await dst.close(code=4409)
                            return
                        now = time.monotonic()
                        recent.append((now, len(msg.data)))
                        while recent and now - recent[0][0] > 1.0:
                            recent.popleft()
                        recent_bytes = sum(item[1] for item in recent)
                        total_bytes += len(msg.data)
                        if recent_bytes > self._max_bytes_per_second:
                            await dst.close(code=4413)
                            return
                        if total_bytes > self._max_session_bytes:
                            await dst.close(code=4413)
                            return
                        await dst.send_str(msg.data)
                    elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR, WSMsgType.CLOSED):
                        break
                    else:
                        break
            except (ConnectionError, RuntimeError, asyncio.IncompleteReadError):
                pass
            try:
                await dst.close()
            except (ConnectionError, RuntimeError):
                pass

        await asyncio.gather(pump(pc_ws, phone_ws), pump(phone_ws, pc_ws))
        for _ws in (pc_ws, phone_ws):
            with contextlib.suppress(Exception):
                await _ws.close()

    def app(self) -> web.Application:
        application = web.Application()
        application.router.add_post("/register", self.register)
        application.router.add_post("/match", self.match)
        application.router.add_get("/relay", self.relay)
        return application


def create_app() -> web.Application:
    return RelayService().app()
