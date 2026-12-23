"""Wires configuration, TLS, pairing, transport and discovery together."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final

from aiohttp import web

from pocketdesk.auth.devices import (
    TRUST_TRUSTED_ATTENDED,
    TRUST_TRUSTED_UNATTENDED,
)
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
BASE_CAPS: tuple[str, ...] = ("mouse", "keyboard", "media", "files")
_UNSET: Final = object()


@dataclass(frozen=True)
class ServerSnapshot:
    paused: bool
    allow_system_actions: bool
    paired: tuple[TokenRecord, ...]
    connected: tuple[ClientInfo, ...]
    pairing_code: str = ""
    approval_prompts: tuple[tuple[str, str], ...] = ()


def _default_web_dir() -> Path:
    """Resolve the bundled web client in both a source tree and PyInstaller."""
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled) / "web"
    return Path(__file__).parents[2] / "web"


from typing import TYPE_CHECKING

if TYPE_CHECKING:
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
    service_mode: bool
    agent_ipc_port: int
    relay_url: str
    agent_connected: bool
    agent_ipc_token: str | None
    server_identity: ServerIdentity
    clock: Clock
    injectors: Injectors
    screen_source: ScreenSource | None
    web_dir: Path
    received_dir: Path
    addresses: tuple[str, ...]
    tls: TLSMaterial | None
    tokens: TokenStore
    pairing: PairingManager
    audit: AuditLog
    _pair_flow_id: str
    on_approval_required: Callable[[str, str], None] | None
    _qr_image: Path | None
    _qr_cleanup: threading.Timer | None
    _relay_client: Any
    _agent_ipc: Any
    _loop: asyncio.AbstractEventLoop | None
    _stop_event: asyncio.Event
    ws_server: WebSocketServer
    app: web.Application
    runner: web.AppRunner
    site: web.TCPSite | None
    discovery: Discovery | None
    port: int
    _handle_approval_required: Callable[[str, str], None]

    def show_qr(self) -> None: ...
    async def pause(self) -> None: ...
    async def resume(self) -> None: ...
    async def panic(self) -> None: ...
    def _clear_qr_image(self) -> None: ...
    def _schedule(self, coro: Coroutine[Any, Any, Any]) -> None: ...


class PocketDeskServerRuntime(PocketDeskServerBase):
    def show_pairing_code(self) -> str:
        """Create and show a fresh v2 pairing flow code for the PC UI."""
        if self._pair_flow_id:
            self.pairing.cancel_flow(self._pair_flow_id)
        flow_id, code = self.pairing.create_flow("pair")
        self._pair_flow_id = flow_id
        return code

    def set_device_unattended(self, device_id: str, enabled: bool) -> bool:
        """Turn unattended access on or off for one device (PC UI only)."""
        record = self.tokens.devices.get(device_id)
        if record is None:
            return False
        if enabled:
            target = TRUST_TRUSTED_UNATTENDED
        elif record.trust == TRUST_TRUSTED_UNATTENDED:
            target = TRUST_TRUSTED_ATTENDED
        else:
            target = record.trust
        changed = self.tokens.devices.set_trust(device_id, target)
        updated = self.tokens.devices.get(device_id)
        if (
            changed
            and updated is not None
            and (
                updated.trust != record.trust
                or updated.permissions != record.permissions
            )
        ):
            self.audit.record(
                "unattended_changed",
                device_id=device_id,
                device=record.name,
                enabled=updated.trust == TRUST_TRUSTED_UNATTENDED,
            )
        return changed

    def set_device_permission(
        self, device_id: str, permission: str, enabled: bool
    ) -> bool:
        """Change one per-device permission (PC UI only)."""
        if permission == "unattended":
            return self.set_device_unattended(device_id, enabled)
        record = self.tokens.devices.get(device_id)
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
        self.tokens.devices.set_permissions(device_id, updated)
        self.audit.record(
            "permission_changed",
            device_id=device_id,
            device=record.name,
            permissions=list(updated),
        )
        return True

    def set_notifier(self, callback: Callable[[str], None]) -> None:
        self.ws_server.on_first_connection = callback

    def set_file_notifier(self, callback: Callable[[str, int], None]) -> None:
        self.ws_server.on_file_received = callback

    def set_approval_notifier(self, callback: Callable[[str, str], None]) -> None:
        self.on_approval_required = callback

    async def pause(self) -> None:
        if self.paused:
            return
        self.paused = True
        self.ws_server.paused = True
        LOGGER.info("server paused")
        await self.ws_server.disconnect_all(1001)

    async def resume(self) -> None:
        if not self.paused:
            return
        self.paused = False
        self.ws_server.paused = False
        LOGGER.info("server resumed")

    async def register_agent(self) -> None:
        """Mark an interactive agent as connected and enable desktop caps."""
        if self.agent_connected:
            return
        self.agent_connected = True
        self.ws_server._desktop_available = True
        # Rebuild caps for an available desktop.
        new_caps: list[str] = ["mouse", "keyboard", "media"]
        if self.ws_server.screen_source is not None:
            new_caps.append("screen")
        if self.allow_system_actions:
            new_caps.append("system")
        new_caps.append("files")
        seen: set[str] = set()
        deduped: list[str] = []
        for cap in new_caps:
            if cap not in seen:
                seen.add(cap)
                deduped.append(cap)
        self.ws_server._capabilities = deduped
        await self.ws_server.broadcast_caps()
        LOGGER.info("interactive agent connected")

    async def unregister_agent(self) -> None:
        """Handle agent loss: disable desktop caps and close sessions."""
        if not self.agent_connected and not self.service_mode:
            return
        self.agent_connected = False
        self.ws_server._desktop_available = False
        self.ws_server._capabilities = ["files"]
        await self.ws_server.broadcast_caps()
        await self.ws_server.disconnect_all(4401)
        LOGGER.warning("interactive agent lost; closed all sessions")

    async def panic(self) -> None:
        LOGGER.warning("panic: disconnecting all clients and pausing")
        await self.pause()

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
        self._agent_ipc: AgentIPCServer | None = None
        if self.service_mode and self.agent_ipc_port > 0:
            import os
            import secrets

            from pocketdesk.agent_ipc import agent_token_path

            token_path = agent_token_path(self.settings)
            if token_path.exists():
                self.agent_ipc_token = token_path.read_text(encoding="utf-8").strip()
            else:
                self.agent_ipc_token = secrets.token_urlsafe(32)
                self.settings.config_dir.mkdir(parents=True, exist_ok=True)
                token_path.write_text(self.agent_ipc_token, encoding="utf-8")
                try:
                    os.chmod(token_path, 0o600)
                except OSError:
                    pass
            from pocketdesk.agent_ipc import AgentIPCServer

            self._agent_ipc = AgentIPCServer(
                self, token=self.agent_ipc_token, port=self.agent_ipc_port
            )
            await self._agent_ipc.start()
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
        if self.relay_url:
            from pocketdesk.relay.client import RelayClient

            self._relay_client = RelayClient(self, self.relay_url)
            await self._relay_client.start()
            LOGGER.info("relay client started url=%s", self.relay_url)
        self.show_qr()

    async def stop(self) -> None:
        if self._agent_ipc is not None:
            await self._agent_ipc.stop()
            self._agent_ipc = None
        self._clear_qr_image()
        if self._relay_client is not None:
            await self._relay_client.stop()
            self._relay_client = None
        if self.discovery is not None:
            await asyncio.to_thread(self.discovery.stop)
        await self.runner.cleanup()
        await self.ws_server.stop()
