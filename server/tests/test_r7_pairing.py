"""R7 attended pairing and approval over the end-to-end channel."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.auth.devices import (
    LEGACY_PERMISSIONS,
    TRUST_ATTENDED_ONLY,
    TRUST_TRUSTED_ATTENDED,
)
from pocketdesk.auth.pairing import PairingError, PairingManager
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors


def _pairing(tmp_path: Path, **kwargs: object) -> PairingManager:
    settings = Settings(
        config_dir=tmp_path,
        pairing_global_rate_per_min=100,
        **kwargs,  # type: ignore[arg-type]
    )
    return PairingManager(settings, FakeClock())


def _public_b64(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes_raw()).decode()


def test_pair_flows_are_separate_and_single_use(tmp_path: Path) -> None:
    pairing = _pairing(tmp_path)
    first_id, first_code = pairing.create_flow("pair")
    second_id, second_code = pairing.create_flow("pair")
    assert first_code != second_code
    assert first_code != pairing.current_code()
    assert second_code != pairing.current_code()

    assert pairing.consume_pair(first_code, "") == first_id
    assert pairing.flow_code(first_id) is None
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(first_code, "")
    assert exc.value.code == "auth_failed"

    # The other concurrent flow is still valid.
    assert pairing.consume_pair(second_code, "") == second_id


def test_lan_qr_code_is_accepted_by_pair_request_once(tmp_path: Path) -> None:
    pairing = _pairing(tmp_path)
    qr_code = pairing.current_code()
    assert pairing.consume_pair(qr_code, "192.168.1.20") == "legacy"
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(qr_code, "192.168.1.20")
    assert exc.value.code == "auth_failed"
    # The legacy POST /pair cannot reuse the same QR code either.
    with pytest.raises(PairingError) as exc:
        pairing.consume(qr_code, "192.168.1.20")
    assert exc.value.code == "auth_failed"


def test_relay_pair_request_rejects_the_lan_qr_code(tmp_path: Path) -> None:
    pairing = _pairing(tmp_path)
    qr_code = pairing.current_code()
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(qr_code, "", route_id="route-1", relay=True)
    assert exc.value.code == "auth_failed"


def test_single_pair_flow_burns_after_five_wrong_codes(tmp_path: Path) -> None:
    pairing = _pairing(tmp_path)
    flow_id, code = pairing.create_flow("pair")
    wrong = next(
        value
        for value in ("000000", "111111")
        if value not in (code, pairing.current_code())
    )
    for _ in range(5):
        with pytest.raises(PairingError) as exc:
            pairing.consume_pair(wrong, "10.0.0.1")
        assert exc.value.code == "auth_failed"
    assert pairing.flow_code(flow_id) is None
    # The source is locked out, and another source finds the code burned.
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(code, "10.0.0.1")
    assert exc.value.code == "rate_limited"
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(code, "10.0.0.2")
    assert exc.value.code == "auth_failed"


def test_multi_flow_wrong_codes_burn_every_active_pair_flow(
    tmp_path: Path,
) -> None:
    pairing = _pairing(tmp_path)
    first_id, first_code = pairing.create_flow("pair")
    second_id, second_code = pairing.create_flow("pair")
    wrong = next(
        value
        for value in ("000000", "111111", "222222")
        if value not in (first_code, second_code, pairing.current_code())
    )
    for _ in range(5):
        with pytest.raises(PairingError) as exc:
            pairing.consume_pair(wrong, "10.0.0.1")
        assert exc.value.code == "auth_failed"
    # A wrong code cannot be tied to one flow, so it counts for every flow.
    assert pairing.flow_code(first_id) is None
    assert pairing.flow_code(second_id) is None
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(first_code, "10.0.0.2")
    assert exc.value.code == "auth_failed"
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(second_code, "10.0.0.2")
    assert exc.value.code == "auth_failed"


def test_pairing_flow_ttl_expires(tmp_path: Path) -> None:
    clock = FakeClock()
    settings = Settings(
        config_dir=tmp_path,
        pairing_code_ttl_s=120,
        pairing_global_rate_per_min=100,
    )
    pairing = PairingManager(settings, clock)
    flow_id, code = pairing.create_flow("pair")
    clock.advance(121)
    assert pairing.flow_code(flow_id) is None
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(code, "")
    assert exc.value.code == "auth_failed"


def test_approval_flow_is_tied_to_its_flow_and_burns(tmp_path: Path) -> None:
    pairing = _pairing(tmp_path)
    flow_a, code_a = pairing.create_flow("approve", device_id="dev-a")
    flow_b, code_b = pairing.create_flow("approve", device_id="dev-b")
    flow_c, _code_c = pairing.create_flow("approve", device_id="dev-c")
    assert code_a != code_b

    # A code from another flow is not accepted.
    with pytest.raises(PairingError) as exc:
        pairing.consume_approval(code_b, flow_c, "10.0.0.9")
    assert exc.value.code == "auth_failed"

    wrong = "000000" if code_a != "000000" else "111111"
    for _ in range(5):
        with pytest.raises(PairingError) as exc:
            pairing.consume_approval(wrong, flow_a, "10.0.0.1")
        assert exc.value.code == "auth_failed"
    # Five wrong attempts burn only flow A.
    assert pairing.flow_code(flow_a) is None
    with pytest.raises(PairingError) as exc:
        pairing.consume_approval(code_a, flow_a, "10.0.0.1")
    assert exc.value.code == "rate_limited"
    with pytest.raises(PairingError) as exc:
        pairing.consume_approval(code_a, flow_a, "10.0.0.2")
    assert exc.value.code == "auth_failed"
    pairing.consume_approval(code_b, flow_b, "10.0.0.3")
    assert pairing.flow_code(flow_b) is None


def test_approval_flow_single_use_and_ttl(tmp_path: Path) -> None:
    clock = FakeClock()
    settings = Settings(
        config_dir=tmp_path,
        pairing_code_ttl_s=120,
        pairing_global_rate_per_min=100,
    )
    pairing = PairingManager(settings, clock)
    flow_id, code = pairing.create_flow("approve", device_id="dev-a")
    pairing.consume_approval(code, flow_id, "")
    with pytest.raises(PairingError) as exc:
        pairing.consume_approval(code, flow_id, "")
    assert exc.value.code == "auth_failed"

    flow_id, code = pairing.create_flow("approve", device_id="dev-b")
    clock.advance(121)
    with pytest.raises(PairingError) as exc:
        pairing.consume_approval(code, flow_id, "")
    assert exc.value.code == "auth_failed"


def test_pair_flow_uses_layered_relay_keys(tmp_path: Path) -> None:
    pairing = _pairing(tmp_path)
    pairing.create_flow("pair")
    wrong = next(
        value for value in ("000000", "111111") if value != pairing.current_code()
    )
    for _ in range(5):
        with pytest.raises(PairingError) as exc:
            pairing.consume_pair(wrong, "", route_id="route-1", relay=True)
        assert exc.value.code == "auth_failed"
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(wrong, "", route_id="route-1", relay=True)
    assert exc.value.code == "rate_limited"
    with pytest.raises(PairingError) as exc:
        pairing.consume_pair(wrong, "", route_id="route-2", relay=True)
    assert exc.value.code == "auth_failed"


def _make_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        transport_profile="internet",
        pairing_global_rate_per_min=1000,
    )
    return PocketDeskServer(
        settings,
        web_dir=Path(__file__).parents[1] / "web",
        injectors=Injectors(),
        screen_source=None,
    )


async def _wait_codes(codes: list[str], count: int = 1) -> None:
    for _ in range(100):
        if len(codes) >= count:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("missing pending approval code")


async def _hello_v2(
    ws, server: PocketDeskServer, device_id: str, key: Ed25519PrivateKey, nonce: str
) -> dict[str, object]:
    data = f"{device_id}:{nonce}:{server.server_identity.fingerprint}".encode()
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": device_id,
                "nonce": nonce,
                "signature": base64.b64encode(key.sign(data)).decode(),
                "timestamp": int(time.time()),
            }
        )
    )
    reply = await ws.receive_json()
    assert isinstance(reply, dict)
    return reply


@pytest.mark.asyncio
async def test_lan_qr_code_pairs_v2_once_and_reconnects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        transport_profile="lan",
        pairing_global_rate_per_min=1000,
    )
    server = PocketDeskServer(
        settings,
        web_dir=Path(__file__).parents[1] / "web",
        injectors=Injectors(),
        screen_source=None,
    )
    await server.start()
    try:
        qr_code = server.pairing.current_code()
        key = Ed25519PrivateKey.generate()
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            assert (await ws.receive_json())["t"] == "challenge"
            await ws.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": qr_code,
                        "device": "Pixel 8",
                        "device_key": _public_b64(key),
                        "alg": "ed25519",
                        "remember": True,
                    }
                )
            )
            pair_ok = await ws.receive_json()
            assert pair_ok["t"] == "pair_ok", pair_ok
            device_id = pair_ok["device_id"]
            assert pair_ok["server_identity"] == server.server_identity.fingerprint

            # The single-use QR code cannot also be used by the v1 /pair route.
            response = await client.post(
                f"https://127.0.0.1:{server.port}/pair",
                json={"code": qr_code, "device": "Browser"},
                ssl=False,
            )
            assert response.status == 401
            await response.text()

            # The new key-only device connects with hello_v2.
            ws2 = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            challenge = await ws2.receive_json()
            assert challenge["t"] == "challenge"
            hello = await _hello_v2(ws2, server, device_id, key, challenge["nonce"])
            assert hello["t"] == "hello_ok"
            await ws2.close()
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_legacy_pair_with_public_key_upgrades_to_v2_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        transport_profile="lan",
        pairing_global_rate_per_min=1000,
    )
    server = PocketDeskServer(
        settings,
        web_dir=Path(__file__).parents[1] / "web",
        injectors=Injectors(),
        screen_source=None,
    )
    await server.start()
    try:
        key = Ed25519PrivateKey.generate()
        async with ClientSession() as client:
            response = await client.post(
                f"https://127.0.0.1:{server.port}/pair",
                json={
                    "code": server.pairing.current_code(),
                    "device": "Pixel 8",
                    "public_key": _public_b64(key),
                },
                ssl=False,
            )
            assert response.status == 200
            payload = await response.json()
            assert payload["token"]
            assert payload["device_id"]
            assert payload["fingerprint"] == server.server_identity.fingerprint
            assert isinstance(payload["server_key"], str) and payload["server_key"]

            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            challenge = await ws.receive_json()
            assert challenge["t"] == "challenge"
            hello = await _hello_v2(
                ws,
                server,
                payload["device_id"],
                key,
                challenge["nonce"],
            )
            assert hello["t"] == "hello_ok", hello
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_pair_request_then_approval_over_internet_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    server.ws_server.relay_route_id = lambda: "route-1"
    codes: list[str] = []
    server.ws_server.on_approval_required = lambda _name, code: codes.append(code)
    await server.start()
    try:
        _flow_id, code = server.pairing.create_flow("pair")
        key = Ed25519PrivateKey.generate()
        pub_b64 = _public_b64(key)
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            assert (await ws.receive_json())["t"] == "challenge"

            # Bad key/alg do not consume the pairing flow.
            await ws.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": code,
                        "device": "Pixel 8",
                        "device_key": "not-a-key",
                    }
                )
            )
            assert (await ws.receive_json())["code"] == "bad_message"
            await ws.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": code,
                        "device": "Pixel 8",
                        "device_key": pub_b64,
                        "alg": "rsa",
                    }
                )
            )
            assert (await ws.receive_json())["code"] == "bad_message"

            await ws.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": code,
                        "device": "Pixel 8",
                        "device_key": pub_b64,
                        "alg": "ed25519",
                        "remember": True,
                    }
                )
            )
            pair_ok = await ws.receive_json()
            assert pair_ok["t"] == "pair_ok"
            assert pair_ok["trust"] == TRUST_TRUSTED_ATTENDED
            assert pair_ok["server_identity"] == server.server_identity.fingerprint
            assert set(pair_ok["permissions"]) == set(LEGACY_PERMISSIONS)
            device_id = pair_ok["device_id"]
            record = server.tokens.devices.get(device_id)
            assert record is not None
            assert record.public_key == pub_b64
            assert record.token_hash is None
            assert record.trust == TRUST_TRUSTED_ATTENDED

            # Single use: the same code fails on a second request.
            await ws.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": code,
                        "device": "Other",
                        "device_key": pub_b64,
                    }
                )
            )
            assert (await ws.receive_json())["code"] == "auth_failed"
            await ws.close()

            # Trusted-attended is still pending on the internet profile.
            ws2 = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws2.receive_json()  # challenge
            reply = await _hello_v2(ws2, server, device_id, key, "r7-nonce")
            assert reply["t"] == "hello_ok"
            await _wait_codes(codes)
            approval_code = codes[-1]
            assert approval_code != server.pairing.current_code()
            assert len(approval_code) == 6 and approval_code.isdigit()

            await ws2.send_str(json.dumps({"t": "move", "dx": 1, "dy": 1}))
            assert (await ws2.receive_json())["code"] == "not_approved"
            await ws2.send_str(json.dumps({"t": "ping", "n": 7}))
            assert await ws2.receive_json() == {"t": "pong", "n": 7}

            await ws2.send_str(
                json.dumps({"t": "approve_request", "code": approval_code})
            )
            approved = await ws2.receive_json()
            assert approved["t"] == "session_approved"
            await ws2.send_str(json.dumps({"t": "move", "dx": 5, "dy": 0}))
            await ws2.send_str(json.dumps({"t": "ping", "n": 8}))
            assert await ws2.receive_json() == {"t": "pong", "n": 8}
            moves = [c for c in server.injectors.mouse.calls if c[0] == "move"]
            assert sum(c[1] for c in moves) == 5
            await ws2.send_str(
                json.dumps({"t": "approve_request", "code": approval_code})
            )
            assert (await ws2.receive_json())["code"] == "bad_message"
            await ws2.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_pair_request_remember_false_is_attended_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        _flow_id, code = server.pairing.create_flow("pair")
        key = Ed25519PrivateKey.generate()
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()
            await ws.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": code,
                        "device": "Pixel 8",
                        "device_key": _public_b64(key),
                        "remember": False,
                    }
                )
            )
            pair_ok = await ws.receive_json()
            assert pair_ok["trust"] == TRUST_ATTENDED_ONLY
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_approval_timeout_on_internet_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    object.__setattr__(server.settings, "pairing_code_ttl_s", 0.2)
    await server.start()
    try:
        _flow_id, code = server.pairing.create_flow("pair")
        key = Ed25519PrivateKey.generate()
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()
            await ws.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": code,
                        "device": "Phone",
                        "device_key": _public_b64(key),
                    }
                )
            )
            device_id = (await ws.receive_json())["device_id"]
            await ws.close()

            ws2 = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws2.receive_json()
            reply = await _hello_v2(ws2, server, device_id, key, "timeout-nonce")
            assert reply["t"] == "hello_ok"
            close = await asyncio.wait_for(ws2.receive(), timeout=5.0)
            assert close.type is WSMsgType.CLOSE
            assert close.data == 4401
    finally:
        await server.stop()
