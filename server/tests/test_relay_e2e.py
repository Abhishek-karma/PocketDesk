"""End-to-end relay handshake tests (R6): phone reaches the PC through the relay."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSMsgType, web
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.relay.service import RelayService

WEB_DIR = Path(__file__).parents[1] / "web"


@pytest.fixture
async def relay_and_pc(tmp_path, monkeypatch):
    service = RelayService(require_tls=False)
    app = service.app()
    runner = web.AppRunner(app)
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
    from pocketdesk.input.base import Injectors

    server = PocketDeskServer(
        settings,
        web_dir=WEB_DIR,
        injectors=Injectors(),
        screen_source=None,
    )
    await server.start()
    rc = server._relay_client
    for _ in range(100):
        rc = server._relay_client
        if rc is not None and rc.route_id:
            break
        await asyncio.sleep(0.1)
    assert rc is not None and rc.route_id
    # Wait for the PC socket to be live on the relay.
    for _ in range(100):
        if rc.route_id in service.active_routes:
            break
        await asyncio.sleep(0.1)
    assert rc.route_id in service.active_routes
    route_id = rc.route_id

    yield relay_base, server, service, route_id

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


def _non_loopback_ipv4() -> str | None:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))
        address = probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()
    if not address or address.startswith("127."):
        return None
    return address


async def _start_bridge(phone_ws, host: str = "127.0.0.1"):
    async def handle(reader, writer):
        async def tcp_to_ws():
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                await phone_ws.send_bytes(data)

        async def ws_to_tcp():
            async for msg in phone_ws:
                if msg.type == WSMsgType.BINARY:
                    writer.write(msg.data)
                    await writer.drain()
                elif msg.type == WSMsgType.TEXT:
                    writer.write(msg.data.encode("utf-8"))
                    await writer.drain()
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR, WSMsgType.CLOSED):
                    break
            with contextlib.suppress(Exception):
                writer.close()

        await asyncio.gather(tcp_to_ws(), ws_to_tcp())

    srv = await asyncio.start_server(handle, host, 0)
    port = srv.sockets[0].getsockname()[1]

    async def serve():
        async with srv:
            await srv.serve_forever()

    task = asyncio.ensure_future(serve())
    return port, task, srv


@asynccontextmanager
async def _relay_ws(relay_base: str, route_id: str, host: str = "127.0.0.1"):
    """Connect a TLS client to the PC through the relay like the phone app."""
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
        bridge_port, bridge_task, bridge_srv = await _start_bridge(phone_ws, host)
        try:
            async with ClientSession() as client2:
                ws = await client2.ws_connect(
                    f"https://{host}:{bridge_port}/ws", ssl=False
                )
                try:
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


async def test_relay_handshake_end_to_end(relay_and_pc):
    relay_base, server, _service, route_id = relay_and_pc
    assert server._relay_client.local_port != server.port
    record, key = _issue_key_device(server)

    async with _relay_ws(relay_base, route_id) as ws:
        challenge = await ws.receive_json()
        assert challenge["t"] == "challenge"
        await ws.send_str(json.dumps(_signed_hello(server, record, key, "relay-nonce")))
        reply = await ws.receive_json()
        assert reply["t"] == "hello_ok"


async def test_relay_rejects_v1_and_legacy_then_lan_v1_works(relay_and_pc):
    relay_base, server, _service, route_id = relay_and_pc
    token = await asyncio.to_thread(server.tokens.issue, "LegacyPhone")

    async with _relay_ws(relay_base, route_id) as ws:
        await ws.receive_json()  # challenge
        await ws.send_str(
            json.dumps({"t": "hello", "v": 1, "token": token, "device": "LegacyPhone"})
        )
        reply = await ws.receive_json()
        assert reply.get("code") == "forbidden"
        close = await asyncio.wait_for(ws.receive(), timeout=5.0)
        assert close.type == WSMsgType.CLOSE
        assert close.data == 4403

    async with _relay_ws(relay_base, route_id) as ws:
        await ws.receive_json()  # challenge
        await ws.send_str(
            json.dumps(
                {
                    "t": "hello_v2",
                    "v": 2,
                    "device_id": "",
                    "nonce": "relay-legacy-nonce",
                    "signature": "",
                    "token": token,
                    "timestamp": int(time.time()),
                }
            )
        )
        reply = await ws.receive_json()
        assert reply.get("code") == "forbidden"
        close = await asyncio.wait_for(ws.receive(), timeout=5.0)
        assert close.type == WSMsgType.CLOSE
        assert close.data == 4403

    # Normal LAN v1 pairing and auth still work on the main listener.
    async with ClientSession() as http:
        resp = await http.post(
            f"https://127.0.0.1:{server.port}/pair",
            json={"code": server.pairing.current_code(), "device": "LanPhone"},
            ssl=False,
        )
        assert resp.status == 200
        lan_token = (await resp.json())["token"]
        ws = await http.ws_connect(f"https://127.0.0.1:{server.port}/ws", ssl=False)
        await ws.receive_json()  # challenge
        await ws.send_str(
            json.dumps({"t": "hello", "v": 1, "token": lan_token, "device": "LanPhone"})
        )
        reply = await ws.receive_json()
        assert reply["t"] == "hello_ok"
        await ws.close()


async def test_relay_session_over_non_loopback_interface(tmp_path, monkeypatch) -> None:
    host = _non_loopback_ipv4()
    if host is None:
        pytest.skip("no non-loopback IPv4 interface")
    service = RelayService(require_tls=False)
    runner = web.AppRunner(service.app())
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", 0)
    await site.start()
    relay_port = site._server.sockets[0].getsockname()[1]
    relay_base = f"http://{host}:{relay_port}"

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
    from pocketdesk.input.base import Injectors

    server = PocketDeskServer(
        settings,
        web_dir=WEB_DIR,
        injectors=Injectors(),
        screen_source=None,
    )
    await server.start()
    try:
        rc = server._relay_client
        assert rc is not None
        for _ in range(100):
            if rc.route_id and rc.route_id in service.active_routes:
                break
            await asyncio.sleep(0.1)
        assert rc.route_id in service.active_routes
        # The PC registered through the relay and got a non-loopback ws URL.
        assert rc.pc_relay_url.startswith(f"ws://{host}:{relay_port}/")
        record, key = _issue_key_device(server)

        async with _relay_ws(relay_base, rc.route_id, host=host) as ws:
            challenge = await ws.receive_json()
            assert challenge["t"] == "challenge"
            await ws.send_str(
                json.dumps(_signed_hello(server, record, key, "second-net-nonce"))
            )
            reply = await ws.receive_json()
            assert reply["t"] == "hello_ok"
    finally:
        await server.stop()
        await runner.cleanup()


async def test_relay_logs_no_plaintext_marker(
    relay_and_pc, caplog: pytest.LogCaptureFixture
) -> None:
    relay_base, server, service, route_id = relay_and_pc
    record, key = _issue_key_device(server)
    canary = "RELAY-CANARY-7f3a9c"
    codes: list[str] = []
    server.ws_server.on_approval_required = lambda _name, code: codes.append(code)

    with caplog.at_level(logging.DEBUG):
        async with _relay_ws(relay_base, route_id) as ws:
            await ws.receive_json()  # challenge
            await ws.send_str(
                json.dumps(_signed_hello(server, record, key, "relay-marker-nonce"))
            )
            reply = await ws.receive_json()
            assert reply["t"] == "hello_ok"
            for _ in range(100):
                if codes:
                    break
                await asyncio.sleep(0.01)
            assert codes, "missing pending approval code"
            await ws.send_str(json.dumps({"t": "approve_request", "code": codes[-1]}))
            approved = await ws.receive_json()
            assert approved["t"] == "session_approved"
            await ws.send_str(json.dumps({"t": "text", "s": canary}))
            await ws.send_str(json.dumps({"t": "ping", "n": 1}))
            assert await ws.receive_json() == {"t": "pong", "n": 1}

    assert canary not in caplog.text
    assert canary not in repr(vars(service))


@pytest.mark.asyncio
async def test_phone_reconnect_after_drop(relay_and_pc):
    relay_base, server, service, route_id = relay_and_pc
    record, key = _issue_key_device(server)
    for nonce in ("reconnect-nonce-1", "reconnect-nonce-2"):
        for _ in range(200):
            if route_id in service.active_routes:
                break
            await asyncio.sleep(0.05)
        assert route_id in service.active_routes
        async with _relay_ws(relay_base, route_id) as ws:
            challenge = await ws.receive_json()
            assert challenge["t"] == "challenge"
            await ws.send_str(json.dumps(_signed_hello(server, record, key, nonce)))
            reply = await ws.receive_json()
            assert reply["t"] == "hello_ok"


@pytest.mark.asyncio
async def test_relay_restart_recovery(tmp_path, monkeypatch):
    from relay_support import new_service

    first = new_service()
    runner1 = web.AppRunner(first.app(), access_log=None)
    await runner1.setup()
    site1 = web.TCPSite(runner1, "127.0.0.1", 0)
    await site1.start()
    port = site1._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"

    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    from pocketdesk.transport.discovery import Discovery

    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="RESTART-PC",
        pairing_global_rate_per_min=1000,
        relay_url=base,
    )
    from pocketdesk.input.base import Injectors

    server = PocketDeskServer(
        settings,
        web_dir=WEB_DIR,
        injectors=Injectors(),
        screen_source=None,
    )
    await server.start()
    try:
        rc = server._relay_client
        assert rc is not None
        for _ in range(100):
            if rc.route_id and rc.route_id in first.active_routes:
                break
            await asyncio.sleep(0.1)
        route_id = rc.route_id
        assert route_id in first.active_routes

        await runner1.cleanup()
        second = new_service()
        runner2 = web.AppRunner(second.app(), access_log=None)
        await runner2.setup()
        site2 = web.TCPSite(runner2, "127.0.0.1", port)
        await site2.start()
        try:
            for _ in range(150):
                if route_id in second.active_routes:
                    break
                await asyncio.sleep(0.1)
            assert route_id in second.active_routes
            # The relay is new, but the PC kept the same stable route id.
            assert rc.route_id == route_id
            async with _relay_ws(base, route_id) as ws:
                challenge = await ws.receive_json()
                assert challenge["t"] == "challenge"
                record, key = _issue_key_device(server)
                await ws.send_str(
                    json.dumps(
                        _signed_hello(server, record, key, "after-restart-nonce")
                    )
                )
                reply = await ws.receive_json()
                assert reply["t"] == "hello_ok"
        finally:
            await runner2.cleanup()
    finally:
        await server.stop()
        await runner1.cleanup()
