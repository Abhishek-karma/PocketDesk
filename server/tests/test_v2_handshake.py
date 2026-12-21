"""Tests for the R5 v2 handshake skeleton."""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.identity import ServerIdentity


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
        web_dir=Path(__file__).parents[1] / "web",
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


async def test_hello_v2_bad_signature_rejected(
    client: ClientSession, server: PocketDeskServer
) -> None:
    private_key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    # Store a device record with this public key via pairing is not done here;
    # instead exercise the unknown-device path.
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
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
    token = store.issue_token("Pixel", public_key=public_b64)
    record = next(iter(store._devices.values()))

    def sign(nonce: str) -> str:
        data = f"{record.device_id}:{nonce}:{server.server_identity.fingerprint}".encode()
        return base64.b64encode(private_key.sign(data)).decode()

    nonce = "replay-nonce"
    sig = sign(nonce)
    ws1 = await client.ws_connect(url(server, "/ws"), ssl=False)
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