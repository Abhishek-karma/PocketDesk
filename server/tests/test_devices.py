"""Device store: legacy token migration, rollback, revoke and throttling."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.app import PocketDeskServer
from pocketdesk.auth.devices import (
    LAST_SEEN_SAVE_INTERVAL_S,
    LEGACY_PERMISSIONS,
    DeviceStore,
    token_hash,
)
from pocketdesk.auth.tokens import TokenStore
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.transport.discovery import Discovery


def test_migrates_tokens_json_to_device_records(tmp_path: Path) -> None:
    clock = FakeClock()
    legacy = tmp_path / "tokens.json"
    token_a = "legacy-token-a"
    token_b = "legacy-token-b"
    raw = json.dumps(
        {
            token_hash(token_a): {
                "hash": token_hash(token_a),
                "device": "Pixel 8",
                "created": 100.0,
                "last_seen": 120.0,
                "first_used": True,
            },
            token_hash(token_b): {
                "hash": token_hash(token_b),
                "device": "Old Phone",
                "created": 50.0,
                "last_seen": 50.0,
                "first_used": False,
            },
        },
        indent=2,
    )
    legacy.write_text(raw, encoding="utf-8")

    store = DeviceStore(tmp_path / "devices.json", clock)
    devices = {record.name: record for record in store.all()}
    assert set(devices) == {"Pixel 8", "Old Phone"}
    legacy_a = devices["Pixel 8"]
    assert len(legacy_a.device_id) == 32
    assert len({record.device_id for record in store.all()}) == 2
    assert legacy_a.token_hash == token_hash(token_a)
    assert legacy_a.public_key is None
    assert legacy_a.permissions == LEGACY_PERMISSIONS
    assert legacy_a.trust == "trusted_attended"
    assert legacy_a.created == 100.0
    assert legacy_a.last_seen == 120.0
    assert legacy_a.first_used is True
    assert devices["Old Phone"].first_used is False

    # v1 token auth keeps working after migration.
    record, first_use = store.authenticate_token(token_b)
    assert record is not None and record.name == "Old Phone"
    assert first_use is True
    assert store.lookup_token("wrong") is None

    payload = (tmp_path / "devices.json").read_text(encoding="utf-8")
    assert token_a not in payload and token_b not in payload
    assert token_hash(token_a) in payload
    assert not (tmp_path / "devices.json.tmp").exists()
    # Rollback: the old tokens.json is untouched and still readable.
    assert legacy.read_text(encoding="utf-8") == raw
    assert token_hash(token_a) in json.loads(raw)
    assert TokenStore(legacy, clock).lookup(token_a) is not None


def test_migration_is_idempotent_and_revocation_survives(tmp_path: Path) -> None:
    clock = FakeClock()
    legacy = tmp_path / "tokens.json"
    token = "legacy-token"
    legacy.write_text(
        json.dumps(
            {
                token_hash(token): {
                    "hash": token_hash(token),
                    "device": "Pixel 8",
                    "created": 1.0,
                    "last_seen": 2.0,
                }
            }
        ),
        encoding="utf-8",
    )
    first = DeviceStore(tmp_path / "devices.json", clock)
    record = first.all()[0]
    assert first.revoke(record.device_id) is True
    assert first.all() == ()

    second = DeviceStore(tmp_path / "devices.json", clock)
    assert second.all() == ()
    assert second.authenticate_token(token) == (None, False)
    # The legacy file is still present and unchanged for rollback.
    assert legacy.exists()


def test_revoke_removes_device_and_token(tmp_path: Path) -> None:
    clock = FakeClock()
    hooks: list[str] = []
    store = DeviceStore(tmp_path / "devices.json", clock)
    store.revoke_hook = hooks.append
    token_a = store.issue_token("Phone A")
    token_b = store.issue_token("Phone B")
    first = store.lookup_token(token_a)
    assert first is not None
    assert store.revoke(first.device_id) is True
    assert store.revoke(first.device_id) is False
    assert store.lookup_token(token_a) is None
    assert hooks == [token_hash(token_a)]

    reloaded = DeviceStore(tmp_path / "devices.json", clock)
    assert [record.name for record in reloaded.all()] == ["Phone B"]
    assert reloaded.lookup_token(token_b) is not None
    assert reloaded.lookup_token(token_a) is None
    reloaded.revoke_all()
    assert reloaded.all() == ()
    assert DeviceStore(tmp_path / "devices.json", clock).all() == ()


def test_last_seen_writes_are_throttled(tmp_path: Path) -> None:
    clock = FakeClock()
    path = tmp_path / "devices.json"
    store = DeviceStore(path, clock)
    token = store.issue_token("Pixel 8")
    store.authenticate_token(token)  # first use is always persisted
    persisted = json.loads(path.read_text(encoding="utf-8"))
    device_id = next(iter(persisted["devices"]))
    saved_last_seen = persisted["devices"][device_id]["last_seen"]

    clock.advance(1.0)
    updated, first_use = store.authenticate_token(token)
    assert updated is not None and first_use is False
    assert updated.last_seen == clock.now()
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["devices"][device_id]["last_seen"] == saved_last_seen

    clock.advance(LAST_SEEN_SAVE_INTERVAL_S)
    store.authenticate_token(token)
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["devices"][device_id]["last_seen"] == clock.now()


async def test_migrated_device_connects_with_v1_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    token = "legacy-paired-token"
    legacy = tmp_path / "tokens.json"
    legacy.write_text(
        json.dumps(
            {
                token_hash(token): {
                    "hash": token_hash(token),
                    "device": "Pixel 8",
                    "created": 10.0,
                    "last_seen": 20.0,
                    "first_used": True,
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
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
    )
    await server.start()
    try:
        assert legacy.exists()
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()  # challenge
            with caplog.at_level(logging.INFO):
                await ws.send_str(
                    json.dumps(
                        {
                            "t": "hello",
                            "v": 1,
                            "token": token,
                            "device": "Pixel 8",
                        }
                    )
                )
                reply = await ws.receive_json()
            assert reply["t"] == "hello_ok"
            assert token not in caplog.text
            records = server.tokens.all()
            assert len(records) == 1 and records[0].device == "Pixel 8"

            server.tokens.revoke_hash(token_hash(token))
            close = await asyncio.wait_for(ws.receive(), timeout=5.0)
            assert close.type is WSMsgType.CLOSE and close.data == 4401
    finally:
        await server.stop()


async def test_rename_device_persists_and_two_devices_reconnect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import base64
    import time

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    server = PocketDeskServer(settings, injectors=Injectors(), screen_source=None)
    server.approvals.on_request = lambda pending: server.approvals.respond(
        pending.request_id, True
    )
    await server.start()
    fp = server.server_identity.fingerprint

    def gen_key() -> tuple[Ed25519PrivateKey, str]:
        priv = Ed25519PrivateKey.generate()
        pub = base64.b64encode(
            priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        ).decode("ascii")
        return priv, pub

    async def connect_v2(
        client: ClientSession, device_id: str, priv: Ed25519PrivateKey
    ) -> tuple[object, dict[str, object]]:
        ws = await client.ws_connect(f"https://127.0.0.1:{server.port}/ws", ssl=False)
        ch = await ws.receive_json()
        sig = base64.b64encode(
            priv.sign(f"{device_id}:{ch['nonce']}:{fp}".encode())
        ).decode("ascii")
        await ws.send_str(
            json.dumps(
                {
                    "t": "hello_v2",
                    "v": 2,
                    "device_id": device_id,
                    "nonce": ch["nonce"],
                    "signature": sig,
                    "timestamp": int(time.time()),
                }
            )
        )
        return ws, await ws.receive_json()

    try:
        async with ClientSession() as client:
            k1, p1 = gen_key()
            k2, p2 = gen_key()
            # Pair device 1 via QR, connect it
            r1 = await (
                await client.post(
                    f"https://127.0.0.1:{server.port}/pair",
                    ssl=False,
                    json={
                        "code": server.pairing.current_code(),
                        "device": "Pixel 8",
                        "public_key": p1,
                    },
                )
            ).json()
            ws1, h1 = await connect_v2(client, r1["device_id"], k1)
            assert h1["t"] == "hello_ok"

            # Pair device 2 via manual code, connect it
            code2 = server.show_pairing_code()
            ws_pair = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws_pair.receive_json()
            await ws_pair.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": code2,
                        "device": "Galaxy S24",
                        "device_key": p2,
                        "alg": "ed25519",
                    }
                )
            )
            r2 = await ws_pair.receive_json()
            await ws_pair.close()
            assert r2["t"] == "pair_ok"

            ws2, h2 = await connect_v2(client, r2["device_id"], k2)
            assert h2["t"] == "hello_ok"
            assert {c.device for c in server.ws_server.client_snapshot()} == {
                "Pixel 8",
                "Galaxy S24",
            }

            # Rename device 1 live and confirm both live snapshot and disk update
            assert server.rename_device(r1["device_id"], "Work Pixel 8") is True
            assert server.rename_device(r1["device_id"], "   ") is False
            assert {c.device for c in server.ws_server.client_snapshot()} == {
                "Work Pixel 8",
                "Galaxy S24",
            }
            reloaded = DeviceStore(tmp_path / "devices.json", server.clock)
            assert {d.name for d in reloaded.all()} == {"Work Pixel 8", "Galaxy S24"}

            # Close device 1 and reconnect while device 2 stays connected
            await ws1.close()  # type: ignore[attr-defined]
            await asyncio.sleep(0.05)
            ws1b, h1b = await connect_v2(client, r1["device_id"], k1)
            assert h1b["t"] == "hello_ok"
            await ws1b.close()  # type: ignore[attr-defined]
            await ws2.close()  # type: ignore[attr-defined]
    finally:
        await server.stop()
