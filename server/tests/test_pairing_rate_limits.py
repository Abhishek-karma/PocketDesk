"""Layered pairing/approval rate-limit tests for LAN and relay keys."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.auth.devices import TRUST_ATTENDED_ONLY
from pocketdesk.auth.pairing import PairingError, PairingManager
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors


def _wrong_code(pairing: PairingManager) -> str:
    current = pairing.current_code()
    return "000000" if current != "000000" else "111111"


def _settings(tmp_path: Path, **kwargs: object) -> Settings:
    defaults: dict[str, object] = {
        "config_dir": tmp_path,
        "pairing_global_rate_per_min": 100,
    }
    defaults.update(kwargs)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_relay_device_lockout_does_not_lock_other_device(tmp_path: Path) -> None:
    clock = FakeClock()
    pairing = PairingManager(_settings(tmp_path), clock)
    for _ in range(5):
        with pytest.raises(PairingError) as exc:
            pairing.consume(
                _wrong_code(pairing),
                "127.0.0.1",
                route_id="route-1",
                device_id="dev-a",
                relay=True,
            )
        assert exc.value.code == "auth_failed"

    with pytest.raises(PairingError) as exc:
        pairing.consume(
            _wrong_code(pairing),
            "127.0.0.1",
            route_id="route-1",
            device_id="dev-a",
            relay=True,
        )
    assert exc.value.code == "rate_limited"
    assert exc.value.close is False

    # Same relay egress IP and same route, but a different device id.
    with pytest.raises(PairingError) as exc:
        pairing.consume(
            _wrong_code(pairing),
            "127.0.0.1",
            route_id="route-1",
            device_id="dev-b",
            relay=True,
        )
    assert exc.value.code == "auth_failed"


def test_repeated_abuse_after_lockout_requests_close(tmp_path: Path) -> None:
    clock = FakeClock()
    pairing = PairingManager(_settings(tmp_path), clock)
    for _ in range(5):
        with pytest.raises(PairingError):
            pairing.consume(
                _wrong_code(pairing),
                "",
                route_id="route-1",
                device_id="dev-a",
                relay=True,
            )
    closes = []
    for _ in range(3):
        with pytest.raises(PairingError) as exc:
            pairing.consume(
                _wrong_code(pairing),
                "",
                route_id="route-1",
                device_id="dev-a",
                relay=True,
            )
        assert exc.value.code == "rate_limited"
        closes.append(exc.value.close)
    assert closes == [False, False, True]


def test_relay_route_lockout_before_device_id(tmp_path: Path) -> None:
    clock = FakeClock()
    pairing = PairingManager(_settings(tmp_path), clock)
    for _ in range(5):
        with pytest.raises(PairingError) as exc:
            pairing.consume(_wrong_code(pairing), "", route_id="route-1", relay=True)
        assert exc.value.code == "auth_failed"

    with pytest.raises(PairingError) as exc:
        pairing.consume(_wrong_code(pairing), "", route_id="route-1", relay=True)
    assert exc.value.code == "rate_limited"

    # Another route is not locked, and the lock expires after 5 minutes.
    with pytest.raises(PairingError) as exc:
        pairing.consume(
            _wrong_code(pairing),
            "",
            route_id="route-2",
            device_id="dev-b",
            relay=True,
        )
    assert exc.value.code == "auth_failed"
    clock.advance(301)
    with pytest.raises(PairingError) as exc:
        pairing.consume(
            _wrong_code(pairing),
            "",
            route_id="route-1",
            device_id="dev-c",
            relay=True,
        )
    assert exc.value.code == "auth_failed"


def test_one_source_cannot_exhaust_global_limit(tmp_path: Path) -> None:
    clock = FakeClock()
    pairing = PairingManager(_settings(tmp_path, pairing_global_rate_per_min=4), clock)
    # Per-source cap is global // 4 = 1.
    with pytest.raises(PairingError) as exc:
        pairing.consume(
            _wrong_code(pairing), "", route_id="r", device_id="a", relay=True
        )
    assert exc.value.code == "auth_failed"
    with pytest.raises(PairingError) as exc:
        pairing.consume(
            _wrong_code(pairing), "", route_id="r", device_id="a", relay=True
        )
    assert exc.value.code == "rate_limited"

    # Other sources still get through the per-source layer until the global
    # bucket (4 requests/min per PC) is full.
    for device_id in ("b", "c", "d"):
        with pytest.raises(PairingError) as exc:
            pairing.consume(
                _wrong_code(pairing),
                "",
                route_id="r",
                device_id=device_id,
                relay=True,
            )
        assert exc.value.code == "auth_failed"
    with pytest.raises(PairingError) as exc:
        pairing.consume(
            _wrong_code(pairing), "", route_id="r", device_id="e", relay=True
        )
    assert exc.value.code == "rate_limited"


def _issue_attended_device(server: PocketDeskServer, name: str):
    key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    token = server.tokens.devices.issue_token(name, public_key=public_b64)
    record = server.tokens.lookup(token)
    assert record is not None
    server.tokens.devices._devices[record.device_id] = replace(
        server.tokens.devices._devices[record.device_id],
        trust=TRUST_ATTENDED_ONLY,
    )
    return record, key


async def _connect_pending(
    client: ClientSession,
    server: PocketDeskServer,
    record,
    key: Ed25519PrivateKey,
):
    ws = await client.ws_connect(f"https://127.0.0.1:{server.port}/ws", ssl=False)
    await ws.receive_json()  # challenge
    nonce = f"pending-{record.device_id}"
    data = f"{record.device_id}:{nonce}:{server.server_identity.fingerprint}".encode()
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": record.device_id,
                "nonce": nonce,
                "signature": base64.b64encode(key.sign(data)).decode(),
                "timestamp": int(time.time()),
            }
        )
    )
    reply = await ws.receive_json()
    assert reply["t"] == "hello_ok"
    return ws


async def test_relay_approval_limits_key_on_device_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = _settings(tmp_path, transport_profile="internet", port=0)
    server = PocketDeskServer(
        settings,
        web_dir=Path(__file__).parents[1] / "web",
        injectors=Injectors(),
        screen_source=None,
    )
    server.ws_server.relay_route_id = lambda: "route-relay"
    codes: list[str] = []
    server.ws_server.on_approval_required = lambda _name, code: codes.append(code)
    await server.start()
    try:
        device_a, key_a = _issue_attended_device(server, "Phone A")
        device_b, key_b = _issue_attended_device(server, "Phone B")
        async with ClientSession() as client:
            ws_a = await _connect_pending(client, server, device_a, key_a)
            for _ in range(100):
                if codes:
                    break
                await asyncio.sleep(0.01)
            code_a = codes[-1]
            wrong_a = "000000" if code_a != "000000" else "111111"
            for _ in range(5):
                await ws_a.send_str(
                    json.dumps({"t": "approve_request", "code": wrong_a})
                )
                assert (await ws_a.receive_json())["code"] == "auth_failed"

            for _ in range(2):
                await ws_a.send_str(
                    json.dumps({"t": "approve_request", "code": wrong_a})
                )
                assert (await ws_a.receive_json())["code"] == "rate_limited"
            # The third request while locked out sends the error and closes 4413.
            await ws_a.send_str(json.dumps({"t": "approve_request", "code": "123456"}))
            assert (await ws_a.receive_json())["code"] == "rate_limited"
            close = await ws_a.receive()
            assert close.type is WSMsgType.CLOSE
            assert close.data == 4413

            # Same relay egress IP and route id, but a different device id.
            ws_b = await _connect_pending(client, server, device_b, key_b)
            for _ in range(100):
                if len(codes) >= 2:
                    break
                await asyncio.sleep(0.01)
            code_b = codes[-1]
            wrong_b = "000000" if code_b != "000000" else "111111"
            await ws_b.send_str(json.dumps({"t": "approve_request", "code": wrong_b}))
            reply = await ws_b.receive_json()
            assert reply["code"] == "auth_failed"
            await ws_b.close()
    finally:
        await server.stop()
