"""R6 exit-criteria tests: control, screen JPEG and file upload through the relay."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSMsgType, web
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import (
    MAX_CREDIT_CHUNK_BYTES,
    decode_screen_frame,
    encode_file_chunk,
)
from pocketdesk.relay.service import RelayService
from pocketdesk.screen.capture import CapturedFrame, RawCapture

WEB_DIR = Path(__file__).parents[1] / "web"
JPEG = b"\xff\xd8relay-screen-jpeg\xff\xd9"


class FakeScreen:
    """Static one-monitor capture source with a known JPEG frame."""

    def close(self) -> None:
        return None

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        width, height = 320, 180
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
        )

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        return CapturedFrame(
            jpeg=JPEG,
            width=max(1, round(raw.width * scale)),
            height=max(1, round(raw.height * scale)),
            left=raw.left,
            top=raw.top,
            monitor_width=raw.monitor_width,
            monitor_height=raw.monitor_height,
            desktop_width=raw.desktop_width,
            desktop_height=raw.desktop_height,
            monitors=raw.monitors,
        )


@pytest.fixture
async def relay_and_pc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    service = RelayService(require_tls=False)
    runner = web.AppRunner(service.app())
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    relay_port = site._server.sockets[0].getsockname()[1]
    relay_base = f"http://127.0.0.1:{relay_port}"

    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
        relay_url=relay_base,
    )
    server = PocketDeskServer(
        settings,
        web_dir=WEB_DIR,
        injectors=Injectors(),
        screen_source=FakeScreen(),
        received_dir=tmp_path / "Received",
    )
    await server.start()
    try:
        rc = server._relay_client
        for _ in range(100):
            rc = server._relay_client
            if rc is not None and rc.route_id and rc.route_id in service.active_routes:
                break
            await asyncio.sleep(0.1)
        assert rc is not None and rc.route_id in service.active_routes
        yield relay_base, server, rc.route_id
    finally:
        await server.stop()
        await runner.cleanup()


def _issue_key_device(server: PocketDeskServer):
    key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    token = server.tokens.devices.issue_token("RelayPhone", public_key=public_b64)
    record = server.tokens.lookup(token)
    assert record is not None
    return record, key


def _signed_hello(
    server: PocketDeskServer, record, key: Ed25519PrivateKey, nonce: str
) -> dict[str, object]:
    data = f"{record.device_id}:{nonce}:{server.server_identity.fingerprint}".encode()
    return {
        "t": "hello_v2",
        "v": 2,
        "device_id": record.device_id,
        "nonce": nonce,
        "signature": base64.b64encode(key.sign(data)).decode(),
        "timestamp": int(time.time()),
    }


async def _start_bridge(phone_ws):
    async def handle(reader, writer):
        async def tcp_to_ws():
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                await phone_ws.send_bytes(data)

        async def ws_to_tcp():
            async for msg in phone_ws:
                if msg.type in (WSMsgType.BINARY, WSMsgType.TEXT):
                    writer.write(msg.data)
                    await writer.drain()
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR, WSMsgType.CLOSED):
                    break
            with contextlib.suppress(Exception):
                writer.close()

        await asyncio.gather(tcp_to_ws(), ws_to_tcp())

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]

    async def serve():
        async with srv:
            await srv.serve_forever()

    task = asyncio.ensure_future(serve())
    return port, task, srv


@asynccontextmanager
async def _authed_relay_ws(server: PocketDeskServer, relay_base: str, route_id: str):
    record, key = _issue_key_device(server)
    codes: list[str] = []
    server.ws_server.on_approval_required = lambda _name, code: codes.append(code)
    async with ClientSession() as client:
        resp = None
        for _ in range(100):
            resp = await client.post(f"{relay_base}/match", json={"route_id": route_id})
            if resp.status == 200:
                break
            await asyncio.sleep(0.05)
        assert resp is not None and resp.status == 200
        match = await resp.json()
        phone_ws = await client.ws_connect(
            match["relay_url"],
            headers={"Authorization": f"Bearer {match['session_token']}"},
        )
        bridge_port, bridge_task, bridge_srv = await _start_bridge(phone_ws)
        try:
            async with ClientSession() as client2:
                ws = await client2.ws_connect(
                    f"https://127.0.0.1:{bridge_port}/ws", ssl=False
                )
                try:
                    challenge = await ws.receive_json()
                    assert challenge["t"] == "challenge"
                    await ws.send_str(
                        json.dumps(_signed_hello(server, record, key, "exit-nonce"))
                    )
                    reply = await ws.receive_json()
                    assert reply["t"] == "hello_ok"
                    for _ in range(100):
                        if codes:
                            break
                        await asyncio.sleep(0.01)
                    assert codes, "missing pending approval code"
                    await ws.send_str(
                        json.dumps({"t": "approve_request", "code": codes[-1]})
                    )
                    approved = await ws.receive_json()
                    assert approved["t"] == "session_approved"
                    yield ws
                finally:
                    await ws.close()
        finally:
            bridge_srv.close()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await bridge_srv.wait_closed()
            bridge_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await bridge_task
            await phone_ws.close()


async def _wait_for_call(
    calls: list[tuple[object, ...]],
    predicate: Callable[[tuple[object, ...]], bool],
    timeout: float = 5.0,
) -> tuple[object, ...]:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        for call in list(calls):
            if predicate(call):
                return call
        await asyncio.sleep(0.01)
    raise AssertionError(f"call not observed: {calls!r}")


async def _receive_text(ws, message_type: str) -> dict[str, object]:
    while True:
        message = await asyncio.wait_for(ws.receive(), timeout=5.0)
        if message.type is WSMsgType.TEXT:
            payload = json.loads(message.data)
            if payload.get("t") == message_type:
                return payload
        if message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR):
            raise AssertionError(
                f"closed before {message_type}: code={message.data!r} "
                f"reason={message.extra!r}"
            )


@pytest.mark.asyncio
async def test_relay_remote_control(relay_and_pc) -> None:
    relay_base, server, route_id = relay_and_pc
    assert "mouse" in server.ws_server.capabilities
    assert "keyboard" in server.ws_server.capabilities
    async with _authed_relay_ws(server, relay_base, route_id) as ws:
        await ws.send_str(json.dumps({"t": "move", "dx": 12, "dy": -4}))
        await ws.send_str(json.dumps({"t": "click", "b": "right", "n": 2}))
        await ws.send_str(json.dumps({"t": "key", "k": "enter", "a": "press"}))
        await ws.send_str(json.dumps({"t": "text", "s": "hello relay"}))
        await ws.send_str(json.dumps({"t": "ping", "n": 41}))
        while True:
            reply = await ws.receive_json()
            if reply.get("t") == "pong":
                break
            assert reply.get("t") != "error", reply
        assert reply["n"] == 41
        await _wait_for_call(
            server.injectors.mouse.calls, lambda c: c == ("click", "right", 2)
        )
        moves = [c for c in server.injectors.mouse.calls if c[0] == "move"]
        assert sum(c[1] for c in moves) == 12
        assert sum(c[2] for c in moves) == -4
        await _wait_for_call(
            server.injectors.keyboard.calls, lambda c: c == ("key", "enter", "press")
        )
        await _wait_for_call(
            server.injectors.keyboard.calls, lambda c: c == ("text", "hello relay")
        )


@pytest.mark.asyncio
async def test_relay_screen_frames(relay_and_pc) -> None:
    relay_base, server, route_id = relay_and_pc
    assert "screen" in server.ws_server.capabilities
    async with _authed_relay_ws(server, relay_base, route_id) as ws:
        await ws.send_str(
            json.dumps({"t": "screen_start", "fps": 5, "quality": 60, "scale": 1.0})
        )
        info = await _receive_text(ws, "screen_info")
        assert info["w"] == 320 and info["h"] == 180
        frame = None
        while frame is None:
            message = await asyncio.wait_for(ws.receive(), timeout=5.0)
            if message.type is WSMsgType.BINARY:
                frame = decode_screen_frame(message.data)
            elif message.type is WSMsgType.TEXT:
                payload = json.loads(message.data)
                assert payload.get("t") != "error", payload
            elif message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                raise AssertionError("closed before screen frame")
        sequence, width, height, jpeg = frame
        assert sequence == 0
        assert (width, height) == (320, 180)
        assert jpeg == JPEG
        await ws.send_str(json.dumps({"t": "screen_ack", "seq": 0}))
        await ws.send_str(json.dumps({"t": "screen_stop"}))
        await ws.send_str(json.dumps({"t": "ping", "n": 42}))
        while True:
            reply = await ws.receive_json()
            if reply.get("t") == "pong":
                break
            assert reply.get("t") != "error", reply
        assert reply["n"] == 42


@pytest.mark.asyncio
async def test_relay_file_upload(relay_and_pc, tmp_path: Path) -> None:
    relay_base, server, route_id = relay_and_pc
    reached: list[tuple[str, int]] = []
    server.set_file_notifier(lambda name, size: reached.append((name, size)))
    data = b"relay upload payload " * 5000
    digest = hashlib.sha256(data).hexdigest()
    async with _authed_relay_ws(server, relay_base, route_id) as ws:
        await ws.send_str(
            json.dumps(
                {
                    "t": "file_begin",
                    "id": "r1",
                    "name": "relay.txt",
                    "size": len(data),
                }
            )
        )
        for start in range(0, len(data), 65_536):
            await ws.send_bytes(encode_file_chunk("r1", data[start : start + 65_536]))
        await ws.send_str(json.dumps({"t": "file_end", "id": "r1", "sha256": digest}))
        ok = await _receive_text(ws, "file_ok")
        assert ok["id"] == "r1"
        assert ok["size"] == len(data)
    saved = tmp_path / "Received" / "relay.txt"
    assert saved.read_bytes() == data
    assert reached == [("relay.txt", len(data))]


@pytest.mark.asyncio
async def test_relay_500mb_credit_upload_is_hash_verified(
    relay_and_pc, tmp_path: Path
) -> None:
    relay_base, server, route_id = relay_and_pc
    total = 500 * 1024 * 1024
    block = bytes(range(256)) * 1024
    assert len(block) == 256 * 1024
    digest = hashlib.sha256()
    for _ in range(total // len(block)):
        digest.update(block)
    async with _authed_relay_ws(server, relay_base, route_id) as ws:
        await ws.send_str(
            json.dumps(
                {
                    "t": "file_begin",
                    "id": "large1",
                    "name": "large.bin",
                    "size": total,
                    "credit": True,
                }
            )
        )
        credit = await ws.receive_json()
        assert credit["t"] == "file_credit"
        granted = credit["bytes"]
        sent = 0
        while sent < total:
            if granted == 0:
                await ws.send_str(
                    json.dumps({"t": "file_credit_request", "id": "large1"})
                )
                credit = await _receive_text(ws, "file_credit")
                granted = credit["bytes"]
            size = min(granted, len(block), total - sent)
            await ws.send_bytes(
                encode_file_chunk(
                    "large1", block[:size], max_bytes=MAX_CREDIT_CHUNK_BYTES
                )
            )
            sent += size
            granted -= size
            await asyncio.sleep(0.25)
        await ws.send_str(
            json.dumps({"t": "file_end", "id": "large1", "sha256": digest.hexdigest()})
        )
        ok = await _receive_text(ws, "file_ok")
        assert ok["size"] == total
    saved = tmp_path / "Received" / "large.bin"
    assert saved.stat().st_size == total
    actual = hashlib.sha256()
    with saved.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            actual.update(chunk)
    assert actual.hexdigest() == digest.hexdigest()


@pytest.mark.asyncio
async def test_relay_file_upload_over_limit_rejected_early(relay_and_pc) -> None:
    relay_base, server, route_id = relay_and_pc
    limit = server.ws_server.settings.relay_session_max_bytes
    async with _authed_relay_ws(server, relay_base, route_id) as ws:
        await ws.send_str(
            json.dumps(
                {
                    "t": "file_begin",
                    "id": "big1",
                    "name": "big.bin",
                    "size": limit + 1,
                }
            )
        )
        reply = await ws.receive_json()
        assert reply["t"] == "error"
        assert reply["code"] == "too_large"
        assert reply["id"] == "big1"
