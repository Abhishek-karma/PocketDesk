"""Tests for the R4 service/agent split and kill-agent cleanup."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings


def make_service_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agent_ipc_port: int = 0
) -> PocketDeskServer:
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
        service_mode=True,
        screen_source=None,
        agent_ipc_port=agent_ipc_port,
        web_dir=Path(__file__).parents[1] / "web",
    )


@pytest.fixture
async def server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[PocketDeskServer]:
    instance = make_service_server(tmp_path, monkeypatch)
    await instance.start()
    yield instance
    await instance.stop()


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


async def test_service_mode_starts_without_desktop_caps(
    client: ClientSession, server: PocketDeskServer
) -> None:
    assert server.service_mode is True
    assert server.agent_connected is False
    assert "mouse" not in server.ws_server._capabilities
    assert "files" in server.ws_server._capabilities


async def test_register_agent_enables_caps_and_connect(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    await server.register_agent()
    assert server.agent_connected is True
    assert "mouse" in server.ws_server._capabilities

    ws, reply = await auth_ws(client, server, token)
    assert reply["t"] == "hello_ok"
    assert "mouse" in reply["caps"]
    await ws.close()


async def test_kill_agent_closes_sessions(
    client: ClientSession, server: PocketDeskServer
) -> None:
    token = await pair_token(client, server)
    await server.register_agent()
    ws, reply = await auth_ws(client, server, token)
    assert reply["t"] == "hello_ok"

    await server.unregister_agent()
    close = None
    for _ in range(10):
        message = await asyncio.wait_for(ws.receive(), timeout=5.0)
        if message.type is WSMsgType.CLOSE:
            close = message
            break
    assert close is not None
    assert close.type is WSMsgType.CLOSE
    assert close.data == 4401
    assert server.agent_connected is False
    assert "mouse" not in server.ws_server._capabilities
    assert "files" in server.ws_server._capabilities


import contextlib


async def test_agent_ipc_rejects_missing_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    instance = make_service_server(tmp_path, monkeypatch, agent_ipc_port=8766)
    await instance.start()
    assert instance._agent_ipc is not None
    port = instance._agent_ipc._site.sockets[0].getsockname()[1]
    try:
        _reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b'{"t":"hello"}\n')
        await writer.drain()
        await asyncio.sleep(0.2)
        assert instance.agent_connected is False
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
    finally:
        await instance.stop()


async def test_agent_ipc_accepts_valid_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    instance = make_service_server(tmp_path, monkeypatch, agent_ipc_port=8766)
    await instance.start()
    assert instance._agent_ipc is not None
    port = instance._agent_ipc._site.sockets[0].getsockname()[1]
    from pocketdesk.agent_ipc import agent_token_path

    token = agent_token_path(instance.settings).read_text(encoding="utf-8").strip()
    try:
        _reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write((json.dumps({"t": "hello", "token": token}) + "\n").encode())
        await writer.drain()
        for _ in range(20):
            if instance.agent_connected:
                break
            await asyncio.sleep(0.05)
        assert instance.agent_connected is True
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        for _ in range(20):
            if not instance.agent_connected:
                break
            await asyncio.sleep(0.05)
        assert instance.agent_connected is False
    finally:
        await instance.stop()
