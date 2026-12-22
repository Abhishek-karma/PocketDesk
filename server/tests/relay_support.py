"""Shared helpers for R6 relay tests."""

from __future__ import annotations

import secrets
import time
from typing import Any

from aiohttp import ClientSession, web
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.identity import ServerIdentity
from pocketdesk.relay.service import RelayService
from pocketdesk.relay.tokens import (
    b64u_encode,
    derive_route_id,
    encode_registration_proof,
)


def new_identity() -> ServerIdentity:
    return ServerIdentity(Ed25519PrivateKey.generate())


def new_service(**kwargs: Any) -> RelayService:
    kwargs.setdefault("require_tls", False)
    return RelayService(**kwargs)


async def start_relay(service: RelayService) -> tuple[web.AppRunner, str]:
    runner = web.AppRunner(service.app(), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, f"http://127.0.0.1:{port}"


def registration_payload(
    identity: ServerIdentity,
    *,
    nonce: str | None = None,
    timestamp: int | None = None,
    device_id: str = "TEST-PC",
    route_id: str | None = None,
    signature: str | None = None,
    fingerprint: str | None = None,
) -> dict[str, Any]:
    route = route_id or derive_route_id(identity.public_bytes)
    ts = int(time.time()) if timestamp is None else timestamp
    nonce_value = nonce or secrets.token_urlsafe(18)
    sig = signature or encode_registration_proof(
        identity.private_key, route, nonce_value, ts
    )
    return {
        "v": 1,
        "route_id": route,
        "server_identity": b64u_encode(identity.public_bytes),
        "fingerprint": identity.fingerprint if fingerprint is None else fingerprint,
        "device_id": device_id,
        "nonce": nonce_value,
        "timestamp": ts,
        "signature": sig,
    }


async def register_pc(
    client: ClientSession,
    base: str,
    identity: ServerIdentity,
    *,
    headers: dict[str, str] | None = None,
    **kwargs: Any,
) -> tuple[int, dict[str, Any]]:
    resp = await client.post(
        f"{base}/register",
        json=registration_payload(identity, **kwargs),
        headers=headers,
    )
    try:
        data = await resp.json()
    except Exception:  # noqa: BLE001
        data = {"error": await resp.text()}
    return resp.status, data


async def attach_pc(
    client: ClientSession,
    base: str,
    token: str,
    *,
    path: str = "/relay/pc",
    headers: dict[str, str] | None = None,
) -> Any:
    ws_url = base.replace("http://", "ws://").replace("https://", "wss://")
    merged = {"Authorization": f"Bearer {token}"}
    if headers:
        merged.update(headers)
    return await client.ws_connect(f"{ws_url}{path}", headers=merged)


async def attach_pc_reg(
    client: ClientSession,
    base: str,
    reg: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
) -> Any:
    return await attach_pc(client, base, str(reg["pc_token"]), headers=headers)


async def match_phone(
    client: ClientSession,
    base: str,
    route_id: str,
    *,
    device_id: str = "",
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    body: dict[str, Any] = {"route_id": route_id}
    if device_id:
        body["device_id"] = device_id
    resp = await client.post(f"{base}/match", json=body, headers=headers)
    try:
        data = await resp.json()
    except Exception:  # noqa: BLE001
        data = {"error": await resp.text()}
    return resp.status, data


async def attach_phone(
    client: ClientSession,
    base: str,
    match: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
) -> Any:
    ws_url = base.replace("http://", "ws://").replace("https://", "wss://")
    path = str(match.get("relay_url", f"{ws_url}/relay/phone"))
    if path.startswith("ws"):
        url = path
    else:
        url = f"{ws_url}{path}"
    merged = {"Authorization": f"Bearer {match['session_token']}"}
    if headers:
        merged.update(headers)
    return await client.ws_connect(url, headers=merged)


async def wait_route(
    service: RelayService, identity: ServerIdentity, timeout: float = 5.0
) -> str:
    import asyncio

    route_id = derive_route_id(identity.public_bytes)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if route_id in service.active_routes:
            return route_id
        await asyncio.sleep(0.02)
    raise AssertionError(f"route not attached: {route_id}")
