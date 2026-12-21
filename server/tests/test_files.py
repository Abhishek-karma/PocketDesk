"""File transfer security and integration tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.app import PocketDeskServer
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.files.transfer import (
    FileTransferService,
    TransferError,
    executable_allowed,
    sanitize_filename,
)
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import (
    MAX_CHUNK_BYTES,
    encode_file_chunk,
)
from pocketdesk.transport.discovery import Discovery


def make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    **kwargs: object,
) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    kwargs.setdefault("injectors", Injectors())
    kwargs.setdefault("screen_source", None)
    kwargs.setdefault("received_dir", tmp_path / "Received")
    return PocketDeskServer(
        settings,
        web_dir=Path(__file__).parents[1] / "web",
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.fixture
async def client() -> AsyncIterator[ClientSession]:
    async with aiohttp.ClientSession() as session:
        yield session


def url(server: PocketDeskServer, path: str = "") -> str:
    return f"https://127.0.0.1:{server.port}{path}"


async def pair_token(client: ClientSession, server: PocketDeskServer) -> str:
    response = await client.post(
        url(server, "/pair"),
        json={"code": server.pairing.current_code(), "device": "Pixel 8"},
        ssl=False,
    )
    assert response.status == 200, await response.text()
    return str((await response.json())["token"])


async def auth_ws(
    client: ClientSession, server: PocketDeskServer, token: str
) -> aiohttp.ClientWebSocketResponse:
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps({"t": "hello", "v": 1, "token": token, "device": "Pixel 8"})
    )
    assert (await ws.receive_json())["t"] == "hello_ok"
    return ws


async def wait_for_no_parts(directory: Path) -> list[Path]:
    """Wait for Windows to release deleted handle files before listing."""
    for _ in range(100):
        parts = [p for p in directory.iterdir() if p.name.endswith(".part")]
        if not parts:
            return parts
        await asyncio.sleep(0.01)
    return parts


async def receive_type(
    ws: aiohttp.ClientWebSocketResponse, message_type: str
) -> dict[str, object]:
    while True:
        message = await asyncio.wait_for(ws.receive(), timeout=5.0)
        if message.type is WSMsgType.TEXT:
            payload = json.loads(message.data)
            if payload.get("t") == message_type:
                return payload
        if message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
            raise AssertionError(f"closed before {message_type}")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_sanitizer_security_cases() -> None:
    assert sanitize_filename("../../x.txt") == "x.txt"
    assert sanitize_filename("..\\..\\secret.txt") == "secret.txt"
    assert sanitize_filename("C:\\test\\file.doc") == "file.doc"
    assert sanitize_filename("a<b>:c|d?e*f.txt") == "a_b_c_d_e_f.txt"
    assert sanitize_filename("test file.txt") == "test file.txt"
    with pytest.raises(ValueError):
        sanitize_filename("CON.txt")
    with pytest.raises(ValueError):
        sanitize_filename("photo\u202egnp.exe")
    long_name = sanitize_filename("a" * 300 + ".txt")
    assert len(long_name.encode("utf-8")) <= 255
    assert long_name.endswith(".txt")
    assert executable_allowed("payload.exe", False) is False
    assert executable_allowed("payload.exe", True) is True
    assert executable_allowed("document.pdf", False) is True


def test_service_limits(tmp_path: Path) -> None:
    settings = Settings(config_dir=tmp_path, max_file_size_bytes=10)
    service = FileTransferService(settings, tmp_path / "Received")
    service.begin("a", "a.txt", 5)
    with pytest.raises(TransferError) as exc:
        service.begin("a", "b.txt", 1)
    assert exc.value.code == "duplicate_id"
    service.begin("b", "b.txt", 1)
    with pytest.raises(TransferError) as exc:
        service.begin("c", "c.txt", 1)
    assert exc.value.code == "forbidden"
    with pytest.raises(TransferError) as exc:
        service.begin("d", "d.txt", 99)
    assert exc.value.code == "too_large"
    service.cleanup_all()


async def test_upload_success_and_notification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    received: list[tuple[str, int]] = []
    instance.set_file_notifier(lambda name, size: received.append((name, size)))
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        data = b"hello file"
        await ws.send_str(
            json.dumps(
                {"t": "file_begin", "id": "u1", "name": "hello.txt", "size": len(data)}
            )
        )
        await ws.send_bytes(encode_file_chunk("u1", data))
        await ws.send_str(
            json.dumps({"t": "file_end", "id": "u1", "sha256": sha256(data)})
        )
        ok = await receive_type(ws, "file_ok")
        assert ok["id"] == "u1"
        assert ok["size"] == len(data)
        assert (tmp_path / "Received" / "hello.txt").read_bytes() == data
        assert received == [("hello.txt", len(data))]
        await ws.close()
    finally:
        await instance.stop()


async def test_path_traversal_stays_inside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        data = b"safe"
        await ws.send_str(
            json.dumps(
                {
                    "t": "file_begin",
                    "id": "t1",
                    "name": "../../x.txt",
                    "size": len(data),
                }
            )
        )
        await ws.send_bytes(encode_file_chunk("t1", data))
        await ws.send_str(
            json.dumps({"t": "file_end", "id": "t1", "sha256": sha256(data)})
        )
        await receive_type(ws, "file_ok")
        assert (tmp_path / "Received" / "x.txt").read_bytes() == data
        assert not (tmp_path / "x.txt").exists()
        await ws.close()
    finally:
        await instance.stop()


async def test_executable_and_reserved_names_are_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        for name in ("payload.exe", "CON.txt"):
            await ws.send_str(
                json.dumps({"t": "file_begin", "id": "x", "name": name, "size": 0})
            )
            assert (await ws.receive_json())["code"] == "forbidden"
        await ws.close()
    finally:
        await instance.stop()


async def test_bad_checksum_deletes_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        data = b"payload"
        await ws.send_str(
            json.dumps(
                {"t": "file_begin", "id": "u1", "name": "x.txt", "size": len(data)}
            )
        )
        await ws.send_bytes(encode_file_chunk("u1", data))
        await ws.send_str(json.dumps({"t": "file_end", "id": "u1", "sha256": "0" * 64}))
        assert (await receive_type(ws, "error"))["code"] == "checksum_mismatch"
        assert not (tmp_path / "Received" / "x.txt").exists()
        assert not await wait_for_no_parts(tmp_path / "Received")
        await ws.close()
    finally:
        await instance.stop()


async def test_oversized_chunk_closes_and_cleans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        await ws.send_str(
            json.dumps(
                {"t": "file_begin", "id": "u1", "name": "big.bin", "size": 200_000}
            )
        )
        oversized = (
            bytes([0x02]) + b"u1".ljust(16, b"\x00") + b"x" * (MAX_CHUNK_BYTES + 1)
        )
        await ws.send_bytes(oversized)
        close = await asyncio.wait_for(ws.receive(), timeout=5.0)
        assert close.type is WSMsgType.CLOSE
        assert close.data == 4409
        assert not await wait_for_no_parts(tmp_path / "Received")
    finally:
        await instance.stop()


async def test_cancel_and_unknown_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        await ws.send_str(
            json.dumps({"t": "file_begin", "id": "u1", "name": "x.txt", "size": 10})
        )
        await ws.send_bytes(encode_file_chunk("u1", b"abc"))
        await ws.send_str(json.dumps({"t": "file_cancel", "id": "u1"}))
        assert (await receive_type(ws, "error"))["code"] == "cancelled"
        assert not (tmp_path / "Received" / "x.txt").exists()

        await ws.send_bytes(encode_file_chunk("nope", b"abc"))
        assert (await receive_type(ws, "error"))["code"] == "bad_message"
        await ws.close()
    finally:
        await instance.stop()


async def test_size_mismatch_and_zero_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        await ws.send_str(
            json.dumps({"t": "file_begin", "id": "u1", "name": "x.txt", "size": 5})
        )
        await ws.send_bytes(encode_file_chunk("u1", b"abc"))
        await ws.send_str(
            json.dumps({"t": "file_end", "id": "u1", "sha256": sha256(b"abc")})
        )
        assert (await receive_type(ws, "error"))["code"] == "bad_message"

        await ws.send_str(
            json.dumps({"t": "file_begin", "id": "z1", "name": "empty.txt", "size": 0})
        )
        await ws.send_str(
            json.dumps({"t": "file_end", "id": "z1", "sha256": sha256(b"")})
        )
        assert (await receive_type(ws, "file_ok"))["id"] == "z1"
        assert (tmp_path / "Received" / "empty.txt").read_bytes() == b""
        await ws.close()
    finally:
        await instance.stop()


async def test_progress_and_disconnect_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    clock = FakeClock()
    instance = make_server(tmp_path, monkeypatch, clock=clock)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        await ws.send_str(
            json.dumps({"t": "file_begin", "id": "u1", "name": "x.bin", "size": 100})
        )
        await ws.send_bytes(encode_file_chunk("u1", b"a" * 40))
        progress = await receive_type(ws, "file_progress")
        assert progress["bytes"] == 40
        await ws.close()
        assert not await wait_for_no_parts(tmp_path / "Received")
    finally:
        await instance.stop()


async def test_collision_adds_suffix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        for transfer_id in ("u1", "u2"):
            data = transfer_id.encode()
            await ws.send_str(
                json.dumps(
                    {
                        "t": "file_begin",
                        "id": transfer_id,
                        "name": "same.txt",
                        "size": len(data),
                    }
                )
            )
            await ws.send_bytes(encode_file_chunk(transfer_id, data))
            await ws.send_str(
                json.dumps(
                    {
                        "t": "file_end",
                        "id": transfer_id,
                        "sha256": sha256(data),
                    }
                )
            )
            await receive_type(ws, "file_ok")
        assert (tmp_path / "Received" / "same.txt").exists()
        assert (tmp_path / "Received" / "same (1).txt").exists()
        await ws.close()
    finally:
        await instance.stop()


async def test_long_name_is_truncated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        ws = await auth_ws(client, instance, await pair_token(client, instance))
        await ws.send_str(
            json.dumps(
                {
                    "t": "file_begin",
                    "id": "l1",
                    "name": "a" * 300 + ".txt",
                    "size": 0,
                }
            )
        )
        await ws.send_str(
            json.dumps({"t": "file_end", "id": "l1", "sha256": sha256(b"")})
        )
        await receive_type(ws, "file_ok")
        files = list((tmp_path / "Received").iterdir())
        assert len(files) == 1
        assert len(files[0].name.encode("utf-8")) <= 255
        assert files[0].suffix == ".txt"
        await ws.close()
    finally:
        await instance.stop()
