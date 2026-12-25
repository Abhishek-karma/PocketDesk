"""Wires configuration, TLS, pairing, transport and discovery together."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

from aiohttp import web

from pocketdesk.auth.audit import AuditLog
from pocketdesk.auth.pairing import PairingManager
from pocketdesk.auth.tls import (
    TLSMaterial,
    private_addresses,
)
from pocketdesk.auth.tokens import TokenRecord, TokenStore
from pocketdesk.clock import Clock, SystemClock
from pocketdesk.config import Settings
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


from .app_runtime import PocketDeskServerRuntime


class PocketDeskServer(PocketDeskServerRuntime):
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

        from pocketdesk.desktop import (
            DesktopKind,
            DesktopState,
            desktop_capabilities_available,
            detect_desktop_state,
        )
        from pocketdesk.secure_desktop import has_secure_desktop_access

        if self.service_mode:
            self.desktop_state = DesktopState(DesktopKind.NONE, "")
            self.secure_desktop_supported = False
        else:
            self.desktop_state = detect_desktop_state()
            self.secure_desktop_supported = has_secure_desktop_access()
        desktop_available = desktop_capabilities_available(
            self.desktop_state, self.secure_desktop_supported
        )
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
            desktop_available=desktop_available,
            desktop_state=self.desktop_state,
            secure_desktop_supported=self.secure_desktop_supported,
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
        stream = sys.stdout
        if stream is None:
            # Windowed builds have no console; the tray/GUI shows the QR.
            return
        text = qr_ascii(url)
        encoding = getattr(stream, "encoding", None) or "utf-8"
        try:
            text.encode(encoding)
        except (LookupError, UnicodeEncodeError):
            text = qr_ascii(url, ascii_only=True)
        try:
            print(f"\n{url}\n", file=stream, flush=True)
            print(text, file=stream, flush=True)
        except (OSError, UnicodeEncodeError):
            LOGGER.debug("console QR output unavailable", exc_info=True)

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
