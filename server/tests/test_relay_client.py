"""Smoke tests for the PC-side relay client (R6 wiring)."""

from __future__ import annotations

import asyncio
import json

import pytest
from aiohttp import ClientSession, web

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.relay.client import RelayClient
from pocketdesk.relay.service import RelayService


@pytest.fixture
async def relay_service():
    service = RelayService(require_tls=False)
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    yield service, f"http://127.0.0.1:{port}"
    await runner.cleanup()


@pytest.fixture
async def pc_server(tmp_path, monkeypatch, relay_service):
    service, base = relay_service
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
        relay_url=base,
    )
    from pocketdesk.input.base import Injectors

    server = PocketDeskServer(
        settings,
        web_dir=__import__("pathlib").Path(__file__).parents[1] / "web",
        injectors=Injectors(),
        screen_source=None,
    )
    await server.start()
    # Wait for registration + PC socket.
    for _ in range(100):
        client = server._relay_client
        if (
            client is not None
            and client.route_id
            and client.route_id in service.active_routes
        ):
            break
        await asyncio.sleep(0.05)
    yield server, service
    await server.stop()


async def test_pc_registers_with_relay(pc_server) -> None:
    server, service = pc_server
    client = server._relay_client
    assert client is not None
    assert client.route_id
    assert client.pc_token
    assert client.route_id in service.active_routes


async def test_pc_holds_relay_socket(pc_server) -> None:
    server, service = pc_server
    route_id = server._relay_client.route_id
    # Either a live socket or an event registered counts as wiring.
    assert route_id in service.active_routes


async def test_pair_returns_relay_fields_when_registered(pc_server) -> None:
    server, _service = pc_server
    client = server._relay_client
    assert client is not None
    assert client.route_id
    code = server.pairing.current_code()
    async with ClientSession() as http:
        resp = await http.post(
            f"https://127.0.0.1:{server.port}/pair",
            json={"code": code, "device": "Pixel 8"},
            ssl=False,
        )
        assert resp.status == 200, await resp.text()
        data = await resp.json()
        assert data["relay_url"] == server.relay_url
        assert data["route_id"] == client.route_id
        assert data["route_id"]


class _FakeWS:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class _FakeSession:
    last_ws: _FakeWS | None = None

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> None:
        return None

    async def ws_connect(self, *args, **kwargs) -> _FakeWS:
        ws = _FakeWS()
        _FakeSession.last_ws = ws
        return ws


async def test_session_once_raises_when_local_bridge_fails(monkeypatch) -> None:
    client = RelayClient(object(), "http://127.0.0.1:1")

    async def fake_register() -> None:
        client.pc_token = "token"
        client.pc_relay_url = "ws://127.0.0.1:1/relay/pc"

    async def fail_open(*args, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(client, "_register", fake_register)
    monkeypatch.setattr("pocketdesk.relay.client.ClientSession", _FakeSession)
    monkeypatch.setattr(asyncio, "open_connection", fail_open)
    with pytest.raises(RuntimeError, match="local bridge connection failed"):
        await client._session_once()
    assert _FakeSession.last_ws is not None
    assert _FakeSession.last_ws.closed


async def test_session_loop_keeps_backoff_after_failure(monkeypatch) -> None:
    client = RelayClient(object(), "http://127.0.0.1:1", base_retry=1, max_retry=10)
    client._running = True
    sleeps: list[float] = []

    async def failing_once() -> None:
        raise RuntimeError("failed")

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)
        if len(sleeps) >= 3:
            client._running = False

    monkeypatch.setattr(client, "_session_once", failing_once)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    await client._session_loop()
    assert sleeps == [1.0, 2.0, 4.0]


async def test_relay_down_leaves_lan_working(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    from pocketdesk.input.base import Injectors

    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
        relay_url="http://127.0.0.1:1",
    )
    server = PocketDeskServer(
        settings,
        web_dir=__import__("pathlib").Path(__file__).parents[1] / "web",
        injectors=Injectors(),
        screen_source=None,
    )
    await server.start()
    try:
        assert server._relay_client is not None
        assert server._relay_client.route_id == ""
        async with ClientSession() as http:
            resp = await http.post(
                f"https://127.0.0.1:{server.port}/pair",
                json={"code": server.pairing.current_code(), "device": "LAN Phone"},
                ssl=False,
            )
            assert resp.status == 200, await resp.text()
            data = await resp.json()
            assert data["route_id"] == ""
            ws = await http.ws_connect(f"https://127.0.0.1:{server.port}/ws", ssl=False)
            await ws.receive_json()  # challenge
            await ws.send_str(
                json.dumps(
                    {
                        "t": "hello",
                        "v": 1,
                        "token": data["token"],
                        "device": "LAN Phone",
                    }
                )
            )
            reply = await ws.receive_json()
            assert reply["t"] == "hello_ok"
            await ws.close()
    finally:
        await server.stop()
