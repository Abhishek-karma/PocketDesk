"""aiohttp application: root notice, /pair and /ws on one TLS port."""

from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from aiohttp import web

from pocketdesk.auth.pairing import PairingError, PairingManager
from pocketdesk.auth.tokens import TokenStore
from pocketdesk.identity import ServerIdentity
from pocketdesk.protocol.messages import clean_device_name, error
from pocketdesk.transport.ws_server import WebSocketServer, is_private_ip

if TYPE_CHECKING:
    from pocketdesk.auth.approval import PairingApprovals
    from pocketdesk.auth.audit import AuditLog

LOGGER = logging.getLogger("pocketdesk.transport.http")
Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
ROOT_NOTICE = "PocketDesk is running. Open the PocketDesk app on your phone to pair.\n"


@dataclass(frozen=True)
class HttpContext:
    pairing: PairingManager
    tokens: TokenStore
    ws_server: WebSocketServer
    is_paused: Callable[[], bool]
    server_identity: ServerIdentity
    audit: AuditLog | None = None
    approvals: PairingApprovals | None = None


def _error_response(status: int, code: str, msg: str) -> web.Response:
    return web.json_response(error(code, msg).model_dump(), status=status)


def create_app(ctx: HttpContext) -> web.Application:
    """Build the single-port application."""

    @web.middleware
    async def security_headers(
        request: web.Request, handler: Handler
    ) -> web.StreamResponse:
        response = await handler(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; base-uri 'none'; form-action 'none'; "
            "frame-ancestors 'none'",
        )
        return response

    @web.middleware
    async def lan_only(request: web.Request, handler: Handler) -> web.StreamResponse:
        if not is_private_ip(request.remote):
            LOGGER.warning("refused_foreign_ip ip=%s", request.remote)
            return _error_response(403, "forbidden", "connection refused")
        return await handler(request)

    app = web.Application(middlewares=[security_headers, lan_only])

    async def index(request: web.Request) -> web.StreamResponse:
        return web.Response(text=ROOT_NOTICE, content_type="text/plain")

    async def pair(request: web.Request) -> web.Response:
        peer = request.remote or ""
        if ctx.is_paused():
            return _error_response(503, "not_available", "server is paused")
        try:
            payload = await request.json()
        except (ValueError, TypeError, web.HTTPException):
            return _error_response(400, "bad_message", "invalid JSON body")
        if not isinstance(payload, dict):
            return _error_response(400, "bad_message", "body must be an object")

        try:
            device = clean_device_name(payload.get("device"))
        except ValueError:
            return _error_response(400, "bad_message", "invalid device name")

        public_key = payload.get("public_key")
        if public_key is not None:
            if not isinstance(public_key, str):
                return _error_response(400, "bad_message", "invalid public key")
            try:
                ServerIdentity.public_from_b64(public_key)
            except Exception:  # noqa: BLE001
                return _error_response(400, "bad_message", "invalid public key")

        try:
            ctx.pairing.consume(payload.get("code"), peer)
        except PairingError as exc:
            status = 429 if exc.code == "rate_limited" else 401
            return _error_response(status, exc.code, exc.msg)

        # A v2 device record (public_key present) needs explicit PC Allow.
        if public_key is not None and ctx.approvals is not None:
            approved = await ctx.approvals.request(device, peer)
            if not approved:
                if ctx.audit is not None:
                    ctx.audit.record(
                        "pairing_denied",
                        device=device,
                        transport="lan",
                    )
                return _error_response(403, "pairing_denied", "pairing denied on PC")

        token = await asyncio.to_thread(ctx.tokens.issue, device, public_key)
        record = await asyncio.to_thread(ctx.tokens.lookup, token)
        if ctx.audit is not None:
            ctx.audit.record(
                "pairing",
                device_id=record.device_id if record is not None else "",
                device=device,
                trust="trusted_attended",
                transport="lan",
            )
        LOGGER.info("device paired device=%s ip=%s", device, peer)
        return web.json_response(
            {
                "token": token,
                "device_id": record.device_id if record is not None else "",
                "server_key": base64.b64encode(ctx.server_identity.public_bytes).decode(
                    "ascii"
                ),
                "fingerprint": ctx.server_identity.fingerprint,
            }
        )

    async def favicon(request: web.Request) -> web.StreamResponse:
        return web.Response(status=204)

    app.router.add_get("/", index)
    app.router.add_post("/pair", pair)
    app.router.add_get("/ws", ctx.ws_server.handle)
    app.router.add_get("/favicon.ico", favicon)
    return app
