"""Request validation and safe URL helpers for the relay service."""

from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from pocketdesk.relay.tokens import (
    FINGERPRINT_RE,
    NONCE_RE,
    ROUTE_ID_RE,
    b64u_decode,
    public_key_from_b64,
)

MAX_BODY_BYTES = 16_384
MAX_DEVICE_ID_LEN = 128


class BadRequest(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def validate_public_url(value: str) -> str:
    if not value:
        return ""
    cleaned = value.rstrip("/")
    if not cleaned.startswith(("https://", "http://")):
        raise ValueError("public_url must start with https:// or http://")
    return cleaned


def secure_request(request: web.Request, *, trust_proxy_headers: bool = False) -> bool:
    if request.scheme == "https":
        return True
    if trust_proxy_headers:
        return request.headers.get("X-Forwarded-Proto", "").lower() == "https"
    return False


def request_origin(
    request: web.Request,
    *,
    public_url: str = "",
    trust_proxy_headers: bool = False,
) -> str:
    """Build the public origin without trusting the Host header."""
    if public_url:
        return public_url
    host = "127.0.0.1"
    port = 0
    transport = request.transport
    if transport is not None:
        sockname = transport.get_extra_info("sockname")
        if isinstance(sockname, tuple) and len(sockname) >= 2:
            host = str(sockname[0])
            port = int(sockname[1])
    if ":" in host:
        host = f"[{host}]"
    scheme = (
        "https"
        if secure_request(request, trust_proxy_headers=trust_proxy_headers)
        else "http"
    )
    return f"{scheme}://{host}:{port}"


def websocket_url(
    request: web.Request,
    path: str,
    *,
    public_url: str = "",
    trust_proxy_headers: bool = False,
) -> str:
    origin = request_origin(
        request, public_url=public_url, trust_proxy_headers=trust_proxy_headers
    )
    if origin.startswith("https://"):
        origin = "wss://" + origin[len("https://") :]
    elif origin.startswith("http://"):
        origin = "ws://" + origin[len("http://") :]
    return origin + path


async def read_json(request: web.Request) -> dict[str, Any]:
    length = request.content_length
    if length is not None and length > MAX_BODY_BYTES:
        raise BadRequest(413, "payload_too_large")
    raw = await request.content.read(MAX_BODY_BYTES + 1)
    if len(raw) > MAX_BODY_BYTES:
        raise BadRequest(413, "payload_too_large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise BadRequest(400, "bad_json") from None
    if not isinstance(payload, dict):
        raise BadRequest(400, "bad_json")
    return payload


def validate_registration(payload: dict[str, Any]) -> dict[str, Any]:
    version = payload.get("v")
    route_id = payload.get("route_id")
    server_identity = payload.get("server_identity")
    fingerprint = payload.get("fingerprint")
    nonce = payload.get("nonce")
    timestamp = payload.get("timestamp")
    signature = payload.get("signature")
    device_id = payload.get("device_id", "")
    if (
        version != 1
        or isinstance(version, bool)
        or not isinstance(route_id, str)
        or not ROUTE_ID_RE.fullmatch(route_id)
        or not isinstance(server_identity, str)
        or not isinstance(fingerprint, str)
        or not FINGERPRINT_RE.fullmatch(fingerprint)
        or not isinstance(nonce, str)
        or not NONCE_RE.fullmatch(nonce)
        or not isinstance(timestamp, int)
        or isinstance(timestamp, bool)
        or not isinstance(signature, str)
        or not 1 <= len(signature) <= 256
        or not isinstance(device_id, str)
        or len(device_id) > MAX_DEVICE_ID_LEN
    ):
        raise BadRequest(400, "bad_json")
    try:
        raw_key = b64u_decode(server_identity)
        public_key_from_b64(server_identity)
    except ValueError:
        raise BadRequest(400, "bad_json") from None
    if len(raw_key) != 32:
        raise BadRequest(400, "bad_json")
    return {
        "route_id": route_id,
        "server_identity": server_identity,
        "fingerprint": fingerprint,
        "nonce": nonce,
        "timestamp": timestamp,
        "signature": signature,
        "device_id": device_id,
    }


def validate_match(payload: dict[str, Any]) -> tuple[str, str]:
    route_id = payload.get("route_id")
    device_id = payload.get("device_id", "")
    if (
        not isinstance(route_id, str)
        or not ROUTE_ID_RE.fullmatch(route_id)
        or not isinstance(device_id, str)
        or len(device_id) > MAX_DEVICE_ID_LEN
    ):
        raise BadRequest(400, "bad_json")
    return route_id, device_id


def bearer_token(request: web.Request) -> str:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return ""
    return header[len("Bearer ") :].strip()
