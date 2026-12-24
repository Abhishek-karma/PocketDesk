"""Secure desktop state, service/agent policy and IPC authentication tests."""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import socket
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar, Self

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.auth.devices import TRUST_TRUSTED_UNATTENDED
from pocketdesk.config import Settings
from pocketdesk.desktop import (
    DesktopKind,
    DesktopState,
    desktop_capabilities_available,
    desktop_kind_from_name,
)
from pocketdesk.input.base import Injectors
from pocketdesk.screen import capture as capture_mod
from pocketdesk.screen.capture import (
    CapturedFrame,
    RawCapture,
    SecureDesktopError,
)
from pocketdesk.screen.streamer import ScreenSettings, ScreenStreamer
from pocketdesk.transport.discovery import Discovery

WEB_DIR = Path(__file__).parents[1] / "web"


class FakeScreen:
    def __init__(self, width: int = 320, height: int = 180) -> None:
        self.width = width
        self.height = height
        self.grabs = 0

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        self.grabs += 1
        width, height = self.width, self.height
        if self.grabs > 1:
            width, height = width * 2, height * 2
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


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    service_mode: bool,
    agent_ipc_port: int = 0,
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
        service_mode=service_mode,
        screen_source=FakeScreen(),
        agent_ipc_port=agent_ipc_port,
        web_dir=WEB_DIR,
        injectors=Injectors(),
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
) -> tuple[aiohttp.ClientWebSocketResponse, dict[str, object]]:
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps({"t": "hello", "v": 1, "token": token, "device": "Pixel 8"})
    )
    reply = await ws.receive_json()
    assert isinstance(reply, dict)
    return ws, reply


async def receive_reply(
    ws: aiohttp.ClientWebSocketResponse, skip_caps: bool = False
) -> dict[str, object]:
    while True:
        message = await asyncio.wait_for(ws.receive(), timeout=2.0)
        if message.type is WSMsgType.TEXT:
            payload = json.loads(message.data)
            if skip_caps and payload.get("t") == "caps":
                continue
            return payload
        if message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
            raise AssertionError("closed before text reply")


async def wait_for_call(calls: list[tuple[object, ...]], name: str) -> None:
    deadline = asyncio.get_running_loop().time() + 2.0
    while asyncio.get_running_loop().time() < deadline:
        if any(call[0] == name for call in calls):
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"call {name} not observed: {calls!r}")


async def wait_until(predicate: Any, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not reached")


async def connect_unattended(
    client: ClientSession, server: PocketDeskServer
) -> aiohttp.ClientWebSocketResponse:
    key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    record = server.tokens.devices.issue_device(
        "Phone", public_b64, trust=TRUST_TRUSTED_UNATTENDED
    )
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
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
    return ws


@pytest.mark.parametrize(
    ("name", "signed_in", "consent", "expected"),
    [
        ("Default", True, False, DesktopKind.ACTIVE),
        ("Winlogon", True, False, DesktopKind.LOCKED),
        ("Winlogon", False, False, DesktopKind.SIGN_IN),
        ("Winlogon", True, True, DesktopKind.SECURE),
        ("Other", True, False, DesktopKind.SECURE),
        ("", True, False, DesktopKind.NONE),
        (None, True, False, DesktopKind.NONE),
    ],
)
def test_desktop_kind_mapping(
    name: str | None, signed_in: bool, consent: bool, expected: DesktopKind
) -> None:
    assert (
        desktop_kind_from_name(name, signed_in=signed_in, consent_running=consent)
        is expected
    )


def test_desktop_state_payload_round_trip_and_invalid() -> None:
    state = DesktopState(DesktopKind.LOCKED, "Winlogon")
    assert DesktopState.from_payload(state.as_payload()) == state
    assert DesktopState.from_payload("bad").kind is DesktopKind.NONE
    assert DesktopState.from_payload({"kind": "unknown"}).kind is DesktopKind.NONE


def test_desktop_capabilities_require_secure_access() -> None:
    active = DesktopState(DesktopKind.ACTIVE, "Default")
    locked = DesktopState(DesktopKind.LOCKED, "Winlogon")
    none = DesktopState(DesktopKind.NONE, "")
    assert desktop_capabilities_available(active, False) is True
    assert desktop_capabilities_available(locked, False) is False
    assert desktop_capabilities_available(locked, True) is True
    assert desktop_capabilities_available(none, True) is False


@pytest.mark.asyncio
async def test_locked_desktop_without_access_rejects_but_keeps_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    server = _make_server(tmp_path, monkeypatch, service_mode=True)
    await server.start()
    try:
        token = await pair_token(client, server)
        ws, reply = await auth_ws(client, server, token)
        assert "mouse" not in reply["caps"]
        await server.register_agent(
            desktop=DesktopState(DesktopKind.LOCKED, "Winlogon"),
            secure_supported=False,
        )
        await ws.send_str(json.dumps({"t": "move", "dx": 3, "dy": 0}))
        assert (await receive_reply(ws))["code"] == "not_available"
        # A lock transition must not terminate the authorized session.
        await ws.send_str(json.dumps({"t": "ping", "n": 7}))
        assert await receive_reply(ws) == {"t": "pong", "n": 7}
        await server.on_agent_desktop_state({"kind": "active", "name": "Default"})
        caps = await receive_reply(ws)
        assert caps["t"] == "caps" and "mouse" in caps["caps"]
        await ws.send_str(json.dumps({"t": "move", "dx": 3, "dy": 0}))
        await wait_for_call(server.injectors.mouse.calls, "move")
        await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_secure_access_allows_attended_but_not_unattended_on_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    server = _make_server(tmp_path, monkeypatch, service_mode=True)
    await server.start()
    try:
        await server.register_agent(
            desktop=DesktopState(DesktopKind.LOCKED, "Winlogon"),
            secure_supported=True,
        )
        token = await pair_token(client, server)
        attended, reply = await auth_ws(client, server, token)
        assert "mouse" in reply["caps"]
        await attended.send_str(json.dumps({"t": "move", "dx": 1, "dy": 0}))
        await wait_for_call(server.injectors.mouse.calls, "move")

        unattended = await connect_unattended(client, server)
        calls_before = len(server.injectors.mouse.calls)
        await unattended.send_str(json.dumps({"t": "move", "dx": 1, "dy": 0}))
        denied = await receive_reply(unattended)
        assert denied["code"] == "not_available"
        assert "unlocked desktop" in str(denied["msg"])
        assert len(server.injectors.mouse.calls) == calls_before

        await server.on_agent_desktop_state({"kind": "active", "name": "Default"})
        await unattended.send_str(json.dumps({"t": "move", "dx": 2, "dy": 0}))
        await wait_until(lambda: len(server.injectors.mouse.calls) > calls_before)
        await attended.close()
        await unattended.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_desktop_transition_releases_held_input_and_keeps_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    server = _make_server(tmp_path, monkeypatch, service_mode=False)
    await server.start()
    try:
        token = await pair_token(client, server)
        ws, _reply = await auth_ws(client, server, token)
        await ws.send_str(json.dumps({"t": "down", "b": "left"}))
        await wait_for_call(server.injectors.mouse.calls, "down")
        await server.on_agent_desktop_state({"kind": "locked", "name": "Winlogon"})
        await wait_for_call(server.injectors.mouse.calls, "up")
        await ws.send_str(json.dumps({"t": "ping", "n": 1}))
        assert await receive_reply(ws, skip_caps=True) == {"t": "pong", "n": 1}
        await ws.send_str(json.dumps({"t": "move", "dx": 1, "dy": 0}))
        assert (await receive_reply(ws))["code"] == "not_available"
        await server.on_agent_desktop_state({"kind": "active", "name": "Default"})
        caps = await receive_reply(ws)
        assert caps["t"] == "caps" and "mouse" in caps["caps"]
        await ws.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_agent_ipc_heartbeat_reports_desktop_and_requires_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = _free_port()
    server = _make_server(tmp_path, monkeypatch, service_mode=True, agent_ipc_port=port)
    await server.start()
    assert server._agent_ipc is not None
    from pocketdesk.agent_ipc import agent_token_path

    token = agent_token_path(server.settings).read_text(encoding="utf-8").strip()
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        hello = {
            "t": "hello",
            "token": token,
            "capabilities": {"secure_desktop": True},
            "desktop": {"kind": "locked", "name": "Winlogon"},
        }
        writer.write((json.dumps(hello) + "\n").encode("utf-8"))
        await writer.drain()
        ack = json.loads(
            (await asyncio.wait_for(reader.readline(), timeout=2.0)).decode("utf-8")
        )
        assert ack["t"] == "hello_ack"
        handle = ack["session"]
        await wait_until(lambda: server.agent_connected)
        assert server.desktop_state.kind is DesktopKind.LOCKED
        assert server.ws_server.desktop_available is True

        heartbeat = {
            "t": "heartbeat",
            "session": handle,
            "desktop": {"kind": "active", "name": "Default"},
        }
        writer.write((json.dumps(heartbeat) + "\n").encode("utf-8"))
        await writer.drain()
        await wait_until(lambda: server.desktop_state.kind is DesktopKind.ACTIVE)
        pong = json.loads(
            (await asyncio.wait_for(reader.readline(), timeout=2.0)).decode("utf-8")
        )
        assert pong == {"t": "pong"}

        bad = {"t": "heartbeat", "session": "wrong", "desktop": heartbeat["desktop"]}
        writer.write((json.dumps(bad) + "\n").encode("utf-8"))
        await writer.drain()
        await wait_until(lambda: not server.agent_connected)
        assert server.ws_server.desktop_available is False
    finally:
        writer.close()
        await server.stop()


@pytest.mark.asyncio
async def test_agent_request_carries_session_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = _free_port()
    server = _make_server(tmp_path, monkeypatch, service_mode=True, agent_ipc_port=port)
    await server.start()
    assert server._agent_ipc is not None
    from pocketdesk.agent_ipc import agent_token_path

    token = agent_token_path(server.settings).read_text(encoding="utf-8").strip()
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        hello = {"t": "hello", "token": token}
        writer.write((json.dumps(hello) + "\n").encode("utf-8"))
        await writer.drain()
        ack = json.loads(
            (await asyncio.wait_for(reader.readline(), timeout=2.0)).decode("utf-8")
        )
        handle = ack["session"]
        await wait_until(lambda: server.agent_connected)
        assert server.agent_session is not None
        call_task = asyncio.create_task(
            server.agent_session.call("mouse.move", {"dx": 1, "dy": 0}, timeout=2.0)
        )
        request = json.loads(
            (await asyncio.wait_for(reader.readline(), timeout=2.0)).decode("utf-8")
        )
        assert request["t"] == "request"
        assert request["session"] == handle
        response = {
            "t": "response",
            "id": request["id"],
            "session": handle,
            "result": {"ok": True},
        }
        writer.write((json.dumps(response) + "\n").encode("utf-8"))
        await writer.drain()
        assert await call_task == {"ok": True}
    finally:
        writer.close()
        await server.stop()


def test_ensure_desktop_access_propagates_error_and_restores_desktop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pocketdesk import secure_desktop

    events: list[str] = []

    class FakeAttachment:
        def __enter__(self) -> Self:
            events.append("attach")
            return self

        def __exit__(self, *exc: object) -> None:
            events.append("restore")

    monkeypatch.setattr(secure_desktop.sys, "platform", "win32")
    monkeypatch.setattr(
        secure_desktop,
        "detect_desktop_state",
        lambda: DesktopState(DesktopKind.LOCKED, "Winlogon"),
    )
    monkeypatch.setattr(secure_desktop, "has_secure_desktop_access", lambda: True)
    monkeypatch.setattr(secure_desktop, "InputDesktopAttachment", FakeAttachment)

    with (
        pytest.raises(ValueError, match="caller failure"),
        secure_desktop.ensure_desktop_access() as ok,
    ):
        assert ok is True
        raise ValueError("caller failure")

    assert events == ["attach", "restore"]


def test_secure_desktop_capture_requires_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeHandle:
        monitors: ClassVar[list[dict[str, int]]] = [
            {"left": 0, "top": 0, "width": 4, "height": 4},
            {"left": 0, "top": 0, "width": 4, "height": 4},
        ]

        def grab(self, info: dict[str, int]) -> Any:
            return type(
                "Shot",
                (),
                {"bgra": bytes([1, 2, 3, 255]) * 16, "width": 4, "height": 4},
            )()

    source = capture_mod.MssScreen()
    monkeypatch.setattr(source, "_handle", lambda: FakeHandle())
    monkeypatch.setattr(capture_mod.platform, "system", lambda: "Windows")
    monkeypatch.setattr(capture_mod, "is_secure_desktop", lambda: True)
    monkeypatch.setattr(capture_mod, "has_secure_desktop_access", lambda: False)
    with pytest.raises(SecureDesktopError):
        source.grab(1, with_cursor=False)

    monkeypatch.setattr(capture_mod, "has_secure_desktop_access", lambda: True)
    raw = source.grab(1, with_cursor=False)
    assert (raw.width, raw.height) == (4, 4)


@pytest.mark.asyncio
async def test_streamer_reemits_info_on_geometry_change() -> None:
    source = FakeScreen()
    infos: list[Any] = []

    async def send_info(info: Any) -> None:
        infos.append(info)

    async def send_frame(frame: bytes) -> None:
        return None

    async def send_error(code: str, text: str) -> None:
        return None

    streamer = ScreenStreamer(
        source,
        ScreenSettings(fps=30, quality=60, scale=0.5, monitor=1),
        send_info,
        send_frame,
        send_error,
        lambda rect: None,
    )
    try:
        await streamer.start()
        deadline = asyncio.get_running_loop().time() + 2.0
        while len(infos) < 2 and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)
    finally:
        await streamer.stop()
    assert len(infos) >= 2
    assert infos[0].w == 320
    assert infos[-1].w == 640
