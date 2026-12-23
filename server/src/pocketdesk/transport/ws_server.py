"""Single-port WSS handler: auth gate, keepalive, frame limits and routing."""

from __future__ import annotations

import asyncio
import base64
import logging
import platform
from collections.abc import Callable
from contextvars import ContextVar, Token
from typing import TYPE_CHECKING, Literal

from aiohttp import WSMsgType, web
from pydantic import BaseModel

from pocketdesk.auth.devices import (
    LEGACY_PERMISSIONS,
    TRUST_ATTENDED_ONLY,
    TRUST_TRUSTED_ATTENDED,
    TRUST_TRUSTED_UNATTENDED,
)
from pocketdesk.auth.pairing import PairingError
from pocketdesk.auth.tokens import TokenStore
from pocketdesk.clock import Clock
from pocketdesk.desktop import active_desktop_available
from pocketdesk.files.transfer import FileTransferService
from pocketdesk.identity import ServerIdentity
from pocketdesk.input.coalesce import MoveAccumulator
from pocketdesk.network import is_lan_address
from pocketdesk.protocol.client_messages import ApproveRequest, HelloV2, PairRequest
from pocketdesk.protocol.codec import (
    FILE_CHUNK,
    MAX_BINARY_FRAME,
    MAX_CREDIT_BINARY_FRAME,
    SCREEN_FRAME,
)
from pocketdesk.protocol.messages import (
    PROTOCOL_VERSION,
    Caps,
    ControlRequest,
    FileBegin,
    FileCancel,
    FileCreditRequest,
    FileEnd,
    Hello,
    HelloOk,
    Move,
    Ping,
    ProtocolError,
    ScreenAck,
    ScreenStart,
    ScreenStop,
    ScreenUpdate,
    encode_message,
    error,
    parse_client_message,
)
from pocketdesk.protocol.server_messages import (
    Challenge,
    ControlDenied,
    ControlGranted,
    PairOk,
    Permissions,
    SessionApproved,
    TrustChanged,
)
from pocketdesk.transport.file_handler import FileHandler
from pocketdesk.transport.input_arbiter import InputArbiter
from pocketdesk.transport.input_handler import InputHandler
from pocketdesk.transport.rate_limit import RateLimiter
from pocketdesk.transport.screen_handler import (
    ScreenHandler,
    screen_send_buffer_size,
)
from pocketdesk.transport.session import (
    ClientInfo,
    FileState,
    Session,
    SessionRegistry,
)

if TYPE_CHECKING:
    from pathlib import Path

    from pocketdesk.auth.audit import AuditLog
    from pocketdesk.auth.pairing import PairingManager
    from pocketdesk.config import Settings
    from pocketdesk.input.base import Injectors
    from pocketdesk.screen.capture import ScreenSource

LOGGER = logging.getLogger("pocketdesk.transport.ws")

# Exact idle-activity list from docs/PROTOCOL-V2.md §4.1.1. Ping/pong,
# screen_ack, server pushes and rejected messages are not in this set.
_IDLE_ACTIVITY = frozenset(
    {
        "move",
        "click",
        "down",
        "up",
        "scroll",
        "zoom",
        "tap_abs",
        "pointer_abs",
        "text",
        "key",
        "hotkey",
        "media",
        "present",
        "system",
        "screen_start",
        "screen_update",
        "screen_stop",
        "file_begin",
        "file_end",
        "file_cancel",
        "control_request",
    }
)
# Idle timeout for attended v2 sessions (docs/PROTOCOL-V2.md §4.1.1).
_ATTENDED_IDLE_TIMEOUT_S = 900.0

_TRANSPORT_PROFILE: ContextVar[str | None] = ContextVar(
    "pocketdesk_transport_profile", default=None
)


def set_transport_profile(profile: str | None) -> Token[str | None]:
    """Set the transport profile for the current connection (relay listener)."""
    return _TRANSPORT_PROFILE.set(profile)


def reset_transport_profile(token: Token[str | None]) -> None:
    _TRANSPORT_PROFILE.reset(token)


__all__ = [
    "ClientInfo",
    "WebSocketServer",
    "is_private_ip",
    "reset_transport_profile",
    "screen_send_buffer_size",
    "set_transport_profile",
]

# Transport guard: bounded memory per frame. The protocol limits (64 KiB text,
# header + 65,536 B file chunk, 512 KiB screen JPEG) are enforced by the
# application and close with 4409. Frames above this guard are rejected by
# aiohttp with 1009 rather than buffered forever.
WS_MAX_MESSAGE_BYTES = 1 << 20


def is_private_ip(value: str | None) -> bool:
    """Allow only LAN/loopback source addresses (SECURITY.md §6)."""
    return is_lan_address(value)


def current_os() -> Literal["windows", "macos", "linux"]:
    name = platform.system()
    if name == "Windows":
        return "windows"
    if name == "Darwin":
        return "macos"
    return "linux"


class WebSocketServer:
    """Handles one WSS connection at a time through :meth:`handle`."""

    def __init__(
        self,
        settings: Settings,
        tokens: TokenStore,
        clock: Clock,
        injectors: Injectors,
        capabilities: tuple[str, ...],
        screen_source: ScreenSource | None = None,
        received_dir: Path | None = None,
        hello_timeout: float = 5.0,
        idle_timeout: float = 15.0,
        single_controller: bool = False,
        desktop_available: bool | None = None,
        server_identity: ServerIdentity | None = None,
        pairing: PairingManager | None = None,
        relay_route_id: Callable[[], str] | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        self.settings = settings
        self.tokens = tokens
        self.clock = clock
        self.injectors = injectors
        self._capabilities = list(capabilities)
        self.screen_source = screen_source
        self.received_dir = received_dir
        self.on_file_received: Callable[[str, int], None] | None = None
        self.hello_timeout = hello_timeout
        self.idle_timeout = idle_timeout
        self._single_controller = bool(single_controller)
        self._used_nonces: set[str] = set()
        self._recent_drops: dict[str, float] = {}
        if desktop_available is None:
            self._desktop_available = active_desktop_available()
        else:
            self._desktop_available = bool(desktop_available)
        self.server_identity = server_identity
        self.pairing = pairing
        self.relay_route_id = relay_route_id
        self.audit = audit
        self.on_approval_required: Callable[[str, str], None] | None = None
        self.paused = False
        self.on_first_connection: Callable[[str], None] | None = None
        self._registry = SessionRegistry(clock)
        self._arbiter = InputArbiter(
            injectors, single_controller=self._single_controller
        )
        self._loop: asyncio.AbstractEventLoop | None = None
        self._screen = ScreenHandler(
            settings, screen_source, injectors.mouse, self._set_streaming
        )
        self._transfer_service = FileTransferService(
            settings, self.received_dir, device_saved=tokens.devices
        )
        self._transfer_reaper: asyncio.Task[None] | None = None
        self._files = FileHandler(self._notify_file, self._on_file_saved)
        self._input = InputHandler(
            injectors,
            lambda: self.capabilities,
            self._screen,
            self._set_presenting,
        )
        tokens.revoke_hook = self._on_revoke
        tokens.devices.unattended_off_hook = self._on_unattended_off
        tokens.devices.policy_hook = self._on_policy_change

    @property
    def capabilities(self) -> tuple[str, ...]:
        return tuple(self._capabilities)

    def _transport_profile(self) -> str:
        return _TRANSPORT_PROFILE.get() or self.settings.transport_profile

    @property
    def single_controller(self) -> bool:
        return self._single_controller

    @single_controller.setter
    def single_controller(self, value: bool) -> None:
        self._single_controller = bool(value)
        arbiter = getattr(self, "_arbiter", None)
        if arbiter is not None:
            arbiter.single_controller = bool(value)

    @property
    def desktop_available(self) -> bool:
        return self._desktop_available

    async def refresh_desktop(self) -> bool:
        """Recompute desktop availability and broadcast caps if it changed."""
        available = active_desktop_available()
        if available == self._desktop_available:
            return self._desktop_available
        self._desktop_available = available
        new_caps: list[str] = []
        if available:
            new_caps.extend(["mouse", "keyboard", "media"])
            if self.screen_source is not None:
                new_caps.append("screen")
            if self.settings.allow_system_actions:
                new_caps.append("system")
        new_caps.append("files")
        seen: set[str] = set()
        deduped: list[str] = []
        for cap in new_caps:
            if cap not in seen:
                seen.add(cap)
                deduped.append(cap)
        new_caps = deduped
        if new_caps != self._capabilities:
            self._capabilities = new_caps
            await self.broadcast_caps()
        return self._desktop_available

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        if self._transfer_reaper is None or self._transfer_reaper.done():
            self._transfer_reaper = loop.create_task(self._reap_transfers_loop())

    async def _reap_transfers_loop(self) -> None:
        interval = min(
            30.0,
            max(0.1, self.settings.file_transfer_idle_timeout_s / 2.0),
        )
        try:
            while True:
                await asyncio.sleep(interval)
                await asyncio.to_thread(self._transfer_service.reap_expired)
        except asyncio.CancelledError:
            return

    async def stop(self) -> None:
        """Stop background transfer work and remove partial uploads."""
        reaper = self._transfer_reaper
        self._transfer_reaper = None
        try:
            if reaper is not None:
                reaper.cancel()
                try:
                    await reaper
                except asyncio.CancelledError:
                    pass
        finally:
            await asyncio.to_thread(self._transfer_service.cleanup_all)

    async def set_capability(self, name: str, enabled: bool) -> None:
        """Add/remove a capability and push the new set to connected clients."""
        changed = False
        if enabled and name not in self._capabilities:
            self._capabilities.append(name)
            changed = True
        elif not enabled and name in self._capabilities:
            self._capabilities.remove(name)
            changed = True
        if changed:
            await self.broadcast_caps()

    async def broadcast_caps(self) -> None:
        payload = encode_message(Caps(caps=list(self._capabilities)))
        for ws in self._registry.sockets():
            if ws.closed:
                continue
            try:
                await ws.send_str(payload)
            except Exception:
                LOGGER.debug("caps broadcast failed", exc_info=True)

    async def disconnect_all(self, code: int = 1001) -> None:
        for ws in self._registry.sockets():
            await self._close(ws, code)

    async def disconnect_digest(self, digest: str, code: int = 1001) -> None:
        for ws in self._registry.sockets_for(digest):
            await self._close(ws, code)

    async def disconnect_device(self, device_id: str, code: int = 4401) -> None:
        for ws in self._registry.sockets_for_device(device_id):
            await self._close(ws, code)

    def client_snapshot(self) -> tuple[ClientInfo, ...]:
        return self._registry.client_snapshot()

    async def _close(self, ws: web.WebSocketResponse, code: int) -> None:
        if not ws.closed:
            await ws.close(code=code)

    @staticmethod
    def _cancel_handle(handle: object | None) -> None:
        cancel = getattr(handle, "cancel", None)
        if callable(cancel):
            cancel()

    def _arm_idle(self, session: Session) -> None:
        """(Re)start the session idle timer; pending sessions have none yet."""
        self._cancel_handle(session.idle_handle)
        session.idle_handle = None
        if session.pending_approval or session.idle_timeout_s <= 0:
            return
        loop = asyncio.get_running_loop()
        session.idle_handle = loop.call_later(
            session.idle_timeout_s,
            lambda: asyncio.create_task(self._close(session.ws, 4000)),
        )

    def _arm_expiry(self, session: Session) -> None:
        """Start the absolute session expiry timer when one applies."""
        self._cancel_handle(session.expiry_handle)
        session.expiry_handle = None
        if session.expires_at <= 0:
            return
        loop = asyncio.get_running_loop()
        delay = max(0.0, session.expires_at - self.clock.now())
        session.expiry_handle = loop.call_later(
            delay,
            lambda: asyncio.create_task(self._expire_session(session)),
        )

    async def _expire_session(self, session: Session) -> None:
        if session.ws.closed:
            return
        try:
            await session.ws.send_str(
                encode_message(error("session_expired", "session expired"))
            )
            await self._close(session.ws, 4401)
        except (ConnectionError, RuntimeError):
            return

    def _on_unattended_off(self, device_id: str) -> None:
        """Close live sessions at once when unattended is turned off."""
        loop = self._loop
        if loop is None:
            return

        def close() -> None:
            for ws in self._registry.sockets_for_device(device_id):
                asyncio.create_task(self._close(ws, 4401))

        loop.call_soon_threadsafe(close)

    def _on_policy_change(self, device_id: str) -> None:
        """Apply trust/permission changes to live sessions on the event loop."""
        loop = self._loop
        if loop is None:
            return
        loop.call_soon_threadsafe(
            lambda: asyncio.create_task(self._apply_policy_change(device_id))
        )

    async def _apply_policy_change(self, device_id: str) -> None:
        record = self.tokens.devices.get(device_id)
        if record is None:
            return
        permissions = frozenset(record.permissions)
        for session in self._registry.sessions():
            if session.device_id != device_id or not session.authenticated:
                continue
            if session.unattended and (
                record.trust != TRUST_TRUSTED_UNATTENDED
                or "unattended" not in permissions
            ):
                await self._close(session.ws, 4401)
                continue
            session.permissions = permissions
            if session.session_id and not session.ws.closed:
                payload = list(record.permissions)
                try:
                    await session.ws.send_str(
                        encode_message(
                            Permissions(permissions=payload, session=session.session_id)
                        )
                    )
                    await session.ws.send_str(
                        encode_message(
                            TrustChanged(trust=record.trust, permissions=payload)
                        )
                    )
                except Exception:
                    LOGGER.debug("policy push failed", exc_info=True)
            if "screen.view" not in permissions:
                await self._screen.stop(session)
            if "files.upload" not in permissions:
                await self._files.cancel_all(session)
            if not {
                "input.pointer",
                "input.keyboard",
                "input.media",
                "input.system",
            }.issubset(permissions):
                await self._input.cleanup(session)

    def _set_streaming(self, session: Session, value: bool) -> None:
        self._registry.set_streaming(session, value)

    def _set_presenting(self, session: Session, value: bool) -> None:
        self._registry.set_presenting(session, value)

    def _audit(self, event: str, **fields: object) -> None:
        if self.audit is not None:
            self.audit.record(event, **fields)

    def _on_file_saved(self, session: Session, name: str, size: int) -> None:
        self._audit(
            "file_saved",
            device_id=session.device_id,
            device=session.device,
            file=name,
            size=size,
        )

    def pending_approvals(self) -> tuple[tuple[str, str], ...]:
        """Return ``(device, code)`` for live pending sessions (PC UI use)."""
        if self.pairing is None:
            return ()
        results: list[tuple[str, str]] = []
        for session in self._registry.sessions():
            if not session.pending_approval or not session.approval_flow:
                continue
            code = self.pairing.flow_code(session.approval_flow)
            if code is not None:
                results.append((session.device, code))
        return tuple(results)

    def _notify_file(self, name: str, size: int) -> None:
        if self.on_file_received is not None:
            try:
                self.on_file_received(name, size)
            except Exception:
                LOGGER.debug("file notification failed", exc_info=True)

    def _on_revoke(self, digest: str) -> None:
        """Close live sockets whose token was revoked (SECURITY.md §5)."""
        loop = self._loop
        if loop is None:
            return

        def close() -> None:
            for ws in self._registry.sockets_for(digest):
                asyncio.create_task(self._close(ws, 4401))

        loop.call_soon_threadsafe(close)

    async def handle(self, request: web.Request) -> web.StreamResponse:
        peer = request.remote or ""
        if not is_private_ip(peer):
            LOGGER.warning("refused_foreign_ip ip=%s", peer)
            return web.json_response(
                encode_message(error("forbidden", "connection refused")), status=403
            )
        if self.paused:
            return web.json_response(
                encode_message(error("not_available", "server is paused")), status=503
            )

        ws = web.WebSocketResponse(max_msg_size=WS_MAX_MESSAGE_BYTES, compress=False)
        await ws.prepare(request)
        loop = asyncio.get_running_loop()
        self._loop = loop
        session = Session(
            ws=ws,
            peer=peer,
            clock=self.clock,
            moves=MoveAccumulator(self.injectors.mouse.move),
            limiter=RateLimiter(self.clock),
            files=FileState(self._transfer_service),
        )

        hello_handle = loop.call_later(
            self.hello_timeout,
            lambda: asyncio.create_task(self._close(ws, 4401)),
        )
        import secrets

        await ws.send_str(
            encode_message(
                Challenge(
                    nonce=secrets.token_urlsafe(32),
                    server=self.settings.server_name,
                    identity=(
                        self.server_identity.fingerprint
                        if self.server_identity is not None
                        else None
                    ),
                )
            )
        )
        idle_handle = loop.call_later(
            self.idle_timeout,
            lambda: asyncio.create_task(self._close(ws, 4000)),
        )
        # idle_handle is the pre-auth traffic guard; session timers live on
        # the Session object after authentication.

        try:
            async for msg in ws:
                if msg.type is WSMsgType.TEXT:
                    try:
                        text_bytes = len(msg.data.encode("utf-8"))
                    except UnicodeEncodeError:
                        await ws.send_str(
                            encode_message(error("bad_message", "invalid UTF-8"))
                        )
                        continue
                    if text_bytes > 65_536:
                        await self._close(ws, 4409)
                        break
                    try:
                        parsed = parse_client_message(msg.data)
                    except ProtocolError as exc:
                        if session.authenticated:
                            await ws.send_str(encode_message(error(exc.code, exc.msg)))
                        continue

                    if not session.authenticated:
                        digest = None
                        if isinstance(parsed, Hello):
                            digest = await self._hello(session, parsed)
                        elif isinstance(parsed, HelloV2):
                            digest = await self._hello_v2(session, parsed)
                        elif isinstance(parsed, PairRequest):
                            await self._pair_request(session, parsed)
                        if digest is not None:
                            session.authenticated = True
                            hello_handle.cancel()
                            idle_handle.cancel()
                            self._registry.connect(digest, ws)
                            if not session.pending_approval:
                                self._arm_idle(session)
                            self._arm_expiry(session)
                            if self.paused:
                                await self._close(ws, 1001)
                                break
                        continue

                    if session.expires_at > 0 and self.clock.now() > session.expires_at:
                        await ws.send_str(
                            encode_message(error("session_expired", "session expired"))
                        )
                        await self._close(ws, 4401)
                        break
                    message_type = str(getattr(parsed, "t", ""))
                    decision = session.limiter.check(message_type)
                    if decision.close:
                        if decision.emit_error:
                            await ws.send_str(
                                encode_message(
                                    error("rate_limited", "too many messages")
                                )
                            )
                        await self._close(ws, 4413)
                        break
                    if not decision.allowed:
                        if decision.emit_error:
                            await ws.send_str(
                                encode_message(
                                    error("rate_limited", "too many messages")
                                )
                            )
                        continue
                    before_activity = session.last_activity
                    try:
                        await self._dispatch(session, parsed)
                        if (
                            session.last_activity > before_activity
                            and not session.pending_approval
                        ):
                            self._arm_idle(session)
                    except Exception:
                        LOGGER.exception("input injection failed")
                        if not ws.closed:
                            await ws.send_str(
                                encode_message(
                                    error("internal", "input injection failed")
                                )
                            )

                elif msg.type is WSMsgType.BINARY:
                    if not session.authenticated:
                        continue
                    frame_type = msg.data[0] if msg.data else None
                    max_frame = (
                        MAX_CREDIT_BINARY_FRAME
                        if frame_type == FILE_CHUNK
                        and self._files.is_credit_chunk(session, msg.data)
                        else MAX_BINARY_FRAME
                    )
                    if len(msg.data) > max_frame:
                        await self._close(ws, 4409)
                        break
                    if frame_type == SCREEN_FRAME:
                        await ws.send_str(
                            encode_message(
                                error(
                                    "bad_message",
                                    "screen frames are server-to-client",
                                )
                            )
                        )
                    elif frame_type == FILE_CHUNK:
                        if session.pending_approval:
                            await ws.send_str(
                                encode_message(
                                    error("not_approved", "session is pending approval")
                                )
                            )
                            continue
                        if "files.upload" not in self._session_permissions(session):
                            await ws.send_str(
                                encode_message(error("forbidden", "permission denied"))
                            )
                            continue
                        accepted = await self._files.handle_chunk(session, msg.data)
                        if accepted:
                            self._registry.touch(session)
                            self._arm_idle(session)
                    else:
                        await ws.send_str(
                            encode_message(error("bad_message", "unknown binary type"))
                        )

                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE, WSMsgType.CLOSED):
                    break
        finally:
            hello_handle.cancel()
            idle_handle.cancel()
            self._cancel_handle(session.idle_handle)
            self._cancel_handle(session.expiry_handle)
            self._cancel_handle(session.approval_handle)
            self._arbiter.unregister(session)
            if session.session_id:
                self._recent_drops[session.session_id] = self.clock.now()
            self._registry.remove(session)
            await self._screen.cleanup(session)
            await self._files.cleanup(session)
            await self._input.cleanup(session)
            if session.approval_flow and self.pairing is not None:
                self.pairing.cancel_flow(session.approval_flow)
            if session.authenticated:
                self._audit(
                    "session_end",
                    device_id=session.device_id,
                    device=session.device,
                )
            self._arbiter.release(session)

        return ws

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

    async def _dispatch(self, session: Session, message: BaseModel) -> None:
        if isinstance(message, PairRequest):
            await session.ws.send_str(
                encode_message(error("bad_message", "already authenticated"))
            )
            return
        if isinstance(message, ApproveRequest):
            if not session.pending_approval:
                await session.ws.send_str(
                    encode_message(error("bad_message", "not pending"))
                )
                return
            if self.pairing is None or not session.approval_flow:
                await session.ws.send_str(
                    encode_message(error("not_available", "pairing unavailable"))
                )
                return
            internet = self._transport_profile() == "internet"
            route_id = ""
            if internet and self.relay_route_id is not None:
                route_id = self.relay_route_id() or ""
            try:
                self.pairing.consume_approval(
                    message.code,
                    session.approval_flow,
                    "" if internet else session.peer,
                    route_id=route_id,
                    device_id=session.device_id,
                    relay=internet,
                )
            except PairingError as exc:
                await session.ws.send_str(encode_message(error(exc.code, exc.msg)))
                if exc.close:
                    await self._close(session.ws, 4413)
                return
            session.approval_flow = ""
            if session.approval_handle is not None:
                cancel = getattr(session.approval_handle, "cancel", None)
                if callable(cancel):
                    cancel()
                session.approval_handle = None
            session.pending_approval = False
            self._audit(
                "approval_granted",
                device_id=session.device_id,
                device=session.device,
            )
            # Idle time starts when the session becomes active.
            self._registry.touch(session)
            await session.ws.send_str(
                encode_message(
                    SessionApproved(session=session.digest or session.device)
                )
            )
            return
        if session.pending_approval and not isinstance(message, Ping):
            await session.ws.send_str(
                encode_message(error("not_approved", "session is pending approval"))
            )
            return
        if isinstance(message, ControlRequest):
            await self._control_request(session)
            return
        if not self._desktop_available and self._is_desktop_message(message):
            await session.ws.send_str(
                encode_message(error("not_available", "no active desktop"))
            )
            return
        # Enforce per-device permissions before any feature handling.
        required = self._required_permission(message, bool(session.session_id))
        if required is not None:
            current = self._session_permissions(session)
            if required not in current:
                await session.ws.send_str(
                    encode_message(error("forbidden", "permission denied"))
                )
                return
        # Single-controller gate for input messages (flag on only).
        if (
            self.single_controller
            and not session.is_controller
            and self._is_input_message(message)
        ):
            await session.ws.send_str(
                encode_message(error("controller_busy", "another session owns input"))
            )
            return
        if getattr(message, "t", "") in _IDLE_ACTIVITY:
            self._registry.touch(session)
        if not isinstance(message, Move):
            session.moves.flush()
        if isinstance(message, ScreenStart):
            await self._screen.start(session, message)
        elif isinstance(message, ScreenUpdate):
            await self._screen.update(session, message)
        elif isinstance(message, ScreenStop):
            await self._screen.stop(session)
        elif isinstance(message, ScreenAck):
            self._screen.ack(session, message.seq)
        elif isinstance(message, FileBegin):
            if (
                self._transport_profile() == "internet"
                and message.size > self.settings.relay_session_max_bytes
            ):
                # Keep the relay session cap as an early rejection boundary.
                await session.ws.send_str(
                    encode_message(
                        error(
                            "too_large",
                            "file exceeds the relay session limit",
                            message.id,
                        )
                    )
                )
            else:
                await self._files.begin(session, message)
        elif isinstance(message, FileCreditRequest):
            if session.pending_approval:
                await session.ws.send_str(
                    encode_message(error("not_approved", "session is pending approval"))
                )
            elif "files.upload" not in self._session_permissions(session):
                await session.ws.send_str(
                    encode_message(error("forbidden", "permission denied"))
                )
            else:
                await self._files.request_credit(session, message)
        elif isinstance(message, FileEnd):
            await self._files.end(session, message)
        elif isinstance(message, FileCancel):
            await self._files.cancel(session, message)
        else:
            await self._input.dispatch(session, message)

    async def _control_request(self, session: Session) -> None:
        ws = session.ws
        granted, holder = self._arbiter.request_control(session)
        if granted:
            session.is_controller = True
            await ws.send_str(
                encode_message(ControlGranted(session=session.digest or session.device))
            )
        else:
            await ws.send_str(
                encode_message(
                    ControlDenied(code="controller_busy", holder=holder or "")
                )
            )

    def _session_permissions(self, session: Session) -> frozenset[str]:
        record = None
        if session.device_id:
            record = self.tokens.devices.get(session.device_id)
        if record is None and session.digest:
            record = self.tokens.devices.get_by_token_hash(session.digest)
        if record is not None:
            return frozenset(record.permissions)
        if session.permissions is not None:
            return session.permissions
        return frozenset()

    @staticmethod
    def _is_input_message(message: BaseModel) -> bool:
        from pocketdesk.protocol.messages import (
            Click,
            Down,
            Hotkey,
            Key,
            Media,
            Move,
            PointerAbs,
            Present,
            Scroll,
            System,
            TapAbs,
            Text,
            Up,
            Zoom,
        )

        return isinstance(
            message,
            (
                Move,
                Click,
                Down,
                Up,
                Scroll,
                Zoom,
                TapAbs,
                PointerAbs,
                Text,
                Key,
                Hotkey,
                Media,
                Present,
                System,
            ),
        )

    @staticmethod
    def _is_desktop_message(message: BaseModel) -> bool:
        from pocketdesk.protocol.messages import (
            Click,
            Down,
            Hotkey,
            Key,
            Media,
            Move,
            PointerAbs,
            Present,
            ScreenAck,
            ScreenStart,
            ScreenStop,
            ScreenUpdate,
            Scroll,
            System,
            TapAbs,
            Text,
            Up,
            Zoom,
        )

        return isinstance(
            message,
            (
                Move,
                Click,
                Down,
                Up,
                Scroll,
                Zoom,
                TapAbs,
                PointerAbs,
                Text,
                Key,
                Hotkey,
                Media,
                Present,
                System,
                ScreenStart,
                ScreenUpdate,
                ScreenStop,
                ScreenAck,
            ),
        )

    @staticmethod
    def _required_permission(message: BaseModel, v2: bool = False) -> str | None:
        from pocketdesk.protocol.messages import (
            Click,
            Down,
            FileBegin,
            FileCancel,
            FileCreditRequest,
            FileEnd,
            Hotkey,
            Key,
            Media,
            Move,
            PointerAbs,
            Present,
            ScreenAck,
            ScreenStart,
            ScreenStop,
            ScreenUpdate,
            Scroll,
            System,
            TapAbs,
            Text,
            Up,
            Zoom,
        )

        if isinstance(
            message, (Move, Click, Down, Up, Scroll, Zoom, TapAbs, PointerAbs)
        ):
            return "input.pointer"
        if isinstance(message, (Text, Key, Hotkey)):
            return "input.keyboard"
        if isinstance(message, (Media, Present)):
            return "input.media"
        if isinstance(message, System):
            # v1 keeps the server-capability rule; v2 adds the per-device
            # ``input.system`` permission.
            return "input.system" if v2 else None
        if isinstance(message, (ScreenStart, ScreenUpdate, ScreenStop, ScreenAck)):
            return "screen.view"
        if isinstance(message, (FileBegin, FileCreditRequest, FileEnd, FileCancel)):
            return "files.upload"
        # Binary file chunks are handled separately; permission checked at begin.
        return None
