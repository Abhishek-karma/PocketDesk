"""End-to-end relay handshake test (R6): phone reaches the PC through the relay."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSMsgType, web

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.relay.service import RelayService

WEB_DIR = Path(__file__).parents[1] / "web"


@pytest.fixture
async def relay_and_pc(tmp_path, monkeypatch):
    service = RelayService()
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
        if rc.route_id in service._pc_sockets:
            break
        await asyncio.sleep(0.1)
    assert rc.route_id in service._pc_sockets
    route_id = rc.route_id

    yield relay_base, server, service, route_id

    await server.stop()
    await runner.cleanup()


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
                if msg.type == WSMsgType.BINARY:
                    writer.write(msg.data)
                    await writer.drain()
                elif msg.type == WSMsgType.TEXT:
                    writer.write(msg.data.encode("utf-8"))
                    await writer.drain()
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR, WSMsgType.CLOSED):
                    break
            with __import__("contextlib").suppress(Exception):
                writer.close()

        await asyncio.gather(tcp_to_ws(), ws_to_tcp())

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]

    async def serve():
        async with srv:
            await srv.serve_forever()

    task = asyncio.ensure_future(serve())
    return port, task, srv


async def test_relay_handshake_end_to_end(relay_and_pc):
    relay_base, server, _service, route_id = relay_and_pc
    token = await asyncio.to_thread(server.tokens.issue, "RelayPhone")

    async with ClientSession() as client:
        resp = await client.post(f"{relay_base}/match", json={"route_id": route_id})
        assert resp.status == 200
        match = await resp.json()
        session_token = match["session_token"]
        phone_relay_url = match["relay_url"]

        phone_ws = await client.ws_connect(
            f"{phone_relay_url}?token={session_token}&role=phone"
        )
        bridge_port, bridge_task, bridge_srv = await _start_bridge(phone_ws)
        try:
            async with ClientSession() as client2:
                ws = await client2.ws_connect(
                    f"https://127.0.0.1:{bridge_port}/ws", ssl=False
                )
                challenge = await ws.receive_json()
                assert challenge["t"] == "challenge"
                await ws.send_str(
                    json.dumps(
                        {
                            "t": "hello_v2",
                            "v": 2,
                            "device_id": "",
                            "nonce": "relay-nonce",
                            "signature": "",
                            "token": token,
                            "timestamp": int(time.time()),
                        }
                    )
                )
                reply = await ws.receive_json()
                assert reply["t"] == "hello_ok"
                await ws.close()
        finally:
            bridge_srv.close()
            with __import__("contextlib").suppress(asyncio.CancelledError, Exception):
                await bridge_srv.wait_closed()
            bridge_task.cancel()
            with __import__("contextlib").suppress(asyncio.CancelledError, Exception):
                await bridge_task
            await phone_ws.close()


async def test_relay_logs_no_plaintext_marker(
    relay_and_pc, caplog: pytest.LogCaptureFixture
) -> None:
    relay_base, server, service, route_id = relay_and_pc
    token = await asyncio.to_thread(server.tokens.issue, "RelayPhone")
    canary = "RELAY-CANARY-7f3a9c"

    with caplog.at_level(logging.DEBUG):
        async with ClientSession() as client:
            resp = await client.post(f"{relay_base}/match", json={"route_id": route_id})
            assert resp.status == 200
            match = await resp.json()
            phone_ws = await client.ws_connect(
                f"{match['relay_url']}?token={match['session_token']}&role=phone"
            )
            bridge_port, bridge_task, bridge_srv = await _start_bridge(phone_ws)
            try:
                async with ClientSession() as client2:
                    ws = await client2.ws_connect(
                        f"https://127.0.0.1:{bridge_port}/ws", ssl=False
                    )
                    challenge = await ws.receive_json()
                    assert challenge["t"] == "challenge"
                    await ws.send_str(
                        json.dumps(
                            {
                                "t": "hello_v2",
                                "v": 2,
                                "device_id": "",
                                "nonce": "relay-marker-nonce",
                                "signature": "",
                                "token": token,
                                "timestamp": int(time.time()),
                            }
                        )
                    )
                    reply = await ws.receive_json()
                    assert reply["t"] == "hello_ok"
                    await ws.send_str(json.dumps({"t": "text", "s": canary}))
                    await ws.send_str(json.dumps({"t": "ping", "n": 1}))
                    assert await ws.receive_json() == {"t": "pong", "n": 1}
                    await ws.close()
            finally:
                bridge_srv.close()
                with __import__("contextlib").suppress(
                    asyncio.CancelledError, Exception
                ):
                    await bridge_srv.wait_closed()
                bridge_task.cancel()
                with __import__("contextlib").suppress(
                    asyncio.CancelledError, Exception
                ):
                    await bridge_task
                await phone_ws.close()

    assert canary not in caplog.text
    assert canary not in repr(vars(service))
