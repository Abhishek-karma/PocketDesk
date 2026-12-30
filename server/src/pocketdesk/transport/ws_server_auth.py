"""Split part of WebSocketServer (v2 handshake and LAN pairing)."""

from __future__ import annotations

from .ws_server_common import *
from .ws_server_common import (
    _V2_IDLE_TIMEOUT_S,
)
from .ws_server_core import WebSocketServerProtocol

_MAX_USED_NONCES = 10_000


class WebSocketServerAuth(WebSocketServerProtocol):
    async def _pair_request(self, session: Session, message: PairRequest) -> None:
        """Handle v2 `pair_request` over the end-to-end channel."""
        ws = session.ws
        if self.paused:
            await ws.send_str(
                encode_message(error("not_available", "server is paused"))
            )
            await self._close(ws, 1001)
            return
        if self.pairing is None:
            await ws.send_str(
                encode_message(error("not_available", "pairing unavailable"))
            )
            return
        if message.alg != "ed25519":
            await ws.send_str(
                encode_message(error("bad_message", "unsupported key algorithm"))
            )
            return
        try:
            from pocketdesk.identity import ServerIdentity

            ServerIdentity.public_from_b64(message.device_key)
        except Exception:  # noqa: BLE001
            await ws.send_str(
                encode_message(error("bad_message", "invalid device key"))
            )
            return
        try:
            self.pairing.consume_pair(message.code, session.peer)
        except PairingError as exc:
            await ws.send_str(encode_message(error(exc.code, exc.msg)))
            if exc.close:
                await self._close(ws, 4413)
            return
        # Never issue a v2 device record without an explicit PC Allow.
        approved = await self.approvals.request(message.device, session.peer)
        if not approved:
            await ws.send_str(
                encode_message(error("pairing_denied", "pairing denied on PC"))
            )
            self._audit(
                "pairing_denied",
                device=message.device,
                transport="lan",
            )
            return
        record = await asyncio.to_thread(
            self.tokens.devices.issue_device,
            message.device,
            message.device_key,
        )
        self._audit(
            "pairing",
            device_id=record.device_id,
            device=record.name,
            trust=record.trust,
            transport="lan",
        )
        await ws.send_str(
            encode_message(
                PairOk(
                    device_id=record.device_id,
                    server_identity=(
                        self.server_identity.fingerprint
                        if self.server_identity is not None
                        else ""
                    ),
                    trust=record.trust,
                    permissions=list(record.permissions),
                )
            )
        )

    async def _hello_v2(self, session: Session, hello: HelloV2) -> str | None:
        import secrets

        ws = session.ws
        if self.paused:
            await ws.send_str(
                encode_message(error("not_available", "server is paused"))
            )
            await self._close(ws, 1001)
            return None
        if hello.v != 2:
            await ws.send_str(
                encode_message(error("unsupported", "unsupported version"))
            )
            await self._close(ws, 4402)
            return None
        if (
            not session.challenge_nonce
            or not secrets.compare_digest(hello.nonce, session.challenge_nonce)
            or hello.nonce in self._used_nonces
        ):
            await ws.send_str(
                encode_message(error("auth_failed", "invalid or replayed nonce"))
            )
            await self._close(ws, 4401)
            return None
        if hello.timestamp is not None:
            import time

            if abs(time.time() - float(hello.timestamp)) > 300:
                # A clock error is not a revoked/unknown device. Use its own
                # error and close code so the client keeps its credentials.
                await ws.send_str(encode_message(error("clock_skew", "clock skew")))
                await self._close(ws, 4407)
                return None

        record = None
        legacy = False
        if hello.token is not None:
            rec, _ = await asyncio.to_thread(self.tokens.authenticate, hello.token)
            if rec is not None:
                record = (
                    self.tokens.devices.get(rec.device_id)
                    if hasattr(self.tokens, "devices")
                    else None
                )
                legacy = True
        if record is None:
            record = await asyncio.to_thread(self.tokens.devices.get, hello.device_id)

        if (record is None or record.public_key is None) and not (
            legacy and record is not None
        ):
            await ws.send_str(encode_message(error("auth_failed", "unknown device")))
            await self._close(ws, 4401)
            return None
        # No downgrade: a device with a key cannot authenticate with a legacy token.
        if legacy and record is not None and record.public_key is not None:
            await ws.send_str(encode_message(error("forbidden", "device key required")))
            await self._close(ws, 4403)
            return None

        if hello.resume_session:
            drop_entry = self._recent_drops.get(hello.resume_session)
            if isinstance(drop_entry, tuple):
                dropped_device, dropped_at = drop_entry
            else:
                dropped_device, dropped_at = "", drop_entry or 0.0
            if (
                drop_entry is None
                or self.clock.now() - dropped_at > 120
                or (dropped_device and dropped_device != record.device_id)
            ):
                await ws.send_str(
                    encode_message(error("auth_failed", "resume expired"))
                )
                await self._close(ws, 4401)
                return None
            self._recent_drops.pop(hello.resume_session, None)

        if record.public_key is not None:
            from pocketdesk.identity import verify_signature

            server_fp = (
                self.server_identity.fingerprint
                if self.server_identity is not None
                else ""
            )
            data = f"{hello.device_id}:{hello.nonce}:{server_fp}".encode()
            if not verify_signature(record.public_key, data, hello.signature):
                await ws.send_str(encode_message(error("auth_failed", "bad signature")))
                await self._close(ws, 4401)
                return None

        if len(self._used_nonces) >= _MAX_USED_NONCES:
            self._used_nonces.clear()
        self._used_nonces.add(hello.nonce)
        session.challenge_nonce = ""
        permissions = LEGACY_PERMISSIONS if legacy else record.permissions
        await ws.send_str(
            encode_message(
                HelloOk(
                    v=2,
                    server=self.settings.server_name,
                    os=current_os(),
                    caps=list(self._capabilities),
                    server_key=(
                        base64.b64encode(self.server_identity.public_bytes).decode(
                            "ascii"
                        )
                        if self.server_identity is not None
                        else None
                    ),
                    fingerprint=(
                        self.server_identity.fingerprint
                        if self.server_identity is not None
                        else None
                    ),
                    permissions=list(permissions),
                )
            )
        )
        session.device_id = record.device_id
        session.permissions = frozenset(permissions)
        now = self.clock.now()
        session.session_id = secrets.token_hex(16)
        session.granted_at = now
        session.idle_timeout_s = _V2_IDLE_TIMEOUT_S
        digest = record.token_hash or record.device_id
        self._registry.register(session, record.name, digest)
        self._arbiter.register(session)
        self._audit(
            "session_start",
            device_id=record.device_id,
            device=record.name,
            transport="lan",
        )
        LOGGER.info("client connected (v2) device=%s ip=%s", record.name, session.peer)
        return digest

    async def _hello(self, session: Session, hello: Hello) -> str | None:
        ws = session.ws
        if self.paused:
            await ws.send_str(
                encode_message(error("not_available", "server is paused"))
            )
            await self._close(ws, 1001)
            return None
        if hello.v != PROTOCOL_VERSION:
            await ws.send_str(
                encode_message(error("unsupported", "unsupported version"))
            )
            await self._close(ws, 4402)
            return None
        record, first_use = await asyncio.to_thread(
            self.tokens.authenticate, hello.token
        )
        if record is None:
            await ws.send_str(encode_message(error("auth_failed", "invalid token")))
            await self._close(ws, 4401)
            return None
        device_record = (
            await asyncio.to_thread(self.tokens.devices.get, record.device_id)
            if record.device_id and hasattr(self.tokens, "devices")
            else None
        )
        if device_record is not None and device_record.public_key is not None:
            await ws.send_str(encode_message(error("forbidden", "device key required")))
            await self._close(ws, 4403)
            return None
        await ws.send_str(
            encode_message(
                HelloOk(
                    v=PROTOCOL_VERSION,
                    server=self.settings.server_name,
                    os=current_os(),
                    caps=list(self._capabilities),
                    server_key=(
                        base64.b64encode(self.server_identity.public_bytes).decode(
                            "ascii"
                        )
                        if self.server_identity is not None
                        else None
                    ),
                    fingerprint=(
                        self.server_identity.fingerprint
                        if self.server_identity is not None
                        else None
                    ),
                )
            )
        )
        session.device_id = record.device_id
        session.permissions = frozenset(record.permissions)
        session.idle_timeout_s = self.idle_timeout
        self._registry.register(session, record.device, record.hash)
        self._arbiter.register(session)
        self._audit(
            "session_start",
            device_id=record.device_id,
            device=record.device,
            transport="lan",
        )
        LOGGER.info("client connected device=%s ip=%s", record.device, session.peer)
        if first_use and self.on_first_connection is not None:
            try:
                self.on_first_connection(record.device)
            except Exception:
                LOGGER.debug("first-connection notifier failed", exc_info=True)
        return record.hash
