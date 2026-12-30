"""Tests for the R5 v2 handshake skeleton."""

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
from pocketdesk.auth.devices import LEGACY_PERMISSIONS
from pocketdesk.config import Settings


def make_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    from pocketdesk.input.base import Injectors

    return PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=None,
    )


@pytest.fixture
async def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    yield instance
    await instance.stop()


@pytest.fixture
async def client() -> ClientSession:
    async with ClientSession() as session:
        yield session


def url(server: PocketDeskServer, path: str = "") -> str:
    return f"https://127.0.0.1:{server.port}{path}"


async def test_hello_v2_unknown_device_rejected(
    client: ClientSession, server: PocketDeskServer
) -> None:
    private_key = Ed25519PrivateKey.generate()
    base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    # Store a device record with this public key via pairing is not done here;
    # instead exercise the unknown-device path.
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": "unknown-device",
                "nonce": "nonce-1",
                "signature": base64.b64encode(b"bad").decode(),
            }
        )
    )
    reply = await ws.receive_json()
    assert reply["code"] == "auth_failed"
    await ws.close()


async def test_hello_v2_replay_rejected(
    client: ClientSession, server: PocketDeskServer
) -> None:
    # Pair a device with a public key by issuing a token via the store.
    store = server.tokens.devices
    private_key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    store.issue_token("Pixel", public_key=public_b64)
    record = next(iter(store._devices.values()))

    def sign(nonce: str) -> str:
        data = (
            f"{record.device_id}:{nonce}:{server.server_identity.fingerprint}".encode()
        )
        return base64.b64encode(private_key.sign(data)).decode()

    ws1 = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge1 = await ws1.receive_json()  # challenge
    nonce = challenge1["nonce"]
    sig = sign(nonce)
    await ws1.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": record.device_id,
                "nonce": nonce,
                "signature": sig,
                "timestamp": int(time.time()),
            }
        )
    )
    reply1 = await ws1.receive_json()
    assert reply1["t"] == "hello_ok"
    await ws1.close()

    ws2 = await client.ws_connect(url(server, "/ws"), ssl=False)
    await ws2.receive_json()  # challenge
    await ws2.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": record.device_id,
                "nonce": nonce,
                "signature": sig,
                "timestamp": int(time.time()),
            }
        )
    )
    reply2 = await ws2.receive_json()
    assert reply2["code"] == "auth_failed"
    await ws2.close()


async def test_hello_v2_version_mismatch_rejected(
    client: ClientSession, server: PocketDeskServer
) -> None:
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 3,
                "device_id": "unknown",
                "nonce": "n",
                "signature": "",
            }
        )
    )
    reply = await ws.receive_json()
    assert reply.get("code") == "unsupported"
    await ws.close()


async def test_hello_v2_legacy_token_accepted_on_lan(
    client: ClientSession, server: PocketDeskServer
) -> None:
    store = server.tokens.devices
    token = store.issue_token("LegacyPhone")
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge = await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": "",
                "nonce": challenge["nonce"],
                "signature": "",
                "token": token,
            }
        )
    )
    reply = await ws.receive_json()
    assert reply["t"] == "hello_ok"
    assert reply["v"] == 2
    await ws.close()


async def test_hello_v2_revoked_key_rejected(
    client: ClientSession, server: PocketDeskServer
) -> None:
    store = server.tokens.devices
    private_key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    token = store.issue_token("RevokedPhone", public_key=public_b64)
    record = next(iter(store._devices.values()))
    server.tokens.revoke(token)
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge = await ws.receive_json()  # challenge
    nonce = challenge["nonce"]
    data = f"{record.device_id}:{nonce}:{server.server_identity.fingerprint}".encode()
    sig = base64.b64encode(private_key.sign(data)).decode()
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": record.device_id,
                "nonce": nonce,
                "signature": sig,
                "timestamp": int(time.time()),
            }
        )
    )
    reply = await ws.receive_json()
    assert reply.get("code") == "auth_failed"
    await ws.close()


async def test_hello_v2_legacy_token_least_privilege(
    client: ClientSession, server: PocketDeskServer
) -> None:
    store = server.tokens.devices
    token = store.issue_token("LegacyLeast")
    record = next(iter(store._devices.values()))
    assert set(record.permissions) == {
        "input.pointer",
        "input.keyboard",
        "input.media",
        "clipboard.text",
        "screen.view",
        "files.upload",
    }
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge = await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": "",
                "nonce": challenge["nonce"],
                "signature": "",
                "token": token,
            }
        )
    )
    reply = await ws.receive_json()
    assert reply["t"] == "hello_ok"
    await ws.close()


async def test_hello_v2_wrong_server_key_rejected(
    client: ClientSession, server: PocketDeskServer
) -> None:
    store = server.tokens.devices
    private_key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    store.issue_token("WrongHost", public_key=public_b64)
    record = next(iter(store._devices.values()))
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge = await ws.receive_json()  # challenge
    nonce = challenge["nonce"]
    # Sign over a different fingerprint than the server's.
    data = f"{record.device_id}:{nonce}:wrong-fingerprint".encode()
    sig = base64.b64encode(private_key.sign(data)).decode()
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": record.device_id,
                "nonce": nonce,
                "signature": sig,
                "timestamp": int(time.time()),
            }
        )
    )
    reply = await ws.receive_json()
    assert reply.get("code") == "auth_failed"
    await ws.close()


async def test_challenge_advertises_v2_device_key(
    client: ClientSession, server: PocketDeskServer
) -> None:
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge = await ws.receive_json()
    assert challenge["t"] == "challenge"
    assert challenge["v"] == 2
    assert "device_key" in challenge["methods"]
    await ws.close()


async def test_no_downgrade_device_with_key_rejects_legacy_token(
    client: ClientSession, server: PocketDeskServer
) -> None:
    store = server.tokens.devices
    private_key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    token = store.issue_token("NoDowngrade", public_key=public_b64)
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge = await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": "",
                "nonce": challenge["nonce"],
                "signature": "",
                "token": token,
            }
        )
    )
    reply = await ws.receive_json()
    assert reply.get("code") == "forbidden"
    await ws.close()


async def test_resume_session_grace_accepted(
    client: ClientSession, server: PocketDeskServer
) -> None:
    store = server.tokens.devices
    private_key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    store.issue_token("ResumePhone", public_key=public_b64)
    record = next(iter(store._devices.values()))
    ws1 = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge1 = await ws1.receive_json()  # challenge
    nonce1 = challenge1["nonce"]
    data1 = f"{record.device_id}:{nonce1}:{server.server_identity.fingerprint}".encode()
    sig1 = base64.b64encode(private_key.sign(data1)).decode()
    await ws1.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": record.device_id,
                "nonce": nonce1,
                "signature": sig1,
                "timestamp": int(time.time()),
            }
        )
    )
    reply1 = await ws1.receive_json()
    assert reply1["t"] == "hello_ok"
    session_id = (
        reply1.get("session") if isinstance(reply1.get("session"), str) else None
    )
    await ws1.close()
    # Reconnect within grace using resume_session.
    ws2 = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge2 = await ws2.receive_json()  # challenge
    nonce2 = challenge2["nonce"]
    data2 = f"{record.device_id}:{nonce2}:{server.server_identity.fingerprint}".encode()
    sig2 = base64.b64encode(private_key.sign(data2)).decode()
    payload = {
        "t": "hello_v2",
        "v": 2,
        "device_id": record.device_id,
        "nonce": nonce2,
        "signature": sig2,
        "timestamp": int(time.time()),
    }
    if session_id:
        payload["resume_session"] = session_id
    await ws2.send_str(json.dumps(payload))
    reply2 = await ws2.receive_json()
    assert reply2["t"] == "hello_ok"
    await ws2.close()


async def test_legacy_token_v2_least_privilege(
    client: ClientSession, server: PocketDeskServer
) -> None:
    store = server.tokens.devices
    token = store.issue_token("LegacyLeast")
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge = await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps(
            {
                "t": "hello_v2",
                "v": 2,
                "device_id": "",
                "nonce": challenge["nonce"],
                "signature": "",
                "token": token,
                "timestamp": int(time.time()),
            }
        )
    )
    reply = await ws.receive_json()
    assert reply["t"] == "hello_ok"
    sessions = server.ws_server._registry._sessions
    session = next(iter(sessions.values()))
    assert session is not None
    assert set(session.permissions) == set(LEGACY_PERMISSIONS)
    await ws.close()


async def test_rejected_message_does_not_reset_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    from pocketdesk.input.base import Injectors

    server = PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=None,
        idle_timeout=0.05,
    )
    await server.start()
    try:
        async with ClientSession() as client:
            token = await asyncio.to_thread(server.tokens.issue, "RejectedDevice")
            record = server.tokens.lookup(token)
            if record is not None:
                server.tokens.devices._devices[record.device_id] = replace(
                    server.tokens.devices._devices[record.device_id],
                    permissions=(),
                )
            ws = await client.ws_connect(url(server, "/ws"), ssl=False)
            await ws.receive_json()  # challenge
            await ws.send_str(
                json.dumps(
                    {"t": "hello", "v": 1, "token": token, "device": "RejectedDevice"}
                )
            )
            reply = await ws.receive_json()
            assert reply["t"] == "hello_ok"
            await ws.send_str(json.dumps({"t": "move", "dx": 1, "dy": 1}))
            rejected = await ws.receive_json()
            assert rejected.get("code") == "forbidden"
            message = await asyncio.wait_for(ws.receive(), timeout=5.0)
            assert message.type is WSMsgType.CLOSE
            assert message.data == 4000
    finally:
        await server.stop()


async def test_clock_skew_keeps_credentials_and_nonce_replay_protection(
    client: ClientSession, server: PocketDeskServer
) -> None:
    store = server.tokens.devices
    private_key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    store.issue_token("SkewPhone", public_key=public_b64)
    record = next(iter(store._devices.values()))

    def payload(nonce: str, timestamp: int) -> dict[str, object]:
        data = (
            f"{record.device_id}:{nonce}:{server.server_identity.fingerprint}".encode()
        )
        return {
            "t": "hello_v2",
            "v": 2,
            "device_id": record.device_id,
            "nonce": nonce,
            "signature": base64.b64encode(private_key.sign(data)).decode(),
            "timestamp": timestamp,
        }

    skew_ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    challenge = await skew_ws.receive_json()
    await skew_ws.send_str(
        json.dumps(payload(challenge["nonce"], int(time.time()) - 1000))
    )
    reply = await skew_ws.receive_json()
    assert reply["t"] == "error"
    assert reply["code"] == "clock_skew"
    close = await asyncio.wait_for(skew_ws.receive(), timeout=5.0)
    assert close.type is WSMsgType.CLOSE
    assert close.data == 4407
    # The device record is untouched; a corrected clock connects with a new nonce.
    assert store.get(record.device_id) is not None

    good_ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    good_challenge = await good_ws.receive_json()
    await good_ws.send_str(
        json.dumps(payload(good_challenge["nonce"], int(time.time())))
    )
    hello = await good_ws.receive_json()
    assert hello["t"] == "hello_ok"
    await good_ws.close()

    # Replaying the successful nonce still fails.
    replay_ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    await replay_ws.receive_json()
    await replay_ws.send_str(
        json.dumps(payload(good_challenge["nonce"], int(time.time())))
    )
    replay = await replay_ws.receive_json()
    assert replay["code"] == "auth_failed"
    await replay_ws.close()
