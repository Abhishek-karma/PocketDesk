"""Wires configuration, TLS, pairing, transport and discovery together."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import tempfile
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final, cast

from aiohttp import web

from pocketdesk.auth.audit import AuditLog
from pocketdesk.auth.devices import (
    TRUST_TRUSTED_ATTENDED,
    TRUST_TRUSTED_UNATTENDED,
)
from pocketdesk.auth.pairing import PairingManager
from pocketdesk.auth.tls import (
    TLSMaterial,
    load_or_create,
    private_addresses,
    ssl_context,
)
from pocketdesk.auth.tokens import TokenRecord, TokenStore
from pocketdesk.clock import Clock, SystemClock
from pocketdesk.config import Settings, save_settings
from pocketdesk.files.transfer import default_received_dir
from pocketdesk.fs_security import restrict_file
from pocketdesk.input.base import Injectors
from pocketdesk.input.factory import build_injectors
from pocketdesk.network import pick_qr_address
from pocketdesk.screen.capture import ScreenSource, build_screen_source
from pocketdesk.transport.discovery import Discovery
from pocketdesk.transport.http_server import HttpContext, create_app
from pocketdesk.transport.ws_server import ClientInfo, WebSocketServer
from pocketdesk.ui.qr import qr_ascii, qr_png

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


class PocketDeskServer:
    """Owns all server-side state for one process."""

    def __init__(
        self,
        settings: Settings,
        clock: Clock | None = None,
        injectors: Injectors | None = None,
        web_dir: Path | None = None,
        hello_timeout: float = 5.0,
        idle_timeout: float = 15.0,
        screen_source: ScreenSource | None | object = _UNSET,
        received_dir: Path | None = None,
        service_mode: bool = False,
        agent_ipc_port: int = 0,
        relay_url: str = "",
    ) -> None:
        self.settings = settings
        self.allow_system_actions = settings.allow_system_actions
        self.paused = False
        self.service_mode = bool(service_mode)
        self.agent_ipc_port = int(agent_ipc_port)
        self.relay_url = relay_url or getattr(settings, "relay_url", "")
        self.agent_connected = False
        self.agent_session = None
        self.agent_ipc_token: str | None = None
        from pocketdesk.identity import ServerIdentity

        self.server_identity = ServerIdentity.load_or_create(
            settings.config_dir / "server_identity.key"
        )
        self.clock: Clock = clock or SystemClock()
        if injectors is not None:
            self.injectors = injectors
        elif self.service_mode:
            from pocketdesk.agent_proxy import make_remote_injectors

            self.injectors = make_remote_injectors(self)
        else:
            self.injectors = build_injectors()
        self.screen_source: ScreenSource | None
        if screen_source is _UNSET:
            if self.service_mode:
                from pocketdesk.agent_proxy import RemoteScreenSource

                self.screen_source = RemoteScreenSource(self)
            else:
                self.screen_source = build_screen_source()
        else:
            self.screen_source = cast(ScreenSource | None, screen_source)
        self.web_dir = web_dir or _default_web_dir()
        self.received_dir = received_dir or default_received_dir()
        self.addresses = private_addresses()
        # TLS material is created in start() only after the network
        # precondition passes, so a refused start leaves no stray key/cert.
        self.tls: TLSMaterial | None = None
        self.tokens = TokenStore(settings.config_dir / "tokens.json", self.clock)
        self.pairing = PairingManager(settings, self.clock)
        self.audit = AuditLog(settings.config_dir / "audit.log", self.clock)
        self._pair_flow_id = ""
        self.on_approval_required: Callable[[str, str], None] | None = None
        self._qr_image: Path | None = None
        self._qr_cleanup: threading.Timer | None = None

        from pocketdesk.desktop import active_desktop_available

        desktop_available = (not self.service_mode) and active_desktop_available()
        caps: list[str] = []
        if desktop_available:
            caps.extend(BASE_CAPS)
            if self.screen_source is not None:
                caps.append("screen")
            if self.allow_system_actions:
                caps.append("system")
        caps.append("files")
        # De-duplicate while preserving order.
        seen: set[str] = set()
        deduped: list[str] = []
        for cap in caps:
            if cap not in seen:
                seen.add(cap)
                deduped.append(cap)
        caps = deduped
        self._relay_client: Any = None
        self.ws_server = WebSocketServer(
            settings,
            self.tokens,
            self.clock,
            self.injectors,
            tuple(caps),
            screen_source=self.screen_source,
            received_dir=self.received_dir,
            hello_timeout=hello_timeout,
            idle_timeout=idle_timeout,
            single_controller=settings.single_controller,
            desktop_available=not self.service_mode,
            server_identity=self.server_identity,
            pairing=self.pairing,
            relay_route_id=lambda: (
                self._relay_client.route_id if self._relay_client is not None else ""
            ),
            audit=self.audit,
        )
        self.ws_server.on_approval_required = self._handle_approval_required
        self.app = create_app(
            HttpContext(
                self.pairing,
                self.tokens,
                self.ws_server,
                self.web_dir,
                is_paused=lambda: self.paused,
                server_identity=self.server_identity,
                relay_url=self.relay_url,
                relay_route_id=lambda: (
                    self._relay_client.route_id
                    if self._relay_client is not None
                    else ""
                ),
                audit=self.audit,
            )
        )
        # Access logs would contain the QR landing URL with the pairing code.
        self.runner = web.AppRunner(self.app, access_log=None)
        self.site: web.TCPSite | None = None
        self.discovery: Discovery | None = None
        self.port = settings.port
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event = asyncio.Event()

    def _qr_address(self) -> str:
        return pick_qr_address(self.addresses)

    def qr_url(self) -> str:
        if self.tls is None:
            raise RuntimeError("TLS material is not initialized")
        return self.pairing.qr_url(self._qr_address(), self.port, self.tls.fingerprint)

    def show_qr(self) -> None:
        """Print the pairing URL and QR to the console (never persisted)."""
        url = self.qr_url()
        print(f"\n{url}\n")
        print(qr_ascii(url))

    def _clear_qr_image(self) -> None:
        timer = self._qr_cleanup
        self._qr_cleanup = None
        if timer is not None:
            timer.cancel()
        image = self._qr_image
        self._qr_image = None
        if image is not None:
            try:
                image.unlink(missing_ok=True)
            except OSError:
                LOGGER.debug("could not remove the QR image", exc_info=True)

    def display_qr(self) -> None:
        """Show the QR in the console and open it for the tray action.

        The PNG lives in the per-user temp directory only while the pairing
        code is valid, then is deleted (SECURITY.md §1).
        """
        self.show_qr()
        if sys.platform != "win32" or not hasattr(os, "startfile"):
            return
        image = Path(tempfile.gettempdir()) / "PocketDesk" / f"qr-{os.getpid()}.png"
        try:
            qr_png(self.qr_url(), image)
            restrict_file(image)
        except OSError:
            LOGGER.warning("could not write the pairing QR image", exc_info=True)
            return
        self._clear_qr_image()
        self._qr_image = image
        timer = threading.Timer(
            self.settings.pairing_code_ttl_s + 5, self._clear_qr_image
        )
        timer.daemon = True
        self._qr_cleanup = timer
        timer.start()
        try:
            os.startfile(image)
        except OSError:
            LOGGER.debug("could not open the QR image", exc_info=True)

    def _handle_approval_required(self, device: str, code: str) -> None:
        if self.on_approval_required is not None:
            try:
                self.on_approval_required(device, code)
            except Exception:
                LOGGER.debug("approval notifier failed", exc_info=True)

    def snapshot(self) -> ServerSnapshot:
        code = ""
        if self._pair_flow_id:
            code = self.pairing.flow_code(self._pair_flow_id) or ""
        return ServerSnapshot(
            paused=self.paused,
            allow_system_actions=self.allow_system_actions,
            paired=self.tokens.all(),
            connected=self.ws_server.client_snapshot(),
            pairing_code=code,
            approval_prompts=self.ws_server.pending_approvals(),
        )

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
