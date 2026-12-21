"""Self-hosted rendezvous and opaque byte relay (R6)."""

from __future__ import annotations

import asyncio
import secrets
import uuid

from aiohttp import WSMsgType, web

__all__ = ["RelayService", "create_app"]


class RelayService:
    def __init__(self) -> None:
        self._pc_sockets: dict[str, web.WebSocketResponse] = {}
        self._pc_events: dict[str, asyncio.Event] = {}
        self._pc_tokens: dict[str, str] = {}  # token -> route_id
        self._sessions: dict[str, str] = {}  # session_token -> route_id
        self._meta: dict[str, dict[str, str]] = {}

    async def register(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except (ValueError, TypeError, web.HTTPException):
            return web.json_response({"error": "bad_json"}, status=400)
        device_id = str(payload.get("device_id", ""))
        fingerprint = str(payload.get("fingerprint", ""))
        route_id = uuid.uuid4().hex
        pc_token = secrets.token_urlsafe(32)
        self._pc_tokens[pc_token] = route_id
        self._pc_events[route_id] = asyncio.Event()
        self._meta[route_id] = {
            "device_id": device_id,
            "fingerprint": fingerprint,
        }
        host = request.host or "127.0.0.1"
        return web.json_response(
            {
                "route_id": route_id,
                "pc_token": pc_token,
                "pc_relay_url": f"ws://{host}/relay",
            }
        )

    async def match(self, request: web.Request) -> web.Response:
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
        token = request.query.get("token", "")
        role = request.query.get("role", "phone")
        if role == "pc":
            route_id = self._pc_tokens.get(token)
            if route_id is None:
                await ws.close(code=4401, message=b"unknown token")
                return ws
            self._pc_sockets[route_id] = ws
            ev = self._pc_events.get(route_id)
            if ev is not None:
                ev.set()
            while not ws.closed:
                await asyncio.sleep(0.05)
            self._pc_sockets.pop(route_id, None)
            return ws

        # phone role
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
        await self._pair(pc_ws, ws)
        return ws

    async def _pair(
        self, pc_ws: web.WebSocketResponse, phone_ws: web.WebSocketResponse
    ) -> None:
        async def pump(src: web.WebSocketResponse, dst: web.WebSocketResponse) -> None:
            try:
                async for msg in src:
                    if msg.type == WSMsgType.BINARY:
                        await dst.send_bytes(msg.data)
                    elif msg.type == WSMsgType.TEXT:
                        await dst.send_str(msg.data)
                    elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR, WSMsgType.CLOSED):
                        break
            except (ConnectionError, RuntimeError):
                pass
            try:
                await dst.close()
            except (ConnectionError, RuntimeError):
                pass

        await asyncio.gather(pump(pc_ws, phone_ws), pump(phone_ws, pc_ws))

    def app(self) -> web.Application:
        application = web.Application()
        application.router.add_post("/register", self.register)
        application.router.add_post("/match", self.match)
        application.router.add_get("/relay", self.relay)
        return application


def create_app() -> web.Application:
    return RelayService().app()
