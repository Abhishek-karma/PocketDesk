from __future__ import annotations

import asyncio

import pytest
from aiohttp import ClientSession, WSMsgType, web

from pocketdesk.relay.service import RelayService


@pytest.fixture
async def relay_base():
    service = RelayService()
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    await runner.cleanup()


@pytest.fixture
async def relay_base_fast_idle():
    service = RelayService(idle_timeout=0.1)
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    await runner.cleanup()


@pytest.fixture
async def relay_base_one():
    service = RelayService(max_relays=1)
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    await runner.cleanup()


async def test_oversized_message_closes(relay_base) -> None:
    base = relay_base
    async with ClientSession() as client:
        resp = await client.post(f"{base}/register", json={})
        reg = await resp.json()
        pc_ws = await client.ws_connect(f"{base}/relay?token={reg['pc_token']}&role=pc")
        resp = await client.post(f"{base}/match", json={"route_id": reg["route_id"]})
        match = await resp.json()
        phone_ws = await client.ws_connect(
            f"{base}/relay?token={match['session_token']}&role=phone"
        )
        await pc_ws.send_bytes(b"x" * (1_048_576 + 1))
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 4409
        await pc_ws.close()
        await phone_ws.close()


async def test_idle_timeout_closes(relay_base_fast_idle) -> None:
    base = relay_base_fast_idle
    async with ClientSession() as client:
        resp = await client.post(f"{base}/register", json={})
        reg = await resp.json()
        pc_ws = await client.ws_connect(f"{base}/relay?token={reg['pc_token']}&role=pc")
        resp = await client.post(f"{base}/match", json={"route_id": reg["route_id"]})
        match = await resp.json()
        phone_ws = await client.ws_connect(
            f"{base}/relay?token={match['session_token']}&role=phone"
        )
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 4413
        await pc_ws.close()
        await phone_ws.close()


async def test_max_relays_enforced(relay_base_one) -> None:
    base = relay_base_one
    async with ClientSession() as client:
        resp1 = await client.post(f"{base}/register", json={})
        reg1 = await resp1.json()
        pc1 = await client.ws_connect(f"{base}/relay?token={reg1['pc_token']}&role=pc")
        resp2 = await client.post(f"{base}/register", json={})
        reg2 = await resp2.json()
        pc2 = await client.ws_connect(f"{base}/relay?token={reg2['pc_token']}&role=pc")

        resp = await client.post(f"{base}/match", json={"route_id": reg1["route_id"]})
        m1 = await resp.json()
        phone1 = await client.ws_connect(
            f"{base}/relay?token={m1['session_token']}&role=phone"
        )

        resp = await client.post(f"{base}/match", json={"route_id": reg2["route_id"]})
        m2 = await resp.json()
        phone2 = await client.ws_connect(
            f"{base}/relay?token={m2['session_token']}&role=phone"
        )
        msg = await asyncio.wait_for(phone2.receive(), timeout=5.0)
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 4413

        await pc1.close()
        await pc2.close()
        await phone1.close()
        await phone2.close()


async def test_kill_switch() -> None:
    service = RelayService()
    service.kill()
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    async with ClientSession() as client:
        resp = await client.post(f"{base}/register", json={})
        assert resp.status == 503
    await runner.cleanup()


async def test_duplicate_pc_closes(relay_base) -> None:
    base = relay_base
    async with ClientSession() as client:
        resp = await client.post(f"{base}/register", json={})
        reg = await resp.json()
        pc1 = await client.ws_connect(f"{base}/relay?token={reg['pc_token']}&role=pc")
        pc2 = await client.ws_connect(f"{base}/relay?token={reg['pc_token']}&role=pc")
        msg = await pc2.receive()
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 4413
        await pc1.close()
        await pc2.close()


async def test_byte_rate_limit_closes() -> None:
    service = RelayService(max_bytes_per_second=1000)
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    async with ClientSession() as client:
        resp = await client.post(f"{base}/register", json={})
        reg = await resp.json()
        pc_ws = await client.ws_connect(f"{base}/relay?token={reg['pc_token']}&role=pc")
        resp = await client.post(f"{base}/match", json={"route_id": reg["route_id"]})
        match = await resp.json()
        phone_ws = await client.ws_connect(
            f"{base}/relay?token={match['session_token']}&role=phone"
        )
        await pc_ws.send_bytes(b"a" * 800)
        await pc_ws.send_bytes(b"b" * 800)
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        while msg.type == WSMsgType.BINARY:
            msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 4413
        await pc_ws.close()
        await phone_ws.close()
    await runner.cleanup()


async def test_max_session_bytes_closes() -> None:
    service = RelayService(max_session_bytes=1000)
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    async with ClientSession() as client:
        resp = await client.post(f"{base}/register", json={})
        reg = await resp.json()
        pc_ws = await client.ws_connect(f"{base}/relay?token={reg['pc_token']}&role=pc")
        resp = await client.post(f"{base}/match", json={"route_id": reg["route_id"]})
        match = await resp.json()
        phone_ws = await client.ws_connect(
            f"{base}/relay?token={match['session_token']}&role=phone"
        )
        await pc_ws.send_bytes(b"a" * 600)
        await pc_ws.send_bytes(b"b" * 600)
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        while msg.type == WSMsgType.BINARY:
            msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 4413
        await pc_ws.close()
        await phone_ws.close()
    await runner.cleanup()


async def test_per_pc_relay_limit_enforced() -> None:
    service = RelayService(max_relays_per_pc=1)
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    async with ClientSession() as client:
        resp = await client.post(f"{base}/register", json={})
        reg = await resp.json()
        pc_ws = await client.ws_connect(f"{base}/relay?token={reg['pc_token']}&role=pc")
        resp = await client.post(f"{base}/match", json={"route_id": reg["route_id"]})
        m1 = await resp.json()
        phone1 = await client.ws_connect(
            f"{base}/relay?token={m1['session_token']}&role=phone"
        )
        await asyncio.sleep(0.1)
        resp = await client.post(f"{base}/match", json={"route_id": reg["route_id"]})
        m2 = await resp.json()
        phone2 = await client.ws_connect(
            f"{base}/relay?token={m2['session_token']}&role=phone"
        )
        msg = await asyncio.wait_for(phone2.receive(), timeout=5.0)
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 4413
        await pc_ws.close()
        await phone1.close()
        await phone2.close()
    await runner.cleanup()


async def test_register_rate_limit() -> None:
    service = RelayService(rate_limit=1)
    app = service.app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    async with ClientSession() as client:
        resp1 = await client.post(f"{base}/register", json={})
        assert resp1.status == 200
        resp2 = await client.post(f"{base}/register", json={})
        assert resp2.status == 429
    await runner.cleanup()
