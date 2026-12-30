"""Unit tests for the LAN address policy and QR address selection."""

from __future__ import annotations

from pocketdesk.network import (
    adapter_sort_key,
    is_lan_address,
    is_virtual_adapter,
    pick_qr_address,
)


def test_qr_address_prefers_rfc1918_over_link_local() -> None:
    addresses = ("169.254.10.20", "192.168.1.10", "fe80::1")
    assert pick_qr_address(addresses) == "192.168.1.10"


def test_qr_address_uses_ula_when_no_ipv4() -> None:
    assert pick_qr_address(("fe80::1", "fd00::5")) == "fd00::5"


def test_qr_address_falls_back_to_loopback() -> None:
    assert pick_qr_address(("169.254.10.20", "fe80::1")) == "127.0.0.1"


def test_qr_address_prefers_wifi_over_vpn() -> None:
    assert pick_qr_address(("10.16.100.152", "192.168.1.106")) == "192.168.1.106"


def test_virtual_adapter_detection() -> None:
    assert is_virtual_adapter("Cisco AnyConnect VPN")
    assert not is_virtual_adapter("Wi-Fi")


def test_adapter_sort_key_prefers_real_wifi() -> None:
    assert adapter_sort_key("Cisco AnyConnect VPN", "10.16.100.152") > adapter_sort_key(
        "Wi-Fi", "192.168.1.106"
    )


def test_lan_address_rejects_public_and_benchmark_ranges() -> None:
    assert is_lan_address("192.168.1.10")
    assert not is_lan_address("8.8.8.8")
    assert not is_lan_address("198.18.0.1")
    assert not is_lan_address("192.0.0.1")


def test_conftest_supplies_private_lan_interface(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # The autouse conftest fixture makes server tests independent of whether
    # the host exposes a private LAN adapter.
    from pocketdesk.app import private_addresses

    assert private_addresses() == ("192.168.1.10",)
