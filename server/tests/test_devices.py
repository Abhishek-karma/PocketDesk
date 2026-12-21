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

WEB_DIR = Path(__file__).parents[1] / "web"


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
        web_dir=WEB_DIR,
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
