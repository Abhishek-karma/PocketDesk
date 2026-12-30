"""PC Allow/Deny approval for new v2 pairings (timeout = deny)."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import ClientSession

from pocketdesk.app import PocketDeskServer
from pocketdesk.auth.approval import (
    DEFAULT_APPROVAL_TIMEOUT_S,
    PairingApprovals,
    PendingPairing,
)
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.transport.discovery import Discovery
from pocketdesk.ui.gui import WindowApi
from pocketdesk.ui.tray import Tray


def _make_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    return PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=None,
    )


def _public_b64(key: object) -> str:
    return base64.b64encode(key.public_key().public_bytes_raw()).decode()  # type: ignore[attr-defined]


async def _wait_pending(server: PocketDeskServer) -> PendingPairing:
    for _ in range(200):
        pending = server.approvals.snapshot()
        if pending:
            return pending[0]
        await asyncio.sleep(0.01)
    raise AssertionError("pairing approval was not requested")


async def _pair_request(ws: object, code: str, key: object) -> None:
    await ws.send_str(  # type: ignore[attr-defined]
        json.dumps(
            {
                "t": "pair_request",
                "code": code,
                "device": "Pixel 8",
                "device_key": _public_b64(key),
                "alg": "ed25519",
            }
        )
    )


def test_default_approval_timeout_is_configured() -> None:
    assert DEFAULT_APPROVAL_TIMEOUT_S == 30.0
    assert PairingApprovals().timeout == 30.0


@pytest.mark.asyncio
async def test_pair_request_waits_for_allow_and_notifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    server = _make_server(tmp_path, monkeypatch)
    notified: list[str] = []
    server.set_pairing_notifier(notified.append)
    await server.start()
    try:
        _flow_id, code = server.pairing.create_flow()
        key = Ed25519PrivateKey.generate()
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            assert (await ws.receive_json())["t"] == "challenge"
            await _pair_request(ws, code, key)
            pending = await _wait_pending(server)
            assert pending.device == "Pixel 8"
            assert pending.peer == "127.0.0.1"
            assert notified == ["Pixel 8"]
            assert server.snapshot().pending_pairings == (pending,)
            assert server.tokens.devices.all() == ()

            assert server.allow_pairing(pending.request_id) is True
            reply = await ws.receive_json()
            assert reply["t"] == "pair_ok"
            assert server.tokens.devices.get(reply["device_id"]) is not None
            assert server.snapshot().pending_pairings == ()
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_pair_request_deny_and_timeout_never_issue_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        key = Ed25519PrivateKey.generate()
        async with ClientSession() as client:
            # Explicit Deny.
            _flow_id, code = server.pairing.create_flow()
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()
            await _pair_request(ws, code, key)
            pending = await _wait_pending(server)
            assert server.deny_pairing(pending.request_id) is True
            reply = await ws.receive_json()
            assert reply["t"] == "error"
            assert reply["code"] == "pairing_denied"
            assert server.tokens.devices.all() == ()
            await ws.close()

            # Timeout = deny.
            server.approvals.timeout = 0.05
            _flow_id, code2 = server.pairing.create_flow()
            ws2 = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws2.receive_json()
            await _pair_request(ws2, code2, key)
            reply2 = await ws2.receive_json()
            assert reply2["code"] == "pairing_denied"
            assert server.tokens.devices.all() == ()
            assert server.snapshot().pending_pairings == ()
            await ws2.close()

        events = [entry["event"] for entry in server.audit.read()]
        assert events.count("pairing_denied") == 2
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_http_public_key_pairing_requires_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        key = Ed25519PrivateKey.generate()
        async with ClientSession() as client:
            server.approvals.timeout = 0.05
            code = server.pairing.current_code()
            denied = await client.post(
                f"https://127.0.0.1:{server.port}/pair",
                json={
                    "code": code,
                    "device": "Pixel 8",
                    "public_key": _public_b64(key),
                },
                ssl=False,
            )
            assert denied.status == 403
            assert (await denied.json())["code"] == "pairing_denied"
            assert server.tokens.devices.all() == ()

            # Legacy /pair without a public_key is v1 and needs no approval.
            legacy = await client.post(
                f"https://127.0.0.1:{server.port}/pair",
                json={"code": server.pairing.current_code(), "device": "Old phone"},
                ssl=False,
            )
            assert legacy.status == 200

            # Manual Allow creates the v2 record.
            server.approvals.timeout = 5.0
            server.approvals.on_request = lambda pending: server.approvals.respond(
                pending.request_id, True
            )
            allowed = await client.post(
                f"https://127.0.0.1:{server.port}/pair",
                json={
                    "code": server.pairing.current_code(),
                    "device": "Pixel 9",
                    "public_key": _public_b64(key),
                },
                ssl=False,
            )
            assert allowed.status == 200
            payload = await allowed.json()
            assert payload["device_id"]
            record = server.tokens.devices.get(payload["device_id"])
            assert record is not None and record.public_key == _public_b64(key)
    finally:
        await server.stop()


def test_pairing_notification_and_window_approval_actions() -> None:
    calls: list[tuple[str, str, str]] = []
    icon = SimpleNamespace(
        notify=lambda message, title: calls.append(("notify", title, message))
    )
    tray = Tray(
        lambda: SimpleNamespace(
            paused=False,
            allow_system_actions=False,
            paired=(),
            connected=(),
            pairing_code="",
            pending_pairings=(),
        ),
        None,  # type: ignore[arg-type]
        "ctrl+alt+shift+p",
    )
    tray._icon = icon
    tray.notify_pairing("Pixel 8")
    assert calls
    assert "Pixel 8" in calls[0][2]
    assert "allow" in calls[0][2].lower()

    pending = PendingPairing("req-1", "Pixel 8", "192.168.1.20", 1.0)
    snap = SimpleNamespace(
        paused=False,
        allow_system_actions=False,
        paired=(),
        connected=(),
        pairing_code="",
        pending_pairings=(pending,),
    )
    actions = SimpleNamespace(
        allow_pairing=lambda request_id: True,
        deny_pairing=lambda request_id: True,
    )
    api = WindowApi(lambda: snap, actions)
    state = api.get_state()
    assert state["pending_pairings"] == [
        {"id": "req-1", "device": "Pixel 8", "peer": "192.168.1.20"}
    ]
    assert api.allow_pairing("req-1") is True
    assert api.deny_pairing("req-1") is True
