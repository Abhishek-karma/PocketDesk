"""mDNS advertisement of the LAN server."""

from __future__ import annotations

import ipaddress
import logging
import socket

from zeroconf import Error as ZeroconfError
from zeroconf import ServiceInfo, Zeroconf

LOGGER = logging.getLogger("pocketdesk.transport.discovery")
SERVICE_TYPE = "_pocketdesk._tcp.local."


class Discovery:
    """Advertise ``_pocketdesk._tcp`` with name, version and port only."""

    def __init__(self, server_name: str, port: int, addresses: tuple[str, ...]) -> None:
        self.server_name = server_name
        self.port = port
        self.addresses = addresses
        self._zeroconf: Zeroconf | None = None

    def start(self) -> None:
        packed: list[bytes] = []
        for value in self.addresses:
            address = ipaddress.ip_address(value)
            if address.version == 4:
                packed.append(socket.inet_aton(str(address)))
        if not packed:
            LOGGER.warning("mdns skipped: no IPv4 LAN address")
            return
        info = ServiceInfo(
            SERVICE_TYPE,
            f"{self.server_name}.{SERVICE_TYPE}",
            addresses=packed,
            port=self.port,
            properties={"name": self.server_name, "v": "1", "port": str(self.port)},
        )
        try:
            self._zeroconf = Zeroconf()
            self._zeroconf.register_service(info)
        except (OSError, ZeroconfError) as exc:
            # mDNS is optional; never prevent the TLS server from starting.
            LOGGER.warning("mdns unavailable: %s", type(exc).__name__)
            self._zeroconf = None

    def stop(self) -> None:
        if self._zeroconf is not None:
            self._zeroconf.close()
            self._zeroconf = None
