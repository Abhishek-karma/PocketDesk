"""Tests for the self-hosted byte relay (R6)."""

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


async def test_byte_relay_forwards(relay_base) -> None:
    base = relay_base
    async with ClientSession() as client:
        resp = await client.post(
            f"{base}/register", json={"device_id": "pc1", "fingerprint": "fp"}
        )
        reg = await resp.json()
        route_id = reg["route_id"]
        pc_token = reg["pc_token"]

        # PC connects to relay waiting socket.
        pc_ws = await client.ws_connect(f"{base}/relay?token={pc_token}&role=pc")

        # Phone matches.
        resp = await client.post(f"{base}/match", json={"route_id": route_id})
        match = await resp.json()
        phone_token = match["session_token"]

        # Phone connects to relay.
        phone_ws = await client.ws_connect(
            f"{base}/relay?token={phone_token}&role=phone"
        )

        await pc_ws.send_bytes(b"hello")
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.BINARY
        assert msg.data == b"hello"

        await phone_ws.send_bytes(b"world")
        msg = await asyncio.wait_for(pc_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.BINARY
        assert msg.data == b"world"

        await pc_ws.close()
        await phone_ws.close()


async def test_unknown_token_closes(relay_base) -> None:
    base = relay_base
    async with ClientSession() as client:
        ws = await client.ws_connect(f"{base}/relay?token=bad&role=phone")
        msg = await ws.receive()
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 4401
        await ws.close()


async def test_disconnect_propagates(relay_base) -> None:
    base = relay_base
    async with ClientSession() as client:
        resp = await client.post(f"{base}/register", json={})
        reg = await resp.json()
        pc_token = reg["pc_token"]
        pc_ws = await client.ws_connect(f"{base}/relay?token={pc_token}&role=pc")

        resp = await client.post(f"{base}/match", json={"route_id": reg["route_id"]})
        match = await resp.json()
        phone_ws = await client.ws_connect(
            f"{base}/relay?token={match['session_token']}&role=phone"
        )

        await pc_ws.close()
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.CLOSE
        await phone_ws.close()


async def test_concurrent_sessions(relay_base) -> None:
    base = relay_base
    async with ClientSession() as client:
        # Two PCs.
        resp1 = await client.post(f"{base}/register", json={})
        reg1 = await resp1.json()
        pc1 = await client.ws_connect(
            f"{base}/relay?token={reg1['pc_token']}&role=pc"
        )
        resp2 = await client.post(f"{base}/register", json={})
        reg2 = await resp2.json()
        pc2 = await client.ws_connect(
            f"{base}/relay?token={reg2['pc_token']}&role=pc"
        )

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

        await pc1.send_bytes(b"a")
        msg = await asyncio.wait_for(phone1.receive(), timeout=5.0)
        assert msg.data == b"a"
        await pc2.send_bytes(b"b")
        msg = await asyncio.wait_for(phone2.receive(), timeout=5.0)
        assert msg.data == b"b"

        await pc1.close()
        await pc2.close()
        await phone1.close()
        await phone2.close()

