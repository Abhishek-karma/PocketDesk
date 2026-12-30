"""Integration tests: real WSS client against the in-process aiohttp server."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from pathlib import Path

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.app import PocketDeskServer
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.transport.discovery import Discovery
from pocketdesk.transport.ws_server import is_private_ip


def make_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: object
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
    return PocketDeskServer(
        settings,
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.fixture
async def server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[PocketDeskServer]:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    yield instance
    await instance.stop()


@pytest.fixture
async def client() -> AsyncIterator[ClientSession]:
    async with aiohttp.ClientSession() as session:
        yield session


def url(server: PocketDeskServer, path: str = "") -> str:
    return f"https://127.0.0.1:{server.port}{path}"


async def pair_token(
    client: ClientSession, server: PocketDeskServer, device: str = "Pixel 8"
) -> str:
    response = await client.post(
        url(server, "/pair"),
        json={"code": server.pairing.current_code(), "device": device},
        ssl=False,
    )
    assert response.status == 200, await response.text()
    return str((await response.json())["token"])


def wrong_code(server: PocketDeskServer) -> str:
    """Return a six-digit code that is not the active one."""
    current = server.pairing.current_code()
    return "000000" if current != "000000" else "111111"


async def auth_ws(
    client: ClientSession, server: PocketDeskServer, token: str, version: int = 1
) -> tuple[aiohttp.ClientWebSocketResponse, dict[str, object]]:
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps({"t": "hello", "v": version, "token": token, "device": "Pixel 8"})
    )
    reply = await ws.receive_json()
    assert isinstance(reply, dict)
    return ws, reply


async def test_pair_connect_ping(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, reply = await auth_ws(client, server, token)
    assert reply["t"] == "hello_ok"
    assert reply["server"] == "TEST-PC"
    assert "mouse" in reply["caps"]
    assert "system" not in reply["caps"]

    await ws.send_str(json.dumps({"t": "ping", "n": 123456}))
    assert await ws.receive_json() == {"t": "pong", "n": 123456}
    await ws.close()


async def test_no_hello_is_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch, hello_timeout=0.05)
    await instance.start()
    try:
        ws = await client.ws_connect(url(instance, "/ws"), ssl=False)
        await ws.receive_json()  # challenge
        message = await asyncio.wait_for(ws.receive(), timeout=5.0)
        assert message.type is WSMsgType.CLOSE
        assert message.data == 4401
    finally:
        await instance.stop()


async def test_wrong_token(client: ClientSession, server: PocketDeskServer) -> None:
    await pair_token(client, server)
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps({"t": "hello", "v": 1, "token": "wrong-token", "device": "Phone"})
    )
    assert (await ws.receive_json())["code"] == "auth_failed"
    close = await ws.receive()
    assert close.type is WSMsgType.CLOSE and close.data == 4401


async def test_version_mismatch(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, reply = await auth_ws(client, server, token, version=2)
    assert reply["code"] == "unsupported"
    close = await ws.receive()
    assert close.type is WSMsgType.CLOSE and close.data == 4402


async def test_oversized_text_frame(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    await ws.send_str("x" * 65_537)
    close = await asyncio.wait_for(ws.receive(), timeout=5.0)
    assert close.type is WSMsgType.CLOSE and close.data == 4409


async def test_unknown_binary_type(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    await ws.send_bytes(bytes([0x09]) + b"payload")
    assert (await ws.receive_json())["code"] == "bad_message"
    await ws.send_str(json.dumps({"t": "ping", "n": 7}))
    assert await ws.receive_json() == {"t": "pong", "n": 7}
    await ws.close()


async def test_revoke_closes_live_socket(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    server.tokens.revoke_all()
    close = await asyncio.wait_for(ws.receive(), timeout=5.0)
    assert close.type is WSMsgType.CLOSE and close.data == 4401

    second = await client.ws_connect(url(server, "/ws"), ssl=False)
    await second.receive_json()  # challenge
    await second.send_str(
        json.dumps({"t": "hello", "v": 1, "token": token, "device": "Phone"})
    )
    assert (await second.receive_json())["code"] == "auth_failed"


async def test_pair_http_validation_and_one_time(
    client: ClientSession, server: PocketDeskServer
) -> None:
    code = server.pairing.current_code()
    bad_json = await client.post(
        url(server, "/pair"),
        data="not json",
        headers={"Content-Type": "application/json"},
        ssl=False,
    )
    assert bad_json.status == 400

    empty_device = await client.post(
        url(server, "/pair"), json={"code": code, "device": "  "}, ssl=False
    )
    assert empty_device.status == 400

    success = await client.post(
        url(server, "/pair"), json={"code": code, "device": "  Pixel 8  "}, ssl=False
    )
    assert success.status == 200
    assert "token" in await success.json()

    reused = await client.post(
        url(server, "/pair"), json={"code": code, "device": "Pixel 8"}, ssl=False
    )
    assert reused.status == 401


async def test_pair_lockout_http(
    client: ClientSession, server: PocketDeskServer
) -> None:
    for _ in range(5):
        response = await client.post(
            url(server, "/pair"),
            json={"code": wrong_code(server), "device": "Pixel 8"},
            ssl=False,
        )
        assert response.status == 401

    locked = await client.post(
        url(server, "/pair"),
        json={"code": server.pairing.current_code(), "device": "Pixel 8"},
        ssl=False,
    )
    assert locked.status == 429
    assert (await locked.json())["code"] == "rate_limited"


async def test_foreign_ip_refused(
    client: ClientSession,
    server: PocketDeskServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "pocketdesk.transport.http_server.is_private_ip", lambda _value: False
    )
    landing = await client.get(url(server, "/"), ssl=False)
    assert landing.status == 403

    pairing = await client.post(
        url(server, "/pair"), json={"code": "123456", "device": "Pixel 8"}, ssl=False
    )
    assert pairing.status == 403

    with pytest.raises(aiohttp.WSServerHandshakeError):
        await client.ws_connect(url(server, "/ws"), ssl=False)


async def test_idle_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch, idle_timeout=0.05)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, reply = await auth_ws(client, instance, token)
        assert reply["t"] == "hello_ok"
        message = await asyncio.wait_for(ws.receive(), timeout=5.0)
        assert message.type is WSMsgType.CLOSE
        assert message.data == 4000
    finally:
        await instance.stop()


async def test_unknown_type_keeps_socket(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    await ws.send_str(json.dumps({"t": "bogus"}))
    assert (await ws.receive_json())["code"] == "unknown_type"

    await ws.send_str(json.dumps({"t": "ping", "n": 9}))
    assert await ws.receive_json() == {"t": "pong", "n": 9}
    await ws.close()


async def test_oversized_binary_frame(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    frame = bytes([0x02]) + b"u1".ljust(16, b"\x00") + b"x" * 65_537
    await ws.send_bytes(frame)
    close = await asyncio.wait_for(ws.receive(), timeout=5.0)
    assert close.type is WSMsgType.CLOSE
    assert close.data == 4409


async def test_tap_abs_is_forbidden_without_streaming(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    await ws.send_str(json.dumps({"t": "tap_abs", "x": 0.5, "y": 0.5}))
    assert (await ws.receive_json())["code"] == "forbidden"
    assert not any(call[0] == "tap_abs" for call in server.injectors.mouse.calls)
    await ws.close()


async def test_held_keys_released_on_disconnect(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    await ws.send_str(json.dumps({"t": "key", "k": "ctrl", "a": "down"}))
    keyboard = server.injectors.keyboard
    for _ in range(100):
        if ("key", "ctrl", "down") in keyboard.calls:  # type: ignore[attr-defined]
            break
        await asyncio.sleep(0.01)
    assert ("key", "ctrl", "down") in keyboard.calls  # type: ignore[attr-defined]
    await ws.close()

    for _ in range(100):
        if ("key", "ctrl", "up") in keyboard.calls:  # type: ignore[attr-defined]
            break
        await asyncio.sleep(0.01)
    assert ("key", "ctrl", "up") in keyboard.calls  # type: ignore[attr-defined]


async def test_no_private_interface_refuses_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("pocketdesk.app.private_addresses", lambda: ())
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    settings = Settings(config_dir=tmp_path, port=0, server_name="TEST-PC")
    instance = PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=None,
    )
    with pytest.raises(RuntimeError, match="no private LAN interface"):
        await instance.start()


async def test_bad_key_is_rejected(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    await ws.send_str(json.dumps({"t": "key", "k": "powershell", "a": "press"}))
    assert (await ws.receive_json())["code"] == "bad_key"

    await ws.send_str(json.dumps({"t": "ping", "n": 11}))
    assert await ws.receive_json() == {"t": "pong", "n": 11}
    await ws.close()


async def test_media_dispatch(client: ClientSession, server: PocketDeskServer) -> None:
    token = await pair_token(client, server)
    ws, reply = await auth_ws(client, server, token)
    assert "media" in reply["caps"]
    await ws.send_str(json.dumps({"t": "media", "a": "playpause"}))
    await ws.send_str(json.dumps({"t": "present", "a": "next"}))
    await ws.send_str(json.dumps({"t": "ping", "n": 15}))
    assert await ws.receive_json() == {"t": "pong", "n": 15}
    assert ("media", "playpause") in server.injectors.media.calls
    assert ("present", "next") in server.injectors.media.calls
    await ws.close()


async def test_typed_text_is_not_logged(
    client: ClientSession,
    server: PocketDeskServer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    canary = "CANARY-ñ-😀"
    with caplog.at_level(logging.INFO):
        await ws.send_str(json.dumps({"t": "text", "s": canary}))
        await ws.send_str(json.dumps({"t": "ping", "n": 12}))
        assert await ws.receive_json() == {"t": "pong", "n": 12}
    assert canary not in caplog.text
    await ws.close()


async def test_move_coalescing_keeps_total_delta(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    for dx, dy in ((1, 2), (3, 4), (-1, 0)):
        await ws.send_str(json.dumps({"t": "move", "dx": dx, "dy": dy}))
    for _ in range(100):
        moves = [call for call in server.injectors.mouse.calls if call[0] == "move"]
        if sum(call[1] for call in moves) == 3 and sum(call[2] for call in moves) == 6:
            break
        await asyncio.sleep(0.01)
    moves = [call for call in server.injectors.mouse.calls if call[0] == "move"]
    assert sum(call[1] for call in moves) == 3
    assert sum(call[2] for call in moves) == 6
    await ws.close()


async def test_text_rate_limit_reports_and_keeps_socket(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    for _ in range(21):
        await ws.send_str(json.dumps({"t": "text", "s": "a"}))
    assert (await ws.receive_json())["code"] == "rate_limited"

    await ws.send_str(json.dumps({"t": "ping", "n": 13}))
    assert await ws.receive_json() == {"t": "pong", "n": 13}
    await ws.close()


async def test_hotkey_rate_limit_reports(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, _ = await auth_ws(client, server, token)
    for _ in range(11):
        await ws.send_str(json.dumps({"t": "hotkey", "keys": ["ctrl", "c"]}))
    assert (await ws.receive_json())["code"] == "rate_limited"

    await ws.send_str(json.dumps({"t": "ping", "n": 14}))
    assert await ws.receive_json() == {"t": "pong", "n": 14}
    await ws.close()


async def test_root_serves_app_notice_without_web_client(
    client: ClientSession, server: PocketDeskServer
) -> None:
    index = await client.get(url(server, "/"), ssl=False)
    assert index.status == 200
    assert index.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src" in index.headers["Content-Security-Policy"]
    body = await index.text()
    assert "PocketDesk" in body and "app" in body.lower()
    index.close()

    for path in ("/app.js", "/style.css", "/index.html", "/protocol.js"):
        response = await client.get(url(server, path), ssl=False)
        assert response.status == 404, path
        response.close()


async def test_release_messages_bypass_rate_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    clock = FakeClock()
    instance = make_server(tmp_path, monkeypatch, clock=clock)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        # Exhaust the pointer bucket, then release a held button anyway.
        for _ in range(201):
            await ws.send_str(json.dumps({"t": "move", "dx": 1, "dy": 0}))
        assert (await ws.receive_json())["code"] == "rate_limited"
        await ws.send_str(json.dumps({"t": "up", "b": "left"}))
        # Exhaust the text bucket, then release a held modifier key.
        for _ in range(21):
            await ws.send_str(json.dumps({"t": "text", "s": "a"}))
        assert (await ws.receive_json())["code"] == "rate_limited"
        await ws.send_str(json.dumps({"t": "key", "k": "ctrl", "a": "up"}))
        await ws.send_str(json.dumps({"t": "ping", "n": 77}))
        assert await ws.receive_json() == {"t": "pong", "n": 77}
        assert ("up", "left") in instance.injectors.mouse.calls
        assert ("key", "ctrl", "up") in instance.injectors.keyboard.calls
        await ws.close()
    finally:
        await instance.stop()


async def test_key_batch_presses_in_order(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    ws, reply = await auth_ws(client, server, token)
    assert "key_batch" in reply["caps"]
    await ws.send_str(
        json.dumps({"t": "key_batch", "keys": ["backspace", "backspace", "left"]})
    )
    await ws.send_str(json.dumps({"t": "ping", "n": 31}))
    assert await ws.receive_json() == {"t": "pong", "n": 31}
    assert server.injectors.keyboard.calls == [  # type: ignore[attr-defined]
        ("key", "backspace", "press"),
        ("key", "backspace", "press"),
        ("key", "left", "press"),
    ]
    await ws.close()


async def test_pointer_rate_limit_closes_after_abuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    clock = FakeClock()
    instance = make_server(tmp_path, monkeypatch, clock=clock)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        for window in range(3):
            for _ in range(201):
                await ws.send_str(json.dumps({"t": "move", "dx": 1, "dy": 0}))
            message = await asyncio.wait_for(ws.receive(), timeout=5.0)
            assert message.type is WSMsgType.TEXT
            assert json.loads(message.data)["code"] == "rate_limited"

            if window < 2:
                await ws.send_str(json.dumps({"t": "ping", "n": window}))
                while True:
                    reply = await ws.receive_json()
                    if reply.get("t") == "pong":
                        break
                clock.advance(1.5)
            else:
                close = await asyncio.wait_for(ws.receive(), timeout=5.0)
                assert close.type is WSMsgType.CLOSE
                assert close.data == 4413
    finally:
        await instance.stop()


@pytest.mark.parametrize(
    ("address", "allowed"),
    [
        ("127.0.0.1", True),
        ("192.168.1.10", True),
        ("10.0.0.2", True),
        ("169.254.1.1", True),
        ("fe80::1%eth0", True),
        ("::1", True),
        ("fd00::1", True),
        ("::ffff:192.168.1.5", True),
        ("100.64.0.1", False),
        ("192.0.0.1", False),
        ("198.18.0.1", False),
        ("8.8.8.8", False),
        ("1.1.1.1", False),
        ("not-an-ip", False),
        (None, False),
    ],
)
def test_private_ip_filter(address: str | None, allowed: bool) -> None:
    assert is_private_ip(address) is allowed


async def test_no_secrets_in_logs(
    client: ClientSession, server: PocketDeskServer, caplog: pytest.LogCaptureFixture
) -> None:
    code = server.pairing.current_code()
    with caplog.at_level(logging.INFO):
        landing = await client.get(
            url(server, f"/?code={code}&fp={'a' * 64}"), ssl=False
        )
        assert landing.status == 200
        response = await client.post(
            url(server, "/pair"),
            json={"code": code, "device": "Pixel 8"},
            ssl=False,
        )
        token = str((await response.json())["token"])
        _, reply = await auth_ws(client, server, token)
    assert reply["t"] == "hello_ok"
    assert token not in caplog.text
    assert code not in caplog.text
