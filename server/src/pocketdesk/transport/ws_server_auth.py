"""Split part of WebSocketServer (behaviour-preserving)."""

from __future__ import annotations

from .ws_server_common import *
from .ws_server_common import (
    _ATTENDED_IDLE_TIMEOUT_S,
)
from .ws_server_core import WebSocketServerProtocol


class WebSocketServerAuth(WebSocketServerProtocol):
    async def _pair_request(self, session: Session, message: PairRequest) -> None:
        """Handle v2 `pair_request` over the end-to-end channel (R7)."""
        ws = session.ws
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
        internet = self._transport_profile() == "internet"
        route_id = ""
        if internet and self.relay_route_id is not None:
            route_id = self.relay_route_id() or ""
        try:
            self.pairing.consume_pair(
                message.code,
                "" if internet else session.peer,
                route_id=route_id,
                relay=internet,
            )
        except PairingError as exc:
            await ws.send_str(encode_message(error(exc.code, exc.msg)))
            if exc.close:
                await self._close(ws, 4413)
            return
        trust = TRUST_TRUSTED_ATTENDED if message.remember else TRUST_ATTENDED_ONLY
        record = await asyncio.to_thread(
            self.tokens.devices.issue_device,
            message.device,
            message.device_key,
            trust=trust,
        )
        self._audit(
            "pairing",
            device_id=record.device_id,
            device=record.name,
            trust=record.trust,
            transport=self._transport_profile(),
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
        ws = session.ws
        if hello.v != 2:
            await ws.send_str(
                encode_message(error("unsupported", "unsupported version"))
            )
            await self._close(ws, 4402)
            return None
        if hello.resume_session:
            dropped = self._recent_drops.get(hello.resume_session)
            if dropped is None or self.clock.now() - dropped > 120:
                await ws.send_str(
                    encode_message(error("auth_failed", "resume expired"))
                )
                await self._close(ws, 4401)
                return None
        if hello.nonce in self._used_nonces:
            await ws.send_str(encode_message(error("auth_failed", "replayed nonce")))
            await self._close(ws, 4401)
            return None
        if hello.timestamp is not None:
            import time

            if abs(time.time() - float(hello.timestamp)) > 300:
                await ws.send_str(
                    encode_message(error("auth_failed", "timestamp skew"))
                )
                await self._close(ws, 4401)
                return None

        record = None
        legacy = False
        if hello.token is not None and self._transport_profile() == "internet":
            await ws.send_str(
                encode_message(error("forbidden", "legacy not allowed on internet"))
            )
            await self._close(ws, 4403)
            return None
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
        # Internet profiles reject legacy tokens.
        if legacy and self._transport_profile() == "internet":
            await ws.send_str(
                encode_message(error("forbidden", "legacy not allowed on internet"))
            )
            await self._close(ws, 4403)
            return None
        # No downgrade: a device with a key cannot authenticate with a legacy token.
        if legacy and record is not None and record.public_key is not None:
            await ws.send_str(encode_message(error("forbidden", "device key required")))
            await self._close(ws, 4403)
            return None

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

        self._used_nonces.add(hello.nonce)
        permissions = LEGACY_PERMISSIONS if legacy else record.permissions
        internet = self._transport_profile() == "internet"
        unattended = (
            not legacy
            and record.trust == TRUST_TRUSTED_UNATTENDED
            and "unattended" in record.permissions
        )
        if unattended:
            pending = False
        elif record.trust == TRUST_TRUSTED_UNATTENDED:
            # Unattended trust without the permission needs approval again.
            pending = True
        else:
            pending = record.trust == TRUST_ATTENDED_ONLY or (
                record.trust == TRUST_TRUSTED_ATTENDED and internet
            )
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
                    pending=True if pending else None,
                    permissions=list(permissions),
                )
            )
        )
        session.device_id = record.device_id
        session.permissions = frozenset(permissions)
        session.unattended = unattended
        session.pending_approval = pending
        import secrets

        now = self.clock.now()
        session.session_id = secrets.token_hex(16)
        session.granted_at = now
        if session.unattended:
            # Unattended limits cannot be disabled (ADR-0005).
            session.expires_at = now + float(self.settings.unattended_session_max_s)
            session.idle_timeout_s = float(self.settings.unattended_idle_timeout_s)
        else:
            session.expires_at = 0.0
            session.idle_timeout_s = _ATTENDED_IDLE_TIMEOUT_S
        digest = record.token_hash or record.device_id
        self._registry.register(session, record.name, digest)
        self._arbiter.register(session)
        self._audit(
            "session_start",
            device_id=record.device_id,
            device=record.name,
            transport=self._transport_profile(),
            pending=session.pending_approval,
            unattended=session.unattended,
        )
        if session.pending_approval:
            if self.pairing is not None:
                flow_id, code = self.pairing.create_flow(
                    "approve", device_id=record.device_id
                )
                session.approval_flow = flow_id
                self._audit(
                    "approval_requested",
                    device_id=record.device_id,
                    device=record.name,
                )
                if self.on_approval_required is not None:
                    try:
                        self.on_approval_required(record.name, code)
                    except Exception:
                        LOGGER.debug("approval notifier failed", exc_info=True)
            loop = asyncio.get_event_loop()
            session.approval_handle = loop.call_later(
                float(self.settings.pairing_code_ttl_s),
                lambda: asyncio.create_task(self._close(ws, 4401)),
            )
        LOGGER.info("client connected (v2) device=%s ip=%s", record.name, session.peer)
        return digest

    async def _hello(self, session: Session, hello: Hello) -> str | None:
        ws = session.ws
        if self._transport_profile() == "internet":
            await ws.send_str(
                encode_message(error("forbidden", "v1 not allowed on internet"))
            )
            await self._close(ws, 4403)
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
