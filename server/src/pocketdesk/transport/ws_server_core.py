"""Split part of WebSocketServer (behaviour-preserving)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Protocol

from pocketdesk.transport.session import SessionRegistry

if TYPE_CHECKING:
    from pathlib import Path

    from pocketdesk.audio.base import AudioBackend
    from pocketdesk.auth.approval import PairingApprovals
    from pocketdesk.auth.audit import AuditLog
    from pocketdesk.auth.pairing import PairingManager
    from pocketdesk.auth.tokens import TokenStore
    from pocketdesk.config import Settings
    from pocketdesk.input.base import Injectors
    from pocketdesk.screen.capture import ScreenSource

from .ws_server_common import *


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
    server_identity: Any
    pairing: Any
    approvals: Any
    audit: Any
    paused: Any
    on_first_connection: Any
    _registry: SessionRegistry
    _arbiter: Any
    _loop: asyncio.AbstractEventLoop | None
    _screen: Any
    _audio: Any
    _transfer_service: Any
    _transfer_reaper: Any
    _files: Any
    _input: Any
    _clipboard_watcher: Any

    capabilities: Any
    single_controller: Any
    _apply_policy_change: Any
    _arm_idle: Any
    _audit: Any
    _cancel_handle: Any
    _close: Any
    _control_request: Any
    _dispatch: Any
    _hello: Any
    _hello_v2: Any
    _is_input_message: Any
    _notify_file: Any
    _on_file_saved: Any
    _on_policy_change: Any
    _on_revoke: Any
    _pair_request: Any
    _reap_transfers_loop: Any
    _required_permission: Any
    _session_permissions: Any
    _set_presenting: Any
    _set_streaming: Any
    broadcast_caps: Any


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
        server_identity: ServerIdentity | None = None,
        pairing: PairingManager | None = None,
        audit: AuditLog | None = None,
        approvals: PairingApprovals | None = None,
        audio_backend: AudioBackend | None = None,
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
        self._recent_drops: dict[str, tuple[str, float]] = {}
        self.server_identity = server_identity
        self.pairing = pairing
        if approvals is None:
            from pocketdesk.auth.approval import PairingApprovals

            approvals = PairingApprovals(clock=clock.now)
        self.approvals = approvals
        self.audit = audit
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
        from pocketdesk.audio.streamer import AudioStreamHandler

        self._audio = AudioStreamHandler(settings, audio_backend)
        self._transfer_service = FileTransferService(
            settings, self.received_dir, device_saved=tokens.devices
        )
        self._transfer_reaper: asyncio.Task[None] | None = None
        self._files = FileHandler(self._notify_file, self._on_file_saved)
        from pocketdesk.transport.clipboard_watcher import ClipboardWatcher

        self._clipboard_watcher = ClipboardWatcher(
            backend=lambda: self.injectors.clipboard,
            sessions=self._registry.sessions,
            capabilities=lambda: self.capabilities,
            permissions=self._session_permissions,
        )
        self._input = InputHandler(
            injectors,
            lambda: self.capabilities,
            self._screen,
            self._set_presenting,
            on_clipboard_written=self._clipboard_watcher.note_written,
        )
        tokens.revoke_hook = self._on_revoke
        tokens.devices.policy_hook = self._on_policy_change

    @property
    def capabilities(self) -> tuple[str, ...]:
        return tuple(self._capabilities)

    @property
    def single_controller(self) -> bool:
        return self._single_controller

    @single_controller.setter
    def single_controller(self, value: bool) -> None:
        self._single_controller = bool(value)
        arbiter = getattr(self, "_arbiter", None)
        if arbiter is not None:
            arbiter.single_controller = bool(value)

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        if self._transfer_reaper is None or self._transfer_reaper.done():
            self._transfer_reaper = loop.create_task(self._reap_transfers_loop())
        self._clipboard_watcher.start(loop)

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
            await self._audio.stop_all(notify=False)
            await self._clipboard_watcher.stop()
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

    async def stop_audio(self, *, reason: str = "stopped", notify: bool = True) -> None:
        """Stop the active system-audio stream (pause/panic/stop-all)."""
        await self._audio.stop_all(notify=notify, reason=reason)

    async def disconnect_all(self, code: int = 1001) -> None:
        sockets = self._registry.sockets()
        if sockets:
            await asyncio.gather(
                *(self._close(ws, code) for ws in sockets),
                return_exceptions=True,
            )

    async def disconnect_digest(self, digest: str, code: int = 1001) -> None:
        sockets = self._registry.sockets_for(digest)
        if sockets:
            await asyncio.gather(
                *(self._close(ws, code) for ws in sockets),
                return_exceptions=True,
            )

    async def disconnect_device(self, device_id: str, code: int = 4401) -> None:
        sockets = self._registry.sockets_for_device(device_id)
        if sockets:
            await asyncio.gather(
                *(self._close(ws, code) for ws in sockets),
                return_exceptions=True,
            )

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
        """(Re)start the session idle timer."""
        self._cancel_handle(session.idle_handle)
        session.idle_handle = None
        if session.idle_timeout_s <= 0:
            return
        loop = asyncio.get_running_loop()
        session.idle_handle = loop.call_later(
            session.idle_timeout_s,
            lambda: asyncio.create_task(self._close(session.ws, 4000)),
        )

    def _on_policy_change(self, device_id: str) -> None:
        """Apply trust/permission changes to live sessions on the event loop."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(self._apply_policy_change(device_id))
            )
        except RuntimeError:
            LOGGER.debug("event loop closed before policy change ran")

    async def _apply_policy_change(self, device_id: str) -> None:
        record = self.tokens.devices.get(device_id)
        if record is None:
            return
        permissions = frozenset(record.permissions)
        for session in self._registry.sessions():
            if session.device_id != device_id or not session.authenticated:
                continue
            previous = session.permissions or frozenset()
            removed = previous - permissions
            session.permissions = permissions
            if session.session_id and not session.ws.closed:
                payload = list(record.permissions)
                try:
                    await session.ws.send_str(
                        encode_message(
                            Permissions(permissions=payload, session=session.session_id)
                        )
                    )
                except Exception:
                    LOGGER.debug("policy push failed", exc_info=True)
            if "screen.view" not in permissions:
                await self._screen.stop(session)
            if "audio.listen" not in permissions:
                await self._audio.stop(session, notify=True, reason="permission")
            if "files.upload" not in permissions:
                await self._files.cancel_all(session)
            if "clipboard.text" not in permissions:
                session.clipboard_watch = False
            if "input.pointer" in removed:
                session.moves.flush()
                for button in list(session.held_buttons):
                    try:
                        self.injectors.mouse.up(button)
                    except Exception:
                        LOGGER.exception("mouse release failed")
                session.held_buttons.clear()
                if session.screen.held_pointer is not None:
                    button = session.screen.held_pointer
                    session.screen.held_pointer = None
                    try:
                        self.injectors.mouse.up(button)
                    except Exception:
                        LOGGER.exception("pointer release failed")
            if "input.keyboard" in removed:
                for key in list(session.held_keys):
                    try:
                        self.injectors.keyboard.key(key, "up")
                    except Exception:
                        LOGGER.exception("key release failed")
                session.held_keys.clear()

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

    def _notify_file(self, name: str, size: int) -> None:
        if self.on_file_received is not None:
            try:
                self.on_file_received(name, size)
            except Exception:
                LOGGER.debug("file notification failed", exc_info=True)

    def _on_revoke(self, digest: str) -> None:
        """Close live sockets whose token was revoked (SECURITY.md §5)."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        def close() -> None:
            for ws in self._registry.sockets_for(digest):
                asyncio.create_task(self._close(ws, 4401))

        try:
            loop.call_soon_threadsafe(close)
        except RuntimeError:
            LOGGER.debug("event loop closed before revoke ran")
