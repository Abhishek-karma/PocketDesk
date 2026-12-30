"""Regression tests for the Senior Architect Audit P0/P1 fixes."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.auth.pairing import PairingError, PairingManager
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.desktop import DesktopKind, DesktopState
from pocketdesk.helper_protocol import IpcError, decode_ipc_request
from pocketdesk.helper_worker import handle_request
from pocketdesk.input.base import Injectors
from pocketdesk.input.coalesce import MoveAccumulator
from pocketdesk.input.desktop_router import DesktopAwareScreen
from pocketdesk.screen.capture import CapturedFrame, RawCapture
from pocketdesk.transport.clipboard_watcher import ClipboardWatcher
from pocketdesk.transport.discovery import Discovery
from pocketdesk.transport.rate_limit import RateLimiter
from pocketdesk.transport.session import FileState, Session


def _make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    clipboard: object | None = None,
    idle_timeout: float = 15.0,
) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="AUDIT-PC",
        pairing_global_rate_per_min=1000,
    )
    injectors = Injectors(clipboard=clipboard)  # type: ignore[arg-type]
    server = PocketDeskServer(
        settings,
        injectors=injectors,
        screen_source=None,
        idle_timeout=idle_timeout,
    )
    server.approvals.on_request = lambda pending: server.approvals.respond(
        pending.request_id, True
    )
    return server


async def test_hello_v2_rejects_non_challenge_nonce(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        key = Ed25519PrivateKey.generate()
        pub_b64 = base64.b64encode(key.public_key().public_bytes_raw()).decode()
        record = server.tokens.devices.issue_device("Phone", pub_b64)
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()  # discard real challenge nonce
            wrong_nonce = "client-chosen-nonce"
            sig = base64.b64encode(
                key.sign(
                    f"{record.device_id}:{wrong_nonce}:{server.server_identity.fingerprint}".encode()
                )
            ).decode()
            await ws.send_str(
                json.dumps(
                    {
                        "t": "hello_v2",
                        "v": 2,
                        "device_id": record.device_id,
                        "nonce": wrong_nonce,
                        "signature": sig,
                        "timestamp": int(time.time()),
                    }
                )
            )
            reply = await ws.receive_json()
            assert reply["t"] == "error"
            assert reply["code"] == "auth_failed"
            await ws.close()
    finally:
        await server.stop()


async def test_v1_hello_rejected_for_key_paired_device(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        key = Ed25519PrivateKey.generate()
        pub_b64 = base64.b64encode(key.public_key().public_bytes_raw()).decode()
        token = server.tokens.issue("KeyPhone", public_key=pub_b64)
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()
            await ws.send_str(
                json.dumps({"t": "hello", "v": 1, "token": token, "device": "KeyPhone"})
            )
            reply = await ws.receive_json()
            assert reply["t"] == "error"
            assert reply["code"] == "forbidden"
            close_msg = await asyncio.wait_for(ws.receive(), timeout=2.0)
            assert close_msg.type is WSMsgType.CLOSE
            assert close_msg.data == 4403
    finally:
        await server.stop()


async def test_session_permissions_fails_closed_when_revoked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    session = Session(
        ws=object(),  # type: ignore[arg-type]
        peer="127.0.0.1",
        clock=FakeClock(),
        moves=MoveAccumulator(lambda _dx, _dy: None),
        limiter=RateLimiter(FakeClock()),
        files=FileState(server.ws_server._transfer_service),
        device_id="deleted-device-id",
        digest="deleted-digest",
        permissions=frozenset({"input.pointer", "input.keyboard"}),
    )
    assert server.ws_server._session_permissions(session) == frozenset()


async def test_pair_invalid_public_key_does_not_burn_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        code = server.pairing.current_code()
        async with ClientSession() as client:
            bad = await client.post(
                f"https://127.0.0.1:{server.port}/pair",
                json={"code": code, "device": "Phone", "public_key": "not-valid-key"},
                ssl=False,
            )
            assert bad.status == 400
            good = await client.post(
                f"https://127.0.0.1:{server.port}/pair",
                json={"code": code, "device": "Phone"},
                ssl=False,
            )
            assert good.status == 200
    finally:
        await server.stop()


async def test_paused_server_rejects_pre_auth_ws_pair_and_hello(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    await server.start()
    try:
        token = server.tokens.issue("Phone")
        key = Ed25519PrivateKey.generate()
        pub_b64 = base64.b64encode(key.public_key().public_bytes_raw()).decode()
        code = server.pairing.current_code()
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()
            await server.pause()
            await ws.send_str(
                json.dumps(
                    {
                        "t": "pair_request",
                        "code": code,
                        "device": "Phone",
                        "device_key": pub_b64,
                        "alg": "ed25519",
                    }
                )
            )
            reply = await ws.receive_json()
            assert reply["code"] == "not_available"
            await ws.close()

            from aiohttp import WSServerHandshakeError

            with pytest.raises(WSServerHandshakeError) as exc:
                await client.ws_connect(
                    f"https://127.0.0.1:{server.port}/ws", ssl=False
                )
            assert exc.value.status == 503
            assert token
    finally:
        await server.stop()


async def test_v1_ping_keeps_session_alive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch, idle_timeout=0.15)
    await server.start()
    try:
        token = server.tokens.issue("KeepAlivePhone")
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()
            await ws.send_str(
                json.dumps(
                    {"t": "hello", "v": 1, "token": token, "device": "KeepAlivePhone"}
                )
            )
            assert (await ws.receive_json())["t"] == "hello_ok"
            for i in range(4):
                await asyncio.sleep(0.08)
                await ws.send_str(json.dumps({"t": "ping", "n": i}))
                reply = await asyncio.wait_for(ws.receive_json(), timeout=1.0)
                assert reply["t"] == "pong"
            await ws.close()
    finally:
        await server.stop()


async def test_manual_clipboard_get_skips_sensitive_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class SensitiveClipboard:
        def get_text_if_allowed(self) -> tuple[str, bool]:
            return "", True

        def get_text(self) -> str:
            return "super-secret-password"

        def set_text(self, _text: str) -> None:
            return None

    server = _make_server(tmp_path, monkeypatch, clipboard=SensitiveClipboard())
    await server.start()
    try:
        token = server.tokens.issue("ClipPhone")
        async with ClientSession() as client:
            ws = await client.ws_connect(
                f"https://127.0.0.1:{server.port}/ws", ssl=False
            )
            await ws.receive_json()
            await ws.send_str(
                json.dumps(
                    {"t": "hello", "v": 1, "token": token, "device": "ClipPhone"}
                )
            )
            assert (await ws.receive_json())["t"] == "hello_ok"
            await ws.send_str(json.dumps({"t": "clipboard_get"}))
            reply = await asyncio.wait_for(ws.receive_json(), timeout=1.0)
            assert reply["t"] == "error"
            assert reply["code"] == "forbidden"
            await ws.close()
    finally:
        await server.stop()


def test_helper_worker_refuses_default_desktop_when_enforced() -> None:
    class Unused:
        def capture(self, *_args: object) -> object:
            raise AssertionError("should not capture on Default desktop")

        def dispatch(self, *_args: object) -> object:
            raise AssertionError("should not inject on Default desktop")

        def release_all(self) -> None:
            return None

    active = lambda: DesktopState(DesktopKind.ACTIVE, "Default", 1)
    resp_cap = handle_request(
        b'{"op":"capture"}',
        Unused(),  # type: ignore[arg-type]
        Unused(),  # type: ignore[arg-type]
        detector=active,
        require_secure_desktop=True,
    )
    assert resp_cap.ok is False and resp_cap.code == "forbidden"
    resp_key = handle_request(
        b'{"op":"key","key":"enter"}',
        Unused(),  # type: ignore[arg-type]
        Unused(),  # type: ignore[arg-type]
        detector=active,
        require_secure_desktop=True,
    )
    assert resp_key.ok is False and resp_key.code == "forbidden"
    resp_ping = handle_request(
        b'{"op":"ping"}',
        Unused(),  # type: ignore[arg-type]
        Unused(),  # type: ignore[arg-type]
        detector=active,
        require_secure_desktop=True,
    )
    assert resp_ping.ok is True
    resp_rel = handle_request(
        b'{"op":"release_all"}',
        Unused(),  # type: ignore[arg-type]
        Unused(),  # type: ignore[arg-type]
        detector=active,
        require_secure_desktop=True,
    )
    assert resp_rel.ok is True


@pytest.mark.parametrize(
    "payload",
    [
        b'{"op":"tap_abs","x":NaN,"y":0.5}',
        b'{"op":"text","text":"\\ud800"}',
        b'{"op":"hotkey","keys":["win","cmd"]}',
        b'{"op":"pointer_abs","action":"down","x":0.1,"y":0.1,"rect":[0,0,999999,100]}',
        b"[" * 1200 + b"]" * 1200,
    ],
)
def test_helper_protocol_rejects_hostile_payloads(payload: bytes) -> None:
    with pytest.raises(IpcError):
        decode_ipc_request(payload)


def test_desktop_aware_screen_handles_nan_scale_and_clamps() -> None:
    seen: list[tuple[float, int]] = []

    class FakeLocalScreen:
        def encode(self, _raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
            seen.append((scale, quality))
            return CapturedFrame(b"\xff\xd8", 10, 10, 0, 0, 10, 10, 10, 10, 1)

    screen = DesktopAwareScreen(
        FakeLocalScreen(),
        object(),  # type: ignore[arg-type]
        detector=lambda: DesktopState(DesktopKind.ACTIVE, "Default", 1),
    )
    raw = RawCapture(b"raw", 10, 10, 0, 0, 10, 10, 10, 10, 1)
    screen.encode(raw, float("nan"), 999)
    assert seen == [(0.5, 95)]


def test_set_device_permission_rejects_unknown_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _make_server(tmp_path, monkeypatch)
    key = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    rec = server.tokens.devices.issue_device("Phone", pub_b64)
    assert server.set_device_permission(rec.device_id, "admin.shell", True) is False


def test_pairing_expired_code_counts_toward_lockout(tmp_path: Path) -> None:
    clock = FakeClock()
    settings = Settings(
        config_dir=tmp_path,
        max_pair_attempts=2,
        pairing_code_ttl_s=10,
        ip_lockout_minutes=5,
    )
    mgr = PairingManager(settings, clock)
    code = mgr.current_code()
    clock.advance(20.0)
    with pytest.raises(PairingError, match="expired"):
        mgr.consume(code, "192.168.1.10")
    with pytest.raises(PairingError, match="expired"):
        mgr.consume(code, "192.168.1.10")
    with pytest.raises(PairingError) as exc:
        mgr.consume(code, "192.168.1.10")
    assert exc.value.code == "rate_limited"


async def test_clipboard_watcher_does_not_advance_seq_on_error() -> None:
    class FlakyClip:
        def __init__(self) -> None:
            self.seq = 1
            self.fail = True

        def sequence_number(self) -> int:
            return self.seq

        def get_text_if_allowed(self) -> tuple[str, bool]:
            if self.fail:
                raise OSError("busy")
            return "recovered text", False

    class FakeWs:
        closed = False

        def __init__(self) -> None:
            self.sent: list[str] = []

        async def send_str(self, data: str) -> None:
            self.sent.append(data)

    clip = FlakyClip()
    ws = FakeWs()
    session = Session(
        ws=ws,  # type: ignore[arg-type]
        peer="127.0.0.1",
        clock=FakeClock(),
        moves=MoveAccumulator(lambda _dx, _dy: None),
        limiter=RateLimiter(FakeClock()),
        files=FileState(None),  # type: ignore[arg-type]
        authenticated=True,
        clipboard_watch=True,
    )
    watcher = ClipboardWatcher(
        backend=lambda: clip,  # type: ignore[arg-type, return-value]
        sessions=lambda: (session,),
        capabilities=lambda: ("clipboard",),
        permissions=lambda _s: frozenset({"clipboard.text"}),
    )
    assert await watcher.poll_once() is False  # baseline seq=1
    clip.seq = 2
    assert await watcher.poll_once() is False  # transient error
    clip.fail = False
    assert await watcher.poll_once() is True  # retries seq=2 and delivers
    assert len(ws.sent) == 1
