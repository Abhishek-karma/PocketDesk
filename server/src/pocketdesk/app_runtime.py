"""Wires configuration, TLS, pairing, transport and discovery together."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final

from aiohttp import web

from pocketdesk.auth.tls import (
    load_or_create,
    ssl_context,
)
from pocketdesk.auth.tokens import TokenRecord
from pocketdesk.config import save_settings
from pocketdesk.transport.discovery import Discovery
from pocketdesk.transport.ws_server import ClientInfo

LOGGER = logging.getLogger("pocketdesk.app")
# Only advertise features the current build can route. Files arrive
# in M5; system is conditional on the PC setting.
BASE_CAPS: tuple[str, ...] = ("mouse", "keyboard", "key_batch", "media", "files")
_UNSET: Final = object()


@dataclass(frozen=True)
class ServerSnapshot:
    paused: bool
    allow_system_actions: bool
    paired: tuple[TokenRecord, ...]
    connected: tuple[ClientInfo, ...]
    pairing_code: str = ""
    pending_pairings: tuple[object, ...] = ()


from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pocketdesk.auth.approval import PairingApprovals
    from pocketdesk.auth.audit import AuditLog
    from pocketdesk.auth.pairing import PairingManager
    from pocketdesk.auth.tls import TLSMaterial
    from pocketdesk.auth.tokens import TokenStore
    from pocketdesk.clock import Clock
    from pocketdesk.config import Settings
    from pocketdesk.identity import ServerIdentity
    from pocketdesk.input.base import Injectors
    from pocketdesk.screen.capture import ScreenSource
    from pocketdesk.transport.ws_server import WebSocketServer


class PocketDeskServerBase:
    settings: Settings
    allow_system_actions: bool
    paused: bool
    server_identity: ServerIdentity
    clock: Clock
    injectors: Injectors
    screen_source: ScreenSource | None
    received_dir: Path
    addresses: tuple[str, ...]
    tls: TLSMaterial | None
    tokens: TokenStore
    pairing: PairingManager
    approvals: PairingApprovals
    audit: AuditLog
    _pair_flow_id: str
    _qr_image: Path | None
    _qr_cleanup: threading.Timer | None
    _loop: asyncio.AbstractEventLoop | None
    _stop_event: asyncio.Event
    ws_server: WebSocketServer
    app: web.Application
    runner: web.AppRunner
    site: web.TCPSite | None
    discovery: Discovery | None
    port: int

    def show_qr(self) -> None: ...
    async def pause(self) -> None: ...
    async def resume(self) -> None: ...
    async def panic(self) -> None: ...
    def _clear_qr_image(self) -> None: ...
    def _schedule(self, coro: Coroutine[Any, Any, Any]) -> None: ...


_VALID_PERMISSIONS = frozenset(
    {
        "input.pointer",
        "input.keyboard",
        "input.media",
        "input.system",
        "clipboard.text",
        "screen.view",
        "files.upload",
        "audio.listen",
    }
)


class PocketDeskServerRuntime(PocketDeskServerBase):
    def show_pairing_code(self) -> str:
        """Create and show a fresh v2 pairing flow code for the PC UI."""
        if self._pair_flow_id:
            self.pairing.cancel_flow(self._pair_flow_id)
        flow_id, code = self.pairing.create_flow()
        self._pair_flow_id = flow_id
        return code

    def set_device_permission(
        self, device_id: str, permission: str, enabled: bool
    ) -> bool:
        """Change one per-device permission (PC UI only)."""
        if permission not in _VALID_PERMISSIONS:
            LOGGER.warning("ignored unknown permission toggle=%s", permission)
            return False
        record = self.tokens.devices.find(device_id)
        if record is None:
            return False
        permissions = set(record.permissions)
        if enabled:
            permissions.add(permission)
        else:
            permissions.discard(permission)
        updated = tuple(sorted(permissions))
        if updated == record.permissions:
            return True
        self.tokens.devices.set_permissions(record.device_id, updated)
        self.audit.record(
            "permission_changed",
            device_id=record.device_id,
            device=record.name,
            permissions=list(updated),
        )
        return True

    def rename_device(self, digest: str, name: str) -> bool:
        """Rename a paired device by device id or token hash (PC UI only)."""
        from pocketdesk.protocol.messages import clean_device_name

        try:
            cleaned = clean_device_name(name)
        except ValueError:
            return False
        record = self.tokens.devices.find(digest)
        if record is None:
            return False
        if not self.tokens.devices.rename(record.device_id, cleaned):
            return False
        self.ws_server._registry.rename_device(record.device_id, cleaned)
        self.audit.record(
            "device_renamed",
            device_id=record.device_id,
            device=cleaned,
        )
        return True

    def set_notifier(self, callback: Callable[[str], None]) -> None:
        self.ws_server.on_first_connection = callback

    def set_file_notifier(self, callback: Callable[[str, int], None]) -> None:
        self.ws_server.on_file_received = callback

    def set_pairing_notifier(self, callback: Callable[[str], None]) -> None:
        """Notify the PC when a new v2 pairing request needs Allow/Deny."""

        def notify(pending: object) -> None:
            callback(str(getattr(pending, "device", "")))

        self.approvals.on_request = notify

    def allow_pairing(self, request_id: str) -> bool:
        return self.approvals.respond(str(request_id), True)

    def deny_pairing(self, request_id: str) -> bool:
        return self.approvals.respond(str(request_id), False)

    async def pause(self) -> None:
        if self.paused:
            return
        self.paused = True
        self.ws_server.paused = True
        if self._pair_flow_id:
            self.pairing.cancel_flow(self._pair_flow_id)
            self._pair_flow_id = ""
        self._clear_qr_image()
        LOGGER.info("server paused")
        await self.ws_server.stop_audio(reason="paused", notify=True)
        await self.ws_server.disconnect_all(1001)

    async def resume(self) -> None:
        if not self.paused:
            return
        self.paused = False
        self.ws_server.paused = False
        LOGGER.info("server resumed")

    async def panic(self) -> None:
        LOGGER.warning("panic: disconnecting all clients and pausing")
        await self.pause()
        release = getattr(self.injectors.mouse, "release_all", None)
        if callable(release):
            try:
                release()
            except Exception:
                LOGGER.exception("panic release_all failed")

    async def set_allow_system_actions(self, enabled: bool) -> None:
        if enabled == self.allow_system_actions:
            return
        self.allow_system_actions = enabled
        self.settings = replace(self.settings, allow_system_actions=enabled)
        try:
            await asyncio.to_thread(save_settings, self.settings)
        except OSError:
            LOGGER.exception("could not save settings")
        await self.ws_server.set_capability("system", enabled)
        LOGGER.info("system actions %s", "enabled" if enabled else "disabled")

    def _schedule(self, coroutine: Coroutine[Any, Any, Any]) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            coroutine.close()
            return
        asyncio.run_coroutine_threadsafe(coroutine, loop)

    def request_pause(self) -> None:
        self._schedule(self.pause())

    def request_resume(self) -> None:
        self._schedule(self.resume())

    def request_panic(self) -> None:
        self._schedule(self.panic())

    def request_set_allow_system_actions(self, enabled: bool) -> None:
        self._schedule(self.set_allow_system_actions(enabled))

    def request_disconnect(self, digest: str) -> None:
        self._schedule(self.ws_server.disconnect_digest(digest))

    def request_revoke(self, digest: str) -> None:
        record = self.tokens.devices.find(digest)
        if self.tokens.revoke_hash(digest) and record is not None:
            self.audit.record("revoked", device_id=record.device_id, device=record.name)

    def request_revoke_all(self) -> None:
        count = len(self.tokens.devices.all())
        self.tokens.revoke_all()
        if count:
            self.audit.record("revoked_all", count=count)

    def request_stop(self) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(self._stop_event.set)
        else:
            self._stop_event.set()

    async def wait(self) -> None:
        await self._stop_event.wait()

    async def start(self) -> None:
        if not self.addresses:
            raise RuntimeError(
                "no private LAN interface available; refusing to start (SECURITY.md §6)"
            )
        if self.tls is None:
            self.tls = load_or_create(
                self.settings.config_dir, self.addresses, self.settings.server_name
            )
        self._loop = asyncio.get_running_loop()
        self.ws_server.attach_loop(self._loop)
        self._stop_event.clear()
        await self.runner.setup()
        self.site = web.TCPSite(
            self.runner,
            host=self.settings.bind_address,
            port=self.settings.port,
            ssl_context=ssl_context(self.tls),
        )
        await self.site.start()
        server = getattr(self.site, "_server", None)
        sockets = getattr(server, "sockets", None)
        if sockets:
            self.port = int(sockets[0].getsockname()[1])
        self.discovery = Discovery(self.settings.server_name, self.port, self.addresses)
        # zeroconf's synchronous API blocks the calling thread waiting for the
        # loop, so keep it off the asyncio loop.
        await asyncio.to_thread(self.discovery.start)
        LOGGER.info("server listening port=%d", self.port)
        self.show_qr()

    async def stop(self) -> None:
        self._clear_qr_image()
        if self.discovery is not None:
            await asyncio.to_thread(self.discovery.stop)
        await self.runner.cleanup()
        await self.ws_server.stop()
