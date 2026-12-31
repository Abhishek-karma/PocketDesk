"""PC Devices UI/tray, audit log, pairing codes and live revoke."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import Any

import pytest
from aiohttp import ClientSession, WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer, ServerSnapshot
from pocketdesk.auth.audit import AuditLog
from pocketdesk.auth.devices import TRUST_TRUSTED_ATTENDED
from pocketdesk.auth.tokens import TokenRecord
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import encode_file_chunk
from pocketdesk.ui.tray import (
    DEVICE_PERMISSIONS,
    Tray,
    TrayActions,
    format_last_seen,
    trust_label,
)


def _make_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    server = PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=None,
        received_dir=tmp_path / "received",
    )
    server.approvals.on_request = lambda pending: server.approvals.respond(
        pending.request_id, True
    )
    return server


def _public_b64(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes_raw()).decode()


def _hello_payload(
    server: PocketDeskServer,
    device_id: str,
    key: Ed25519PrivateKey,
    nonce: str | None = None,
) -> dict[str, object]:
    value = nonce or secrets.token_hex(8)
    data = f"{device_id}:{value}:{server.server_identity.fingerprint}".encode()
    return {
        "t": "hello_v2",
        "v": 2,
        "device_id": device_id,
        "nonce": value,
        "signature": base64.b64encode(key.sign(data)).decode(),
        "timestamp": int(time.time()),
    }


async def _connect_v2(
    client: ClientSession,
    server: PocketDeskServer,
    device_id: str,
    key: Ed25519PrivateKey,
) -> Any:
    ws = await client.ws_connect(f"https://127.0.0.1:{server.port}/ws", ssl=False)
    challenge = await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps(_hello_payload(server, device_id, key, nonce=challenge["nonce"]))
    )
    reply = await ws.receive_json()
    assert reply["t"] == "hello_ok"
    return ws


async def _wait_close(ws: Any, timeout: float = 5.0) -> int:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        message = await asyncio.wait_for(ws.receive(), timeout=max(0.01, remaining))
        if message.type is WSMsgType.CLOSE:
            assert isinstance(message.data, int)
            return message.data


async def _wait_audit(
    audit: AuditLog, event: str, count: int = 1
) -> list[dict[str, object]]:
    for _ in range(100):
        entries = [e for e in audit.read() if e.get("event") == event]
        if len(entries) >= count:
            return entries
        await asyncio.sleep(0.01)
    raise AssertionError(f"missing audit event {event}")


def test_audit_log_writes_events_without_secrets(tmp_path: Path) -> None:
    audit = AuditLog(tmp_path / "audit.log", FakeClock())
    audit.record(
        "pairing",
        code="123456",
        token="secret-token",
        text="typed",
        device="Pixel 8",
        device_id="dev-1",
    )
    entries = audit.read()
    assert len(entries) == 1
    assert entries[0]["event"] == "pairing"
    assert entries[0]["device"] == "Pixel 8"
    assert entries[0]["device_id"] == "dev-1"
    assert "code" not in entries[0] and "token" not in entries[0]
    raw = (tmp_path / "audit.log").read_text(encoding="utf-8")
    for secret in ("123456", "secret-token", "typed"):
        assert secret not in raw


def test_tray_devices_help_and_permission_actions() -> None:
    assert format_last_seen(0) == "never"
    assert trust_label(TRUST_TRUSTED_ATTENDED) == "trusted (attended)"

    calls: list[tuple[str, ...]] = []
    record = TokenRecord(
        "dev-1",
        "Pixel 8",
        1.0,
        2.0,
        True,
        "dev-1",
        ("input.pointer",),
        TRUST_TRUSTED_ATTENDED,
    )
    snapshot = ServerSnapshot(
        paused=False,
        allow_system_actions=False,
        paired=(record,),
        connected=(),
        pairing_code="123456",
    )
    actions = TrayActions(
        show_qr=lambda: calls.append(("qr",)),
        show_pair_code=lambda: calls.append(("pair_code",)),
        disconnect=lambda digest: calls.append(("disconnect", digest)),
        revoke=lambda digest: calls.append(("revoke", digest)),
        revoke_all=lambda: calls.append(("revoke_all",)),
        set_allow_system=lambda enabled: calls.append(("system", str(enabled))),
        set_permission=lambda digest, perm, enabled: calls.append(
            ("permission", digest, perm, str(enabled))
        ),
        pause=lambda: None,
        resume=lambda: None,
        panic=lambda: None,
        quit=lambda: None,
    )
    tray = Tray(lambda: snapshot, actions, "ctrl+alt+shift+p")

    tray._permission_action("dev-1", "input.pointer", "Pixel 8")(None, None)
    assert calls == [("permission", "dev-1", "input.pointer", "False")]
    calls.clear()
    tray._permission_action("dev-1", "screen.view", "Pixel 8")(None, None)
    assert calls == [("permission", "dev-1", "screen.view", "True")]


def test_snapshot_and_device_admin_update_permissions_and_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    record = server.tokens.devices.issue_device(
        "Pixel 8", _public_b64(Ed25519PrivateKey.generate())
    )
    snapshot = server.snapshot()
    assert snapshot.paired[0].hash == record.device_id
    assert snapshot.paired[0].device_id == record.device_id
    assert snapshot.paired[0].trust == TRUST_TRUSTED_ATTENDED
    assert "unattended" not in snapshot.paired[0].permissions

    code = server.show_pairing_code()
    assert len(code) == 6 and code.isdigit()
    assert server.snapshot().pairing_code == code
    assert server.show_pairing_code() != code
    assert server.pairing.consume_pair(server.snapshot().pairing_code, "10.0.0.1")
    assert server.snapshot().pairing_code == ""

    assert server.set_device_permission(record.device_id, "input.pointer", False)
    updated = server.tokens.devices.get(record.device_id)
    assert updated is not None and "input.pointer" not in updated.permissions

    # Token-paired (QR) devices expose token_hash as snapshot.paired[].hash;
    # toggling permissions with that digest must also work.
    token = server.tokens.issue(
        "QR Phone", public_key=_public_b64(Ed25519PrivateKey.generate())
    )
    token_rec = server.tokens.lookup(token)
    assert token_rec is not None
    assert token_rec.hash != token_rec.device_id
    assert server.set_device_permission(token_rec.hash, "input.system", True)
    assert server.set_device_permission(token_rec.hash, "audio.listen", True)
    assert server.set_device_permission(token_rec.hash, "files.download", True) is False
    assert "files.download" not in DEVICE_PERMISSIONS
    qr_updated = server.tokens.devices.get(token_rec.device_id)
    assert qr_updated is not None
    assert "input.system" in qr_updated.permissions
    assert "audio.listen" in qr_updated.permissions

    events = [entry["event"] for entry in server.audit.read()]
    assert "permission_changed" in events
    raw = (tmp_path / "audit.log").read_text(encoding="utf-8")
    assert code not in raw


@pytest.mark.asyncio
async def test_pairing_code_snapshot_and_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        code = server.show_pairing_code()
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
                        "code": code,
                        "device": "Pixel 8",
                        "device_key": _public_b64(key),
                        "alg": "ed25519",
                    }
                )
            )
            pair_ok = await ws.receive_json()
            assert pair_ok["t"] == "pair_ok"
            await ws.close()
            assert server.snapshot().pairing_code == ""

        pairing_events = await _wait_audit(server.audit, "pairing")
        assert pairing_events[0]["device"] == "Pixel 8"
        raw = (tmp_path / "audit.log").read_text(encoding="utf-8")
        assert code not in raw
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_live_revoke_closes_within_two_seconds_and_audits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    key = Ed25519PrivateKey.generate()
    record = server.tokens.devices.issue_device("LostPhone", _public_b64(key))
    await server.start()
    try:
        async with ClientSession() as client:
            ws = await _connect_v2(client, server, record.device_id, key)
            start = time.monotonic()
            server.request_revoke(record.device_id)
            assert await _wait_close(ws, timeout=2.0) == 4401
            assert time.monotonic() - start < 2.0

            reply_ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await reply_ws.receive_json()
            await reply_ws.send_str(
                json.dumps(_hello_payload(server, record.device_id, key))
            )
            reply = await reply_ws.receive_json()
            assert reply["code"] == "auth_failed"
            await reply_ws.close()

        revoked = await _wait_audit(server.audit, "revoked")
        assert revoked[0]["device"] == "LostPhone"
        events = [entry["event"] for entry in server.audit.read()]
        assert "session_start" in events
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_revoke_all_and_file_saved_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    key = Ed25519PrivateKey.generate()
    record = server.tokens.devices.issue_device("Pixel 8", _public_b64(key))
    await server.start()
    try:
        async with ClientSession() as client:
            ws = await _connect_v2(client, server, record.device_id, key)
            marker = b"CANARY-upload-content"
            digest = hashlib.sha256(marker).hexdigest()
            await ws.send_str(
                json.dumps(
                    {
                        "t": "file_begin",
                        "id": "u1",
                        "name": "note.txt",
                        "size": len(marker),
                    }
                )
            )
            await ws.send_bytes(encode_file_chunk("u1", marker))
            assert (await ws.receive_json())["t"] == "file_progress"
            await ws.send_str(
                json.dumps({"t": "file_end", "id": "u1", "sha256": digest})
            )
            assert (await ws.receive_json())["t"] == "file_ok"
            saved = await _wait_audit(server.audit, "file_saved")
            assert saved[0]["file"] == "note.txt"
            assert saved[0]["device"] == "Pixel 8"
            raw = (tmp_path / "audit.log").read_text(encoding="utf-8")
            assert marker.decode() not in raw

            server.request_revoke_all()
            assert await _wait_close(ws, timeout=2.0) == 4401
        await _wait_audit(server.audit, "revoked_all")
        assert server.tokens.devices.all() == ()
    finally:
        await server.stop()
