"""R7 unattended session policy: limits, idle list, desktop gate and close."""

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
    TRUST_TRUSTED_ATTENDED,
    TRUST_TRUSTED_UNATTENDED,
    DeviceStore,
)
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors

WEB_DIR = Path(__file__).parents[1] / "web"


def _make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    idle: float = 5.0,
    max_s: float = 100.0,
) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    # Override after validation so tests can use short real-time limits.
    object.__setattr__(settings, "unattended_idle_timeout_s", idle)
    object.__setattr__(settings, "unattended_session_max_s", max_s)
    return PocketDeskServer(
        settings,
        web_dir=WEB_DIR,
        injectors=Injectors(),
        screen_source=None,
    )


async def _connect(
    client: ClientSession,
    server: PocketDeskServer,
    *,
    trust: str = TRUST_TRUSTED_UNATTENDED,
) -> tuple[Any, str]:
    key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    record = server.tokens.devices.issue_device("Phone", public_b64, trust=trust)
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


async def _wait_close(ws, timeout: float = 3.0) -> int:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        message = await asyncio.wait_for(ws.receive(), timeout=max(0.01, remaining))
        if message.type is WSMsgType.CLOSE:
            assert isinstance(message.data, int)
            return message.data


def test_unattended_defaults_and_cannot_be_disabled(tmp_path: Path) -> None:
    settings = Settings(config_dir=tmp_path)
    assert settings.unattended_idle_timeout_s == 900
    assert settings.unattended_session_max_s == 7 * 24 * 3600
    with pytest.raises(ValueError):
        Settings(config_dir=tmp_path, unattended_idle_timeout_s=0)
    with pytest.raises(ValueError):
        Settings(config_dir=tmp_path, unattended_session_max_s=0)


def test_unattended_off_by_default_and_toggle_syncs_permission(
    tmp_path: Path,
) -> None:
    store = DeviceStore(tmp_path / "devices.json", FakeClock())
    record = store.issue_device("Phone", "public-key")
    assert record.trust == TRUST_TRUSTED_ATTENDED
    assert "unattended" not in record.permissions

    closed: list[str] = []
    store.unattended_off_hook = closed.append
    assert store.set_trust(record.device_id, TRUST_TRUSTED_UNATTENDED)
    enabled = store.get(record.device_id)
    assert enabled is not None
    assert enabled.trust == TRUST_TRUSTED_UNATTENDED
    assert "unattended" in enabled.permissions
    assert closed == []

    assert store.set_trust(record.device_id, TRUST_TRUSTED_ATTENDED)
    disabled = store.get(record.device_id)
    assert disabled is not None
    assert disabled.trust == TRUST_TRUSTED_ATTENDED
    assert "unattended" not in disabled.permissions
    assert closed == [record.device_id]

    # The change persists across a reload.
    reloaded = DeviceStore(tmp_path / "devices.json", FakeClock())
    assert reloaded.get(record.device_id).trust == TRUST_TRUSTED_ATTENDED


@pytest.mark.asyncio
async def test_unattended_session_gets_configured_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, idle=4.0, max_s=60.0)
    await server.start()
    try:
        async with ClientSession() as client:
            ws, _device_id = await _connect(client, server)
            session = next(iter(server.ws_server._registry._sessions.values()))
            assert session.unattended is True
            assert session.pending_approval is False
            assert session.idle_timeout_s == 4.0
            assert session.expires_at - session.granted_at == 60.0
            await ws.send_str(json.dumps({"t": "ping", "n": 1}))
            assert await ws.receive_json() == {"t": "pong", "n": 1}
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_heartbeat_does_not_extend_idle_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, idle=0.5, max_s=100.0)
    await server.start()
    try:
        async with ClientSession() as client:
            ws, _device_id = await _connect(client, server)
            for n in range(6):
                await ws.send_str(json.dumps({"t": "ping", "n": n}))
                assert (await ws.receive_json())["t"] == "pong"
                await asyncio.sleep(0.06)
            assert await _wait_close(ws) == 4000
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_heartbeat_does_not_extend_absolute_expiry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, idle=5.0, max_s=0.6)
    await server.start()
    try:
        async with ClientSession() as client:
            ws, _device_id = await _connect(client, server)
            for n in range(5):
                await ws.send_str(json.dumps({"t": "ping", "n": n}))
                assert (await ws.receive_json())["t"] == "pong"
                await asyncio.sleep(0.08)
            assert await _wait_close(ws) == 4401
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_passive_viewer_screen_acks_do_not_reset_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, idle=0.5, max_s=100.0)
    await server.start()
    try:
        async with ClientSession() as client:
            ws, _device_id = await _connect(client, server)
            for seq in range(6):
                await ws.send_str(json.dumps({"t": "screen_ack", "seq": seq}))
                await asyncio.sleep(0.05)
            assert await _wait_close(ws) == 4000
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_accepted_input_resets_idle_but_absolute_still_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, idle=0.4, max_s=1.0)
    await server.start()
    try:
        async with ClientSession() as client:
            ws, _device_id = await _connect(client, server)
            for _ in range(16):
                await ws.send_str(json.dumps({"t": "move", "dx": 1, "dy": 0}))
                await asyncio.sleep(0.05)
            # Activity kept the session past the 0.4 s idle timeout; the idle
            # timer would fire around 1.2 s, so the 1.0 s absolute limit
            # closes it first with 4401.
            assert await _wait_close(ws) == 4401
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_no_active_desktop_refuses_input_and_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    server.ws_server._desktop_available = False
    await server.start()
    try:
        async with ClientSession() as client:
            ws, _device_id = await _connect(client, server)
            await ws.send_str(json.dumps({"t": "move", "dx": 4, "dy": 0}))
            assert (await ws.receive_json())["code"] == "not_available"
            await ws.send_str(json.dumps({"t": "screen_start"}))
            assert (await ws.receive_json())["code"] == "not_available"
            assert server.injectors.mouse.calls == []
            # Status traffic still works while no desktop is active.
            await ws.send_str(json.dumps({"t": "ping", "n": 4}))
            assert await ws.receive_json() == {"t": "pong", "n": 4}
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_turning_unattended_off_closes_live_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        async with ClientSession() as client:
            ws, device_id = await _connect(client, server)
            assert server.tokens.devices.set_trust(device_id, TRUST_TRUSTED_ATTENDED)
            assert await _wait_close(ws, timeout=2.0) == 4401
            record = server.tokens.devices.get(device_id)
            assert record is not None
            assert record.trust == TRUST_TRUSTED_ATTENDED
            assert "unattended" not in record.permissions
    finally:
        await server.stop()
