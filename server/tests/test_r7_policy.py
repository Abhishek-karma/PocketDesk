"""R7 live permission/trust policy enforcement and v2 permission denials."""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import time
from pathlib import Path
from typing import Any

import pytest
from aiohttp import ClientSession, WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.auth.devices import (
    LEGACY_PERMISSIONS,
    TRUST_TRUSTED_ATTENDED,
    TRUST_TRUSTED_UNATTENDED,
)
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import encode_file_chunk
from pocketdesk.screen.capture import CapturedFrame, RawCapture

WEB_DIR = Path(__file__).parents[1] / "web"


class FakeScreen:
    def __init__(self) -> None:
        self.closed = False

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        width, height = 64, 32
        return RawCapture(
            bgra=bytes([32, 32, 32, 255]) * (width * height),
            width=width,
            height=height,
            left=0,
            top=0,
            monitor_width=width,
            monitor_height=height,
            desktop_width=width,
            desktop_height=height,
            monitors=1,
            cursor=None,
        )

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        return CapturedFrame(
            jpeg=b"\xff\xd8fake",
            width=raw.width,
            height=raw.height,
            left=raw.left,
            top=raw.top,
            monitor_width=raw.monitor_width,
            monitor_height=raw.monitor_height,
            desktop_width=raw.desktop_width,
            desktop_height=raw.desktop_height,
            monitors=raw.monitors,
        )

    def close(self) -> None:
        self.closed = True


def _make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    screen_source: FakeScreen | None = None,
    allow_system_actions: bool = False,
) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
        allow_system_actions=allow_system_actions,
    )
    return PocketDeskServer(
        settings,
        web_dir=WEB_DIR,
        injectors=Injectors(),
        screen_source=screen_source,
        received_dir=tmp_path / "received",
    )


def _public_b64(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes_raw()).decode()


async def _connect(
    client: ClientSession,
    server: PocketDeskServer,
    *,
    permissions: tuple[str, ...] = LEGACY_PERMISSIONS,
    trust: str = TRUST_TRUSTED_ATTENDED,
) -> tuple[Any, str]:
    key = Ed25519PrivateKey.generate()
    record = server.tokens.devices.issue_device(
        "Phone", _public_b64(key), trust=trust, permissions=permissions
    )
    ws = await client.ws_connect(f"https://127.0.0.1:{server.port}/ws", ssl=False)
    await ws.receive_json()  # challenge
    nonce = secrets.token_hex(8)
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
    return ws, record.device_id


async def _recv_type(ws: Any, message_type: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        message = await asyncio.wait_for(ws.receive(), timeout=max(0.01, remaining))
        if message.type is WSMsgType.TEXT:
            data = json.loads(message.data)
            if data.get("t") == message_type:
                return data
        if message.type is WSMsgType.CLOSE:
            raise AssertionError(f"closed {message.data} while waiting {message_type}")


@pytest.mark.asyncio
async def test_v2_permission_denied_for_every_feature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(
        tmp_path, monkeypatch, screen_source=FakeScreen(), allow_system_actions=True
    )
    await server.start()
    try:
        async with ClientSession() as client:
            ws, _ = await _connect(client, server, permissions=())
            messages = [
                {"t": "move", "dx": 1, "dy": 1},
                {"t": "text", "s": "x"},
                {"t": "media", "a": "playpause"},
                {"t": "system", "a": "lock"},
                {"t": "screen_start"},
                {"t": "file_begin", "id": "u1", "name": "a.txt", "size": 1},
            ]
            for message in messages:
                await ws.send_str(json.dumps(message))
                reply = await ws.receive_json()
                assert reply["code"] == "forbidden", message
                assert reply["msg"] == "permission denied"
            assert server.injectors.mouse.calls == []
            assert server.injectors.keyboard.calls == []
            assert server.injectors.media.calls == []
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_live_permission_change_pushes_and_applies_immediately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, allow_system_actions=True)
    await server.start()
    try:
        async with ClientSession() as client:
            ws, device_id = await _connect(
                client, server, permissions=("input.pointer",)
            )
            await ws.send_str(json.dumps({"t": "move", "dx": 2, "dy": 0}))
            await ws.send_str(json.dumps({"t": "system", "a": "lock"}))
            denied = await ws.receive_json()
            assert denied["code"] == "forbidden"

            assert server.set_device_permission(device_id, "input.pointer", False)
            assert server.set_device_permission(device_id, "input.system", True)
            pushed = await _recv_type(ws, "permissions")
            assert "input.system" in pushed["permissions"]
            assert "input.pointer" not in pushed["permissions"]
            trust = await _recv_type(ws, "trust_changed")
            assert trust["trust"] == TRUST_TRUSTED_ATTENDED
            assert "input.system" in trust["permissions"]

            await ws.send_str(json.dumps({"t": "move", "dx": 3, "dy": 0}))
            assert (await _recv_type(ws, "error"))["code"] == "forbidden"
            await ws.send_str(json.dumps({"t": "system", "a": "lock"}))
            await ws.send_str(json.dumps({"t": "ping", "n": 5}))
            assert await ws.receive_json() == {"t": "pong", "n": 5}
            assert ("system", "lock") in server.injectors.media.calls
            await ws.close()
    finally:
        await server.stop()
    events = [entry["event"] for entry in server.audit.read()]
    assert events.count("permission_changed") >= 2


@pytest.mark.asyncio
async def test_removing_screen_view_stops_active_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, screen_source=FakeScreen())
    await server.start()
    try:
        async with ClientSession() as client:
            ws, device_id = await _connect(client, server)
            await ws.send_str(
                json.dumps(
                    {
                        "t": "screen_start",
                        "fps": 5,
                        "quality": 40,
                        "scale": 1.0,
                        "monitor": 1,
                    }
                )
            )
            info = await _recv_type(ws, "screen_info")
            assert info["w"] == 64
            assert server.set_device_permission(device_id, "screen.view", False)
            await _recv_type(ws, "permissions")
            await _recv_type(ws, "trust_changed")
            for _ in range(100):
                session = next(iter(server.ws_server._registry.sessions()))
                if session.screen.streamer is None and not session.streaming:
                    break
                await asyncio.sleep(0.01)
            assert session.screen.streamer is None
            assert session.streaming is False
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_removing_files_upload_cancels_partial_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        async with ClientSession() as client:
            ws, device_id = await _connect(client, server)
            await ws.send_str(
                json.dumps({"t": "file_begin", "id": "u1", "name": "a.txt", "size": 10})
            )
            await ws.send_bytes(encode_file_chunk("u1", b"hello"))
            assert (await ws.receive_json())["t"] == "file_progress"
            received = tmp_path / "received"
            parts = list(received.glob("*.part"))
            assert len(parts) == 1

            assert server.set_device_permission(device_id, "files.upload", False)
            await _recv_type(ws, "permissions")
            await _recv_type(ws, "trust_changed")
            for _ in range(100):
                if not list(received.glob("*.part")):
                    break
                await asyncio.sleep(0.01)
            assert list(received.glob("*.part")) == []
            session = next(iter(server.ws_server._registry.sessions()))
            assert session.files.service.active_ids() == ()

            await ws.send_bytes(encode_file_chunk("u1", b"world"))
            reply = await _recv_type(ws, "error")
            assert reply["code"] == "forbidden"
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_v1_system_keeps_server_cap_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, allow_system_actions=True)
    await server.start()
    try:
        token = server.tokens.issue("Legacy")
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()  # challenge
            await ws.send_str(
                json.dumps({"t": "hello", "v": 1, "token": token, "device": "Legacy"})
            )
            assert (await ws.receive_json())["t"] == "hello_ok"
            await ws.send_str(json.dumps({"t": "system", "a": "lock"}))
            await ws.send_str(json.dumps({"t": "ping", "n": 3}))
            assert await ws.receive_json() == {"t": "pong", "n": 3}
            assert ("system", "lock") in server.injectors.media.calls
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_trusted_unattended_without_permission_needs_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    key = Ed25519PrivateKey.generate()
    record = server.tokens.devices.issue_device(
        "Phone", _public_b64(key), trust=TRUST_TRUSTED_UNATTENDED
    )
    server.tokens.devices.set_permissions(
        record.device_id, tuple(p for p in record.permissions if p != "unattended")
    )
    await server.start()
    try:
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()
            nonce = secrets.token_hex(8)
            data = (
                f"{record.device_id}:{nonce}:{server.server_identity.fingerprint}"
            ).encode()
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
            assert reply.get("pending") is True
            await ws.send_str(json.dumps({"t": "move", "dx": 1, "dy": 1}))
            assert (await ws.receive_json())["code"] == "not_approved"
            await ws.close()
    finally:
        await server.stop()
