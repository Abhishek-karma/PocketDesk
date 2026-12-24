"""Split part of WebSocketServer (behaviour-preserving)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Protocol

from pocketdesk.desktop import (
    DesktopKind,
    DesktopState,
    desktop_capabilities_available,
)
from pocketdesk.transport.session import SessionRegistry

if TYPE_CHECKING:
    from pathlib import Path

    from pocketdesk.auth.audit import AuditLog
    from pocketdesk.auth.pairing import PairingManager
    from pocketdesk.auth.tokens import TokenStore
    from pocketdesk.config import Settings
    from pocketdesk.input.base import Injectors
    from pocketdesk.screen.capture import ScreenSource

from .ws_server_common import *
from .ws_server_common import (
    _TRANSPORT_PROFILE,
)


class WebSocketServerProtocol(Protocol):
    settings: Settings
    tokens: TokenStore
    clock: Any
    injectors: Any
    _capabilities: Any
    screen_source: Any
    received_dir: Any
    on_file_received: Any
    hello_timeout: Any
    idle_timeout: Any
    _single_controller: Any
    _used_nonces: Any
    _recent_drops: Any
    _desktop_available: Any
    _desktop_state: DesktopState
    _secure_supported: bool
    server_identity: Any
    pairing: Any
    relay_route_id: Any
    audit: Any
    on_approval_required: Any
    paused: Any
    on_first_connection: Any
    _registry: SessionRegistry
    _arbiter: Any
    _loop: asyncio.AbstractEventLoop | None
    _screen: Any
    _transfer_service: Any
    _transfer_reaper: Any
    _files: Any
    _input: Any

    def _transport_profile(self) -> str: ...

    capabilities: Any
    single_controller: Any
    _apply_policy_change: Any
    _arm_expiry: Any
    _arm_idle: Any
    _audit: Any
    _cancel_handle: Any
    _close: Any
    _control_request: Any
    _dispatch: Any
    _expire_session: Any
    _hello: Any
    _hello_v2: Any
    _is_desktop_message: Any
    _is_input_message: Any
    _notify_file: Any
    _on_file_saved: Any
    _on_policy_change: Any
    _on_revoke: Any
    _on_unattended_off: Any
    _pair_request: Any
    _reap_transfers_loop: Any
    _required_permission: Any
    _session_permissions: Any
    _set_presenting: Any
    _set_streaming: Any
    broadcast_caps: Any
    set_desktop_state: Any
    release_input_all: Any


class WebSocketServerCore(WebSocketServerProtocol):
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
        desktop_state: DesktopState | None = None,
        secure_desktop_supported: bool = False,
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
        if desktop_state is None:
            if desktop_available is None:
                available = active_desktop_available()
                desktop_state = DesktopState(
                    DesktopKind.ACTIVE if available else DesktopKind.NONE,
                    "Default" if available else "",
                )
            else:
                desktop_state = DesktopState(
                    DesktopKind.ACTIVE if desktop_available else DesktopKind.NONE,
                    "Default" if desktop_available else "",
                )
        self._desktop_state = desktop_state
        self._secure_supported = bool(secure_desktop_supported)
        if desktop_available is None:
            self._desktop_available = desktop_capabilities_available(
                self._desktop_state, self._secure_supported
            )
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
