"""Wires configuration, TLS, pairing, transport and discovery together."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final, cast

from aiohttp import web

from pocketdesk.auth.pairing import PairingManager
from pocketdesk.auth.tls import load_or_create, private_addresses, ssl_context
from pocketdesk.auth.tokens import TokenStore
from pocketdesk.clock import Clock, SystemClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.input.factory import build_injectors
from pocketdesk.network import pick_qr_address
from pocketdesk.screen.capture import ScreenSource, build_screen_source
from pocketdesk.transport.discovery import Discovery
from pocketdesk.transport.http_server import HttpContext, create_app
from pocketdesk.transport.ws_server import WebSocketServer
from pocketdesk.ui.qr import qr_ascii, qr_png

LOGGER = logging.getLogger("pocketdesk.app")
# Only advertise features the current build can route. Media/system arrive in
# M4, gamepad and files in M5.
BASE_CAPS: tuple[str, ...] = ("mouse", "keyboard")
_UNSET: Final = object()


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
    ) -> None:
        self.settings = settings
        self.clock: Clock = clock or SystemClock()
        self.injectors = injectors if injectors is not None else build_injectors()
        self.screen_source: ScreenSource | None
        if screen_source is _UNSET:
            self.screen_source = build_screen_source()
        else:
            self.screen_source = cast(ScreenSource | None, screen_source)
        self.web_dir = web_dir or Path(__file__).parents[2] / "web"
        self.addresses = private_addresses()
        self.tls = load_or_create(
            settings.config_dir, self.addresses, settings.server_name
        )
        self.tokens = TokenStore(settings.config_dir / "tokens.json", self.clock)
        self.pairing = PairingManager(settings, self.clock)

        # Media/system caps are added in M4 when those injectors are real.
        caps = list(BASE_CAPS)
        if self.screen_source is not None:
            caps.append("screen")
        self.ws_server = WebSocketServer(
            settings,
            self.tokens,
            self.clock,
            self.injectors,
            tuple(caps),
            screen_source=self.screen_source,
            hello_timeout=hello_timeout,
            idle_timeout=idle_timeout,
        )
        self.app = create_app(
            HttpContext(self.pairing, self.tokens, self.ws_server, self.web_dir)
        )
        # Access logs would contain the QR landing URL with the pairing code.
        self.runner = web.AppRunner(self.app, access_log=None)
        self.site: web.TCPSite | None = None
        self.discovery: Discovery | None = None
        self.port = settings.port

    def _qr_address(self) -> str:
        return pick_qr_address(self.addresses)

    def qr_url(self) -> str:
        return self.pairing.qr_url(self._qr_address(), self.port, self.tls.fingerprint)

    def show_qr(self) -> None:
        """Print the QR and URL; also write a PNG for the tray window."""
        url = self.qr_url()
        print(f"\n{url}\n")
        print(qr_ascii(url))
        image = qr_png(url, self.settings.config_dir / "pairing-qr.png")
        LOGGER.info("pairing QR written to %s", image.name)

    async def start(self) -> None:
        if not self.addresses:
            raise RuntimeError(
                "no private LAN interface available; refusing to start (SECURITY.md §6)"
            )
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
        self.discovery.start()
        LOGGER.info("server listening port=%d", self.port)
        self.show_qr()

    async def stop(self) -> None:
        if self.discovery is not None:
            self.discovery.stop()
        await self.runner.cleanup()
