"""Signed relay tokens, stable route ids and registration proof helpers."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

TOKEN_PREFIX = "pd1"
ROUTE_PREFIX = "r_"
ROUTE_ID_RE = re.compile(r"^r_[0-9a-f]{32}$")
NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
FINGERPRINT_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class TokenError(ValueError):
    """Relay token verification failure with a stable error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(value: str) -> bytes:
    """Decode base64url or standard base64, with or without padding."""
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ValueError("bad base64")
    if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", value):
        raise ValueError("bad base64")
    normalized = value.replace("-", "+").replace("_", "/")
    normalized += "=" * (-len(normalized) % 4)
    try:
        return base64.b64decode(normalized, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("bad base64") from exc


def derive_route_id(public_key_bytes: bytes) -> str:
    """Stable route id derived from the PC server identity public key."""
    digest = hashlib.sha256(b"pocketdesk-route-v1" + public_key_bytes).hexdigest()
    return ROUTE_PREFIX + digest[:32]


def registration_signing_input(route_id: str, nonce: str, timestamp: int) -> bytes:
    return f"pocketdesk-register-v1\n{route_id}\n{nonce}\n{timestamp}".encode()


def encode_registration_proof(
    private_key: Ed25519PrivateKey, route_id: str, nonce: str, timestamp: int
) -> str:
    data = registration_signing_input(route_id, nonce, timestamp)
    return b64u_encode(private_key.sign(data))


def verify_registration_proof(
    public_key_b64: str,
    route_id: str,
    nonce: str,
    timestamp: int,
    signature_b64: str,
) -> bool:
    try:
        public_key = Ed25519PublicKey.from_public_bytes(b64u_decode(public_key_b64))
        signature = b64u_decode(signature_b64)
        public_key.verify(
            signature, registration_signing_input(route_id, nonce, timestamp)
        )
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def issue_token(
    signing_key: Ed25519PrivateKey,
    *,
    typ: str,
    route_id: str,
    iat: int,
    exp: int,
    jti: str,
    device_id: str = "",
) -> str:
    payload: dict[str, Any] = {
        "typ": typ,
        "route_id": route_id,
        "iat": iat,
        "exp": exp,
        "jti": jti,
    }
    if device_id:
        payload["device_id"] = device_id
    body = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    signing_input = f"{TOKEN_PREFIX}.{b64u_encode(body)}".encode("ascii")
    signature = b64u_encode(signing_key.sign(signing_input))
    return f"{TOKEN_PREFIX}.{b64u_encode(body)}.{signature}"


def verify_token(
    token: str,
    public_key: Ed25519PublicKey,
    *,
    now: float,
    expected_typ: str | None = None,
    expected_route: str | None = None,
    skew_s: int = 30,
) -> dict[str, Any]:
    """Verify a signed token. Replay (`jti`) is checked by the caller."""
    if not isinstance(token, str) or len(token) > 2048:
        raise TokenError("invalid_token")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        raise TokenError("invalid_token")
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    try:
        signature = b64u_decode(parts[2])
        public_key.verify(signature, signing_input)
    except (InvalidSignature, ValueError):
        raise TokenError("invalid_token") from None
    try:
        payload = json.loads(b64u_decode(parts[1]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise TokenError("invalid_token") from None
    if not isinstance(payload, dict):
        raise TokenError("invalid_token")
    typ = payload.get("typ")
    route_id = payload.get("route_id")
    iat = payload.get("iat")
    exp = payload.get("exp")
    jti = payload.get("jti")
    if (
        typ not in {"pc", "relay"}
        or not isinstance(route_id, str)
        or not ROUTE_ID_RE.fullmatch(route_id)
        or not isinstance(jti, str)
        or not 16 <= len(jti) <= 128
        or not isinstance(iat, int)
        or isinstance(iat, bool)
        or not isinstance(exp, int)
        or isinstance(exp, bool)
    ):
        raise TokenError("invalid_token")
    if expected_typ is not None and typ != expected_typ:
        raise TokenError("invalid_role")
    if expected_route is not None and route_id != expected_route:
        raise TokenError("wrong_route")
    if exp <= now:
        raise TokenError("token_expired")
    if iat > now + skew_s:
        raise TokenError("invalid_token")
    device_id = payload.get("device_id", "")
    if not isinstance(device_id, str) or len(device_id) > 128:
        raise TokenError("invalid_token")
    return payload


def public_key_from_b64(value: str) -> Ed25519PublicKey:
    raw = b64u_decode(value)
    if len(raw) != 32:
        raise ValueError("bad public key length")
    return Ed25519PublicKey.from_public_bytes(raw)
