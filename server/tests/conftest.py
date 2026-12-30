"""Shared pytest fixtures."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _mock_private_lan_interface(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every test a deterministic private LAN address.

    CI/container hosts (and developer machines without Wi-Fi/Ethernet) may
    expose only loopback or public addresses. ``PocketDeskServer`` refuses to
    start without a private LAN address, so tests mock the interface discovery
    here. Individual tests still override ``pocketdesk.app.private_addresses``
    to exercise the refusal path.
    """

    def fake() -> tuple[str, ...]:
        return ("192.168.1.10",)

    monkeypatch.setattr("pocketdesk.auth.tls.lan_addresses", fake)
    monkeypatch.setattr("pocketdesk.network.lan_addresses", fake)
