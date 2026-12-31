"""System audio streaming tests using a fake capture/encoder backend."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import ClientSession, WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.audio.base import PCM_BYTES_PER_FRAME
from pocketdesk.audio.streamer import AudioStreamHandler
from pocketdesk.auth.devices import (
    DEFAULT_DEVICE_PERMISSIONS,
    LEGACY_PERMISSIONS,
    DeviceStore,
)
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import decode_audio_frame, encode_audio_frame
from pocketdesk.transport.discovery import Discovery


class FakeCapture:
    def __init__(
        self,
        *,
        frames: list[bytes] | None = None,
        fail_open: bool = False,
        fail_after: int | None = None,
        interval: float = 0.005,
    ) -> None:
        self._frames = deque(frames or [])
        self.fail_open = fail_open
        self.fail_after = fail_after
        self.interval = interval
        self.reads = 0
        self.opened = False
        self.closed = False

    def open(self) -> None:
        if self.fail_open:
            raise RuntimeError("capture open failed")
        self.opened = True

    def read_pcm(self) -> bytes:
        if self.fail_after is not None and self.reads >= self.fail_after:
            raise RuntimeError("capture read failed")
        self.reads += 1
        if self._frames:
            return self._frames.popleft()
        if self.interval:
            time.sleep(self.interval)
        return b"\x00" * PCM_BYTES_PER_FRAME

    def close(self) -> None:
        self.closed = True


class FakeEncoder:
    def __init__(self) -> None:
        self.count = 0

    def encode(self, pcm: bytes) -> bytes:
        self.count += 1
        return f"opus-{self.count}".encode()


class BackendAdapter:
    def __init__(self, capture: FakeCapture, encoder: FakeEncoder) -> None:
        self._capture = capture
        self._encoder = encoder

    def capture(self) -> FakeCapture:  # type: ignore[no-redef]
        return self._capture

    def encoder(self) -> FakeEncoder:  # type: ignore[no-redef]
        return self._encoder


def _make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: BackendAdapter | None,
) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    return PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=None,
        audio_backend=backend,
    )


def _public_b64(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes_raw()).decode()


async def _connect_v2(
    client: ClientSession,
    server: PocketDeskServer,
    device_id: str,
    key: Ed25519PrivateKey,
) -> tuple[object, dict[str, object]]:
    ws = await client.ws_connect(f"https://127.0.0.1:{server.port}/ws", ssl=False)
    challenge = await ws.receive_json()
    nonce = challenge["nonce"]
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
    return ws, reply


async def _connect_legacy(
    client: ClientSession, server: PocketDeskServer, token: str
) -> tuple[object, dict[str, object]]:
    ws = await client.ws_connect(f"https://127.0.0.1:{server.port}/ws", ssl=False)
    await ws.receive_json()
    await ws.send_str(
        json.dumps({"t": "hello", "v": 1, "token": token, "device": "Old phone"})
    )
    reply = await ws.receive_json()
    return ws, reply


async def _next_audio_frame(ws: object, timeout: float = 5.0) -> tuple[int, bytes]:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("no audio frame")
        message = await asyncio.wait_for(ws.receive(), timeout=remaining)  # type: ignore[attr-defined]
        if message.type is WSMsgType.BINARY:
            frame = decode_audio_frame(message.data)
            assert frame is not None
            return frame
        if message.type is WSMsgType.TEXT:
            reply = json.loads(message.data)
            if reply.get("t") == "error":
                raise AssertionError(reply)


async def _wait_text_type(ws: object, expected: str) -> dict[str, object]:
    for _ in range(200):
        message = await asyncio.wait_for(ws.receive(), timeout=5.0)  # type: ignore[attr-defined]
        if message.type is WSMsgType.CLOSED:
            raise AssertionError(f"socket closed before {expected}")
        if message.type is not WSMsgType.TEXT:
            continue
        payload = json.loads(message.data)
        if payload.get("t") == expected:
            return payload
    raise AssertionError(f"missing {expected}")


async def _wait_inactive(server: PocketDeskServer) -> None:
    for _ in range(200):
        if not server.ws_server._audio.active:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("audio stream did not stop")


def test_new_devices_get_audio_permission_but_existing_do_not(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    store = DeviceStore(tmp_path / "devices.json", clock)
    key = Ed25519PrivateKey.generate()
    new_record = store.issue_device("New phone", _public_b64(key))
    assert "audio.listen" in new_record.permissions
    assert set(new_record.permissions) == set(DEFAULT_DEVICE_PERMISSIONS)
    legacy_token = store.issue_token("Legacy")
    legacy_record = store.lookup_token(legacy_token)
    assert legacy_record is not None
    assert legacy_record.permissions == LEGACY_PERMISSIONS
    assert "audio.listen" not in legacy_record.permissions
    qr_token = store.issue_token("QR key", _public_b64(key))
    qr_record = store.lookup_token(qr_token)
    assert qr_record is not None
    assert "audio.listen" in qr_record.permissions

    # An existing record with permissions without audio.listen is not upgraded.
    existing = DeviceStore(tmp_path / "existing.json", clock)
    existing.issue_device("Old v2", _public_b64(key))
    raw = json.loads((tmp_path / "existing.json").read_text(encoding="utf-8"))
    device_id = next(iter(raw["devices"]))
    raw["devices"][device_id]["permissions"] = list(LEGACY_PERMISSIONS)
    (tmp_path / "existing.json").write_text(json.dumps(raw), encoding="utf-8")
    reloaded = DeviceStore(tmp_path / "existing.json", clock)
    record = reloaded.get(device_id)
    assert record is not None
    assert record.permissions == LEGACY_PERMISSIONS
    assert "audio.listen" not in record.permissions


@pytest.mark.asyncio
async def test_audio_start_streams_ordered_opaque_frames_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = FakeCapture(frames=[b"pcm1", b"pcm2", b"pcm3"], interval=0.01)
    encoder = FakeEncoder()
    server = _make_server(tmp_path, monkeypatch, BackendAdapter(capture, encoder))
    key = Ed25519PrivateKey.generate()
    record = server.tokens.devices.issue_device("Pixel 8", _public_b64(key))
    await server.start()
    try:
        async with ClientSession() as client:
            ws, reply = await _connect_v2(client, server, record.device_id, key)
            assert reply["t"] == "hello_ok"
            assert "audio" in reply["caps"]

            await ws.send_str(json.dumps({"t": "audio_start"}))
            started = await ws.receive_json()
            assert started == {
                "t": "audio_started",
                "codec": "opus",
                "sample_rate": 48000,
                "channels": 2,
                "frame_ms": 20,
            }
            seq1, packet1 = await _next_audio_frame(ws)
            seq2, packet2 = await _next_audio_frame(ws)
            assert seq1 == 1
            assert seq2 == 2
            assert packet1 == b"opus-1"
            assert packet2 == b"opus-2"

            await ws.send_str(json.dumps({"t": "audio_stop"}))
            await _wait_inactive(server)
            for _ in range(200):
                if capture.closed:
                    break
                await asyncio.sleep(0.01)
            assert capture.closed is True
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_audio_allows_only_one_active_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(
        tmp_path, monkeypatch, BackendAdapter(FakeCapture(interval=0.01), FakeEncoder())
    )
    key1 = Ed25519PrivateKey.generate()
    key2 = Ed25519PrivateKey.generate()
    first = server.tokens.devices.issue_device("Phone 1", _public_b64(key1))
    second = server.tokens.devices.issue_device("Phone 2", _public_b64(key2))
    await server.start()
    try:
        async with ClientSession() as client:
            ws1, _ = await _connect_v2(client, server, first.device_id, key1)
            ws2, _ = await _connect_v2(client, server, second.device_id, key2)
            await ws1.send_str(json.dumps({"t": "audio_start"}))
            assert (await ws1.receive_json())["t"] == "audio_started"
            await ws2.send_str(json.dumps({"t": "audio_start"}))
            busy = await ws2.receive_json()
            assert busy["t"] == "error"
            assert busy["code"] == "not_available"
            await ws2.send_str(json.dumps({"t": "audio_stop"}))
            await ws1.close()
            await ws2.close()
            await _wait_inactive(server)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_audio_requires_audio_listen_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(
        tmp_path, monkeypatch, BackendAdapter(FakeCapture(), FakeEncoder())
    )
    token = server.tokens.issue("Legacy")
    await server.start()
    try:
        async with ClientSession() as client:
            ws, reply = await _connect_legacy(client, server, token)
            assert reply["t"] == "hello_ok"
            assert "audio" in reply["caps"]
            await ws.send_str(json.dumps({"t": "audio_start"}))
            denied = await ws.receive_json()
            assert denied["t"] == "error"
            assert denied["code"] == "forbidden"
            assert server.ws_server._audio.active is False
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_audio_cap_absent_without_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, None)
    key = Ed25519PrivateKey.generate()
    record = server.tokens.devices.issue_device("Pixel 8", _public_b64(key))
    await server.start()
    try:
        async with ClientSession() as client:
            ws, reply = await _connect_v2(client, server, record.device_id, key)
            assert "audio" not in reply["caps"]
            await ws.send_str(json.dumps({"t": "audio_start"}))
            reply_error = await ws.receive_json()
            assert reply_error["t"] == "error"
            assert reply_error["code"] == "not_available"
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_audio_stops_on_disconnect_revoke_permission_pause_and_panic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom_backend = BackendAdapter(FakeCapture(interval=0.005), FakeEncoder())
    server = _make_server(tmp_path, monkeypatch, custom_backend)
    key = Ed25519PrivateKey.generate()
    record = server.tokens.devices.issue_device("Pixel 8", _public_b64(key))
    await server.start()
    try:
        async with ClientSession() as client:
            # Disconnect.
            ws, _ = await _connect_v2(client, server, record.device_id, key)
            await ws.send_str(json.dumps({"t": "audio_start"}))
            assert (await ws.receive_json())["t"] == "audio_started"
            await ws.close()
            await _wait_inactive(server)

            # Permission removal.
            ws, _ = await _connect_v2(client, server, record.device_id, key)
            await ws.send_str(json.dumps({"t": "audio_start"}))
            assert (await ws.receive_json())["t"] == "audio_started"
            assert server.set_device_permission(record.device_id, "audio.listen", False)
            stopped = await _wait_text_type(ws, "audio_stopped")
            assert stopped["reason"] == "permission"
            await _wait_inactive(server)
            await ws.close()
            assert server.set_device_permission(record.device_id, "audio.listen", True)

            # Pause (and panic uses the same stop-all path).
            ws, _ = await _connect_v2(client, server, record.device_id, key)
            await ws.send_str(json.dumps({"t": "audio_start"}))
            assert (await ws.receive_json())["t"] == "audio_started"
            await server.pause()
            await _wait_inactive(server)
            await ws.close()

            await server.resume()
            ws, _ = await _connect_v2(client, server, record.device_id, key)
            await ws.send_str(json.dumps({"t": "audio_start"}))
            assert (await ws.receive_json())["t"] == "audio_started"
            await server.panic()
            await _wait_inactive(server)
            await ws.close()
            await server.resume()

            # Revoke closes the socket and stops capture.
            ws, _ = await _connect_v2(client, server, record.device_id, key)
            await ws.send_str(json.dumps({"t": "audio_start"}))
            assert (await ws.receive_json())["t"] == "audio_started"
            server.request_revoke(record.device_id)
            await asyncio.sleep(0.1)
            await _wait_inactive(server)
            await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_audio_capture_failures_stop_without_leaking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing_open = _make_server(
        tmp_path / "open",
        monkeypatch,
        BackendAdapter(FakeCapture(fail_open=True), FakeEncoder()),
    )
    key = Ed25519PrivateKey.generate()
    record = failing_open.tokens.devices.issue_device("Pixel 8", _public_b64(key))
    await failing_open.start()
    try:
        async with ClientSession() as client:
            ws, _ = await _connect_v2(client, failing_open, record.device_id, key)
            await ws.send_str(json.dumps({"t": "audio_start"}))
            error = await ws.receive_json()
            assert error["t"] == "error"
            assert error["code"] == "not_available"
            assert failing_open.ws_server._audio.active is False
            await ws.close()
    finally:
        await failing_open.stop()

    failing_read = _make_server(
        tmp_path / "read",
        monkeypatch,
        BackendAdapter(FakeCapture(fail_after=1, interval=0.005), FakeEncoder()),
    )
    key2 = Ed25519PrivateKey.generate()
    record2 = failing_read.tokens.devices.issue_device("Pixel 9", _public_b64(key2))
    await failing_read.start()
    try:
        async with ClientSession() as client:
            ws, _ = await _connect_v2(client, failing_read, record2.device_id, key2)
            await ws.send_str(json.dumps({"t": "audio_start"}))
            assert (await ws.receive_json())["t"] == "audio_started"
            # The first frame may arrive before the capture failure is reported.
            while True:
                message = await asyncio.wait_for(ws.receive(), timeout=5.0)
                if message.type is WSMsgType.TEXT:
                    stopped = json.loads(message.data)
                    if stopped.get("t") == "audio_stopped":
                        assert stopped["reason"] == "error"
                        break
            await _wait_inactive(failing_read)
            await ws.close()
    finally:
        await failing_read.stop()


@pytest.mark.asyncio
async def test_audio_queue_drops_old_frames_not_newest() -> None:
    capture = FakeCapture(interval=0.002)
    encoder = FakeEncoder()
    handler = AudioStreamHandler(
        Settings(config_dir=Path(".")), BackendAdapter(capture, encoder)
    )

    class SlowWs:
        def __init__(self) -> None:
            self.closed = False
            self.texts: list[dict[str, object]] = []
            self.frames: list[bytes] = []
            self.blocked = asyncio.Event()
            self.release = asyncio.Event()

        async def send_str(self, payload: str) -> None:
            self.texts.append(json.loads(payload))

        async def send_bytes(self, payload: bytes) -> None:
            if not self.blocked.is_set():
                self.blocked.set()
                await self.release.wait()
            self.frames.append(payload)

    ws = SlowWs()
    session = SimpleNamespace(ws=ws)
    await handler.start(session)  # type: ignore[arg-type]
    await asyncio.wait_for(ws.blocked.wait(), timeout=2.0)
    await asyncio.sleep(0.12)  # capture fills/drops in the bounded queue
    ws.release.set()
    for _ in range(100):
        if len(ws.frames) >= 2:
            break
        await asyncio.sleep(0.01)
    await handler.stop(session)  # type: ignore[arg-type]
    sequences = [decode_audio_frame(frame)[0] for frame in ws.frames]  # type: ignore[index]
    assert sequences[0] == 1
    assert any(seq > 2 for seq in sequences[1:])
    assert sequences == sorted(sequences)


def test_audio_frame_codec_validates_header_and_size() -> None:
    frame = encode_audio_frame(7, b"opus")
    assert decode_audio_frame(frame) == (7, b"opus")
    assert decode_audio_frame(b"") is None
    assert decode_audio_frame(b"\x01xxxx") is None
    with pytest.raises(ValueError):
        encode_audio_frame(1, b"x" * 5000)
    with pytest.raises(ValueError):
        encode_audio_frame(-1, b"x")


def test_prepare_opus_search_path_adds_meipass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os
    import sys

    from pocketdesk.audio.factory import _prepare_opus_search_path

    fake_meipass = tmp_path / "meipass"
    fake_meipass.mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_meipass), raising=False)
    monkeypatch.setenv("PATH", r"C:\Windows\System32")
    _prepare_opus_search_path()
    parts = os.environ["PATH"].split(os.pathsep)
    assert str(fake_meipass) in parts
    assert parts[0] == str(fake_meipass)


def test_build_audio_backend_logs_warning_when_opus_missing(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins
    import logging
    import sys

    from pocketdesk.audio.factory import build_audio_backend

    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "opuslib":
            raise RuntimeError("Could not find Opus library.")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(builtins, "__import__", fake_import)
    with caplog.at_level(logging.WARNING, logger="pocketdesk.audio"):
        assert build_audio_backend() is None
    assert "audio streaming unavailable" in caplog.text
    assert "Opus" in caplog.text


@pytest.mark.asyncio
async def test_audio_start_reports_missing_playback_device(tmp_path: Path) -> None:
    sent: list[str] = []

    class FakeWs:
        closed = False

        async def send_str(self, data: str) -> None:
            sent.append(data)

    class NoSpeakerCapture(FakeCapture):
        def open(self) -> None:
            raise RuntimeError(
                "no active playback device (connect speakers or headphones)"
            )

    class FakeBackend:
        def capture(self) -> FakeCapture:
            return NoSpeakerCapture()

        def encoder(self) -> object:
            return SimpleNamespace(encode=lambda pcm: b"opus")

    handler = AudioStreamHandler(Settings(config_dir=tmp_path), FakeBackend())  # type: ignore[arg-type]
    await handler.start(SimpleNamespace(ws=FakeWs()))  # type: ignore[arg-type]
    assert len(sent) == 1
    payload = json.loads(sent[0])
    assert payload["t"] == "error"
    assert payload["code"] == "not_available"
    assert "playback device" in payload["msg"].lower()
