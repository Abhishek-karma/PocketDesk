"""Rendezvous HTTP mixin: PC registration and phone matching."""

from __future__ import annotations

import hashlib
import secrets
import time
from typing import Any

from aiohttp import web
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from pocketdesk.relay.limits import (
    BoundedReplayCache,
    ReplayCacheFull,
    SlidingWindowLimiter,
)
from pocketdesk.relay.tokens import (
    TokenError,
    b64u_decode,
    derive_route_id,
    issue_token,
    verify_registration_proof,
    verify_token,
)
from pocketdesk.relay.validation import (
    BadRequest,
    read_json,
    secure_request,
    validate_match,
    validate_registration,
    websocket_url,
)

MAX_CLOCK_SKEW_S = 300


class RendezvousMixin:
    _signing_key: Ed25519PrivateKey
    _public_key: Ed25519PublicKey
    _require_tls: bool
    _public_url: str
    _trust_proxy_headers: bool
    _register_limit: int
    _match_limit: int
    _match_route_limit: int
    _global_limit: int
    _limiter: SlidingWindowLimiter
    _nonces: BoundedReplayCache
    _pc_ttl: int
    _session_ttl: int
    _killed: bool
    _lock: Any
    _routes: dict[str, Any]

    def _secure(self, request: web.Request) -> bool:
        return secure_request(request, trust_proxy_headers=self._trust_proxy_headers)

    def _ws_url(self, request: web.Request, path: str) -> str:
        return websocket_url(
            request,
            path,
            public_url=self._public_url,
            trust_proxy_headers=self._trust_proxy_headers,
        )

    def _reject_tls(self, request: web.Request) -> web.Response | None:
        if self._require_tls and not self._secure(request):
            return web.json_response({"error": "tls_required"}, status=400)
        return None

    def _rate_ok(self, keys: list[tuple[str, int]], now: float) -> bool:
        return all(self._limiter.allow(k, limit, now) for k, limit in keys)

    async def register(self, request: web.Request) -> web.Response:
        rejected = self._reject_tls(request)
        if rejected is not None:
            return rejected
        if self._killed:
            return web.json_response({"error": "relay_killed"}, status=503)
        peer = request.remote or "unknown"
        if not self._rate_ok(
            [
                (f"register:{peer}", self._register_limit),
                ("register:global", self._global_limit),
            ],
            time.monotonic(),
        ):
            return web.json_response({"error": "rate_limited"}, status=429)
        try:
            validated = validate_registration(await read_json(request))
        except BadRequest as exc:
            return web.json_response({"error": exc.code}, status=exc.status)
        now = int(time.time())
        if abs(now - validated["timestamp"]) > MAX_CLOCK_SKEW_S:
            return web.json_response({"error": "stale_timestamp"}, status=401)
        public_key_b64 = validated["server_identity"]
        try:
            public_key_bytes = b64u_decode(public_key_b64)
        except ValueError:
            return web.json_response({"error": "bad_json"}, status=400)
        expected_route = derive_route_id(public_key_bytes)
        if validated["route_id"] != expected_route:
            return web.json_response({"error": "bad_route"}, status=403)
        fingerprint = hashlib.sha256(public_key_bytes).hexdigest()
        if fingerprint != validated["fingerprint"].lower():
            return web.json_response({"error": "bad_route"}, status=403)
        if not verify_registration_proof(
            public_key_b64,
            validated["route_id"],
            validated["nonce"],
            validated["timestamp"],
            validated["signature"],
        ):
            return web.json_response({"error": "bad_signature"}, status=401)
        try:
            nonce_added = self._nonces.check_and_add(
                validated["nonce"],
                now,
                # The signed request remains valid through timestamp + 300 s.
                # Keep the nonce one second beyond that boundary so pruning
                # cannot make the same request valid again.
                expires_at=validated["timestamp"] + MAX_CLOCK_SKEW_S + 1,
            )
        except ReplayCacheFull:
            return web.json_response({"error": "replay_cache_full"}, status=503)
        if not nonce_added:
            return web.json_response({"error": "replayed_nonce"}, status=401)
        expires = now + self._pc_ttl
        token = issue_token(
            self._signing_key,
            typ="pc",
            route_id=expected_route,
            iat=now,
            exp=expires,
            jti=secrets.token_urlsafe(18),
            device_id=validated["device_id"],
        )
        return web.json_response(
            {
                "route_id": expected_route,
                "pc_token": token,
                "pc_relay_url": self._ws_url(request, "/relay/pc"),
                "expires_at": expires,
            }
        )

    async def match(self, request: web.Request) -> web.Response:
        rejected = self._reject_tls(request)
        if rejected is not None:
            return rejected
        if self._killed:
            return web.json_response({"error": "relay_killed"}, status=503)
        peer = request.remote or "unknown"
        try:
            route_id, device_id = validate_match(await read_json(request))
        except BadRequest as exc:
            return web.json_response({"error": exc.code}, status=exc.status)
        if not self._rate_ok(
            [
                (f"match:{peer}", self._match_limit),
                (f"match_route:{route_id}", self._match_route_limit),
                ("match:global", self._global_limit),
            ],
            time.monotonic(),
        ):
            return web.json_response({"error": "rate_limited"}, status=429)
        async with self._lock:
            conn = self._routes.get(route_id)
            if conn is None or conn.ws.closed:
                if conn is not None:
                    self._routes.pop(route_id, None)
                return web.json_response({"error": "unknown_route"}, status=404)
        now = int(time.time())
        expires = now + self._session_ttl
        token = issue_token(
            self._signing_key,
            typ="relay",
            route_id=route_id,
            iat=now,
            exp=expires,
            jti=secrets.token_urlsafe(18),
            device_id=device_id,
        )
        return web.json_response(
            {
                "session_token": token,
                "relay_url": self._ws_url(request, "/relay/phone"),
                "expires_at": expires,
            }
        )

    def _authorize(
        self, token: str, expected_typ: str
    ) -> tuple[dict[str, Any] | None, str]:
        try:
            claims = verify_token(
                token,
                self._public_key,
                now=time.time(),
                expected_typ=expected_typ,
            )
        except TokenError as exc:
            return None, exc.code
        return claims, ""
