"""LAN address policy: which peers we accept and which addresses we advertise.

The single source of truth for SECURITY.md §6. ``is_lan_address`` is used by
both the HTTP middleware and the WebSocket handler; ``lan_addresses`` feeds the
certificate SAN list and mDNS.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable

import ifaddr

_RFC1918 = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_ALLOWED_V4 = (
    *_RFC1918,
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
)
_ALLOWED_V6 = (
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("::1/128"),
)


def _parse(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse a possibly scoped IPv6 literal, folding IPv4-mapped addresses."""
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def is_lan_address(value: str | None) -> bool:
    """Return True only for the private ranges listed in SECURITY.md §6."""
    if not value:
        return False
    address = _parse(value)
    if address is None:
        return False
    if address.version == 4:
        return any(address in network for network in _ALLOWED_V4)
    return any(address in network for network in _ALLOWED_V6)


VIRTUAL_ADAPTER_HINTS = (
    "vpn",
    "anyconnect",
    "virtual",
    "hyper-v",
    "vethernet",
    "vmware",
    "virtualbox",
    "tap-",
    "wintun",
    "wireguard",
    "tailscale",
    "zerotier",
    "bluetooth",
)


def is_virtual_adapter(name: str) -> bool:
    """Return True when the adapter name looks like a VPN or virtual adapter."""
    lowered = name.lower()
    return any(hint in lowered for hint in VIRTUAL_ADAPTER_HINTS)


def adapter_sort_key(name: str, ip: str) -> tuple[bool, bool, int]:
    """Sort key: real adapters and 192.168.x.x addresses come first."""
    return (
        is_virtual_adapter(name),
        not ip.startswith("192.168."),
        int(ipaddress.ip_address(ip)),
    )


def lan_addresses() -> tuple[str, ...]:
    """Return non-loopback LAN addresses of this machine in a stable order."""
    found: dict[str, str] = {}
    for adapter in ifaddr.get_adapters():
        name = getattr(adapter, "nice_name", "") or getattr(adapter, "name", "")
        for entry in adapter.ips:
            raw = entry.ip[0] if isinstance(entry.ip, tuple) else entry.ip
            address = _parse(raw)
            if address is None or address.is_loopback:
                continue
            if is_lan_address(str(address)):
                found.setdefault(str(address), name)
    ordered = sorted(found.items(), key=lambda item: adapter_sort_key(item[1], item[0]))
    return tuple(value for value, _ in ordered)


def pick_qr_address(addresses: Iterable[str]) -> str:
    """Choose one address a phone on the LAN can reach for the QR URL.

    Prefer RFC 1918 IPv4, then IPv6 ULA. Link-local and loopback are not useful
    in a QR URL, so fall back to loopback only for the on-PC web client.
    """
    parsed = [(value, ipaddress.ip_address(value)) for value in addresses]
    rfc1918 = [
        (value, address)
        for value, address in parsed
        if address.version == 4 and any(address in network for network in _RFC1918)
    ]
    if rfc1918:
        rfc1918.sort(
            key=lambda item: (not item[0].startswith("192.168."), int(item[1]))
        )
        return rfc1918[0][0]
    for value, address in parsed:
        if address.version == 6 and address in ipaddress.ip_network("fc00::/7"):
            return value
    return "127.0.0.1"
