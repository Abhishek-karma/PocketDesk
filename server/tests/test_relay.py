"""Tests for the self-hosted byte relay (R6, signed+header API)."""

from __future__ import annotations

import asyncio

import pytest
from aiohttp import ClientSession, WSMsgType

from relay_support import (
    attach_pc_reg,
    attach_phone,
    match_phone,
    new_identity,
    new_service,
    register_pc,
    start_relay,
)


@pytest.fixture
async def relay_base():
    service = new_service()
    runner, base = await start_relay(service)
    yield service, base
    await runner.cleanup()


@pytest.mark.asyncio
async def test_byte_relay_forwards(relay_base) -> None:
    _service, base = relay_base
    identity = new_identity()
    async with ClientSession() as client:
        status, reg = await register_pc(client, base, identity)
        assert status == 200
        pc_ws = await attach_pc_reg(client, base, reg)
        status, match = await match_phone(client, base, reg["route_id"])
        assert status == 200
        assert match["relay_url"].endswith("/relay/phone")
        assert "token=" not in match["relay_url"]
        phone_ws = await attach_phone(client, base, match)

        await pc_ws.send_bytes(b"hello")
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.BINARY and msg.data == b"hello"
        await phone_ws.send_bytes(b"world")
        msg = await asyncio.wait_for(pc_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.BINARY and msg.data == b"world"
        await pc_ws.close()
        await phone_ws.close()


@pytest.mark.asyncio
async def test_unknown_token_closes(relay_base) -> None:
    _service, base = relay_base
    async with ClientSession() as client:
        for path in ("/relay/phone", "/relay/pc"):
            ws = await client.ws_connect(
                f"{base.replace('http', 'ws')}{path}",
                headers={"Authorization": "Bearer bad"},
            )
            msg = await ws.receive()
            assert msg.type == WSMsgType.CLOSE
            assert msg.data == 4401
            await ws.close()


@pytest.mark.asyncio
async def test_disconnect_propagates(relay_base) -> None:
    _service, base = relay_base
    identity = new_identity()
    async with ClientSession() as client:
        _status, reg = await register_pc(client, base, identity)
        pc_ws = await attach_pc_reg(client, base, reg)
        _status, match = await match_phone(client, base, reg["route_id"])
        phone_ws = await attach_phone(client, base, match)
        await pc_ws.close()
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.type == WSMsgType.CLOSE
        await phone_ws.close()


@pytest.mark.asyncio
async def test_concurrent_sessions(relay_base) -> None:
    _service, base = relay_base
    id1 = new_identity()
    id2 = new_identity()
    async with ClientSession() as client:
        _s1, reg1 = await register_pc(client, base, id1)
        _s2, reg2 = await register_pc(client, base, id2)
        pc1 = await attach_pc_reg(client, base, reg1)
        pc2 = await attach_pc_reg(client, base, reg2)
        _s, m1 = await match_phone(client, base, reg1["route_id"])
        _s, m2 = await match_phone(client, base, reg2["route_id"])
        phone1 = await attach_phone(client, base, m1)
        phone2 = await attach_phone(client, base, m2)
        await pc1.send_bytes(b"a")
        msg = await asyncio.wait_for(phone1.receive(), timeout=5.0)
        assert msg.data == b"a"
        await pc2.send_bytes(b"b")
        msg = await asyncio.wait_for(phone2.receive(), timeout=5.0)
        assert msg.data == b"b"
        for ws in (pc1, pc2, phone1, phone2):
            await ws.close()
