"""R7 PC Devices UI/tray, audit log, pairing codes and live revoke."""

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
from pocketdesk.auth.devices import (
    TRUST_TRUSTED_ATTENDED,
    TRUST_TRUSTED_UNATTENDED,
)
from pocketdesk.auth.tokens import TokenRecord
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import encode_file_chunk
from pocketdesk.ui.tray import (
    Tray,
    TrayActions,
    format_last_seen,
    trust_label,
)

WEB_DIR = Path(__file__).parents[1] / "web"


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
    return PocketDeskServer(
        settings,
        web_dir=WEB_DIR,
        injectors=Injectors(),
        screen_source=None,
        received_dir=tmp_path / "received",
    )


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
    await ws.receive_json()  # challenge
    await ws.send_str(json.dumps(_hello_payload(server, device_id, key)))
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


def test_tray_devices_help_and_unattended_confirmation() -> None:
    assert format_last_seen(0) == "never"
    assert trust_label(TRUST_TRUSTED_UNATTENDED) == "unattended"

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
        approval_prompts=(("Pixel 8", "654321"),),
    )
    actions = TrayActions(
        show_qr=lambda: calls.append(("qr",)),
        show_pair_code=lambda: calls.append(("pair_code",)),
        disconnect=lambda digest: calls.append(("disconnect", digest)),
        revoke=lambda digest: calls.append(("revoke", digest)),
        revoke_all=lambda: calls.append(("revoke_all",)),
        set_allow_system=lambda enabled: calls.append(("system", str(enabled))),
        set_unattended=lambda digest, enabled: calls.append(
            ("unattended", digest, str(enabled))
        ),
        set_permission=lambda digest, perm, enabled: calls.append(
            ("permission", digest, perm, str(enabled))
        ),
        pause=lambda: None,
        resume=lambda: None,
        panic=lambda: None,
        quit=lambda: None,
    )
    answer = False
    tray = Tray(
        lambda: snapshot, actions, "ctrl+alt+shift+p", confirm=lambda _t: answer
    )

    tray._toggle_unattended("dev-1", True, "Pixel 8")
    assert calls == []
    answer = True
    tray._toggle_unattended("dev-1", True, "Pixel 8")
    assert calls == [("unattended", "dev-1", "True")]

    calls.clear()
    tray._permission_action("dev-1", "input.pointer", "Pixel 8")(None, None)
    assert calls == [("permission", "dev-1", "input.pointer", "False")]
    # The unattended toggle always asks for confirmation first.
    calls.clear()
    answer = False
    tray._permission_action("dev-1", "unattended", "Pixel 8")(None, None)
    assert calls == []


def test_snapshot_and_device_admin_update_trust_permissions_and_audit(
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

    assert server.set_device_unattended(record.device_id, True)
    updated = server.tokens.devices.get(record.device_id)
    assert updated is not None and updated.trust == TRUST_TRUSTED_UNATTENDED
    assert "unattended" in updated.permissions
    assert server.set_device_permission(record.device_id, "input.pointer", False)
    updated = server.tokens.devices.get(record.device_id)
    assert updated is not None and "input.pointer" not in updated.permissions

    events = [entry["event"] for entry in server.audit.read()]
    assert "unattended_changed" in events
    assert "permission_changed" in events
    raw = (tmp_path / "audit.log").read_text(encoding="utf-8")
    assert code not in raw


@pytest.mark.asyncio
async def test_pairing_code_pending_approval_snapshot_and_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    prompted: list[tuple[str, str]] = []
    server.set_approval_notifier(lambda device, code: prompted.append((device, code)))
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
                        "remember": False,
                    }
                )
            )
            pair_ok = await ws.receive_json()
            assert pair_ok["t"] == "pair_ok"
            device_id = pair_ok["device_id"]
            await ws.close()
            assert server.snapshot().pairing_code == ""

            pending_ws = await _connect_v2(client, server, device_id, key)
            for _ in range(100):
                if prompted:
                    break
                await asyncio.sleep(0.01)
            assert len(prompted) == 1 and prompted[0][0] == "Pixel 8"
            approval_code = prompted[0][1]
            prompts = server.snapshot().approval_prompts
            assert prompts == (("Pixel 8", approval_code),)

            await pending_ws.send_str(
                json.dumps({"t": "approve_request", "code": approval_code})
            )
            assert (await pending_ws.receive_json())["t"] == "session_approved"
            assert server.snapshot().approval_prompts == ()
            await pending_ws.close()

        pairing_events = await _wait_audit(server.audit, "pairing")
        assert pairing_events[0]["device"] == "Pixel 8"
        await _wait_audit(server.audit, "approval_requested")
        await _wait_audit(server.audit, "approval_granted")
        raw = (tmp_path / "audit.log").read_text(encoding="utf-8")
        assert code not in raw
        assert approval_code not in raw
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_live_revoke_closes_within_two_seconds_and_audits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    key = Ed25519PrivateKey.generate()
    record = server.tokens.devices.issue_device(
        "LostPhone", _public_b64(key), trust=TRUST_TRUSTED_UNATTENDED
    )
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
    record = server.tokens.devices.issue_device(
        "Pixel 8", _public_b64(key), trust=TRUST_TRUSTED_UNATTENDED
    )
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
