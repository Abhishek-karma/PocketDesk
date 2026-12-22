"""Abuse-limit and duplicate/stale socket tests for the relay (R6)."""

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


async def _recv_close(ws, timeout: float = 5.0) -> int | None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        msg = await asyncio.wait_for(ws.receive(), timeout=timeout)
        if msg.type == WSMsgType.CLOSE:
            return msg.data
    raise AssertionError("no close received")


@pytest.mark.asyncio
async def test_oversized_message_closes() -> None:
    service = new_service()
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            _s, reg = await register_pc(client, base, identity)
            pc_ws = await attach_pc_reg(client, base, reg)
            _s, match = await match_phone(client, base, reg["route_id"])
            phone_ws = await attach_phone(client, base, match)
            await pc_ws.send_bytes(b"x" * (1_048_576 + 1))
            assert await _recv_close(phone_ws) == 4409
            await pc_ws.close()
            await phone_ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_idle_timeout_closes() -> None:
    service = new_service(idle_timeout=0.1)
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            _s, reg = await register_pc(client, base, identity)
            pc_ws = await attach_pc_reg(client, base, reg)
            _s, match = await match_phone(client, base, reg["route_id"])
            phone_ws = await attach_phone(client, base, match)
            assert await _recv_close(phone_ws) == 4413
            await pc_ws.close()
            await phone_ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_max_relays_enforced() -> None:
    service = new_service(max_relays=1)
    runner, base = await start_relay(service)
    try:
        id1, id2 = new_identity(), new_identity()
        async with ClientSession() as client:
            _s, reg1 = await register_pc(client, base, id1)
            _s, reg2 = await register_pc(client, base, id2)
            pc1 = await attach_pc_reg(client, base, reg1)
            pc2 = await attach_pc_reg(client, base, reg2)
            _s, m1 = await match_phone(client, base, reg1["route_id"])
            _s, m2 = await match_phone(client, base, reg2["route_id"])
            phone1 = await attach_phone(client, base, m1)
            await asyncio.sleep(0.1)
            phone2 = await attach_phone(client, base, m2)
            assert await _recv_close(phone2) == 4413
            await pc1.send_bytes(b"x")
            msg = await asyncio.wait_for(phone1.receive(), timeout=5.0)
            assert msg.data == b"x"
            for ws in (pc1, pc2, phone1, phone2):
                await ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_kill_switch() -> None:
    service = new_service()
    service.kill()
    runner, base = await start_relay(service)
    try:
        async with ClientSession() as client:
            status, _data = await register_pc(client, base, new_identity())
            assert status == 503
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_duplicate_pc_replaces_stale_socket() -> None:
    service = new_service()
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            _s, reg1 = await register_pc(client, base, identity)
            pc1 = await attach_pc_reg(client, base, reg1)
            _s, reg2 = await register_pc(client, base, identity)
            assert reg2["route_id"] == reg1["route_id"]
            pc2 = await attach_pc_reg(client, base, reg2)
            assert await _recv_close(pc1) == 4413
            _s, match = await match_phone(client, base, reg1["route_id"])
            phone_ws = await attach_phone(client, base, match)
            await pc2.send_bytes(b"fresh")
            msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
            assert msg.data == b"fresh"
            await pc2.close()
            await phone_ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_max_pc_sockets_enforced() -> None:
    service = new_service(max_pc_sockets=1)
    runner, base = await start_relay(service)
    try:
        async with ClientSession() as client:
            _s, reg1 = await register_pc(client, base, new_identity())
            pc1 = await attach_pc_reg(client, base, reg1)
            _s, reg2 = await register_pc(client, base, new_identity())
            pc2 = await attach_pc_reg(client, base, reg2)
            assert await _recv_close(pc2) == 4413
            await pc1.close()
            await pc2.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_byte_rate_limit_closes() -> None:
    service = new_service(max_bytes_per_second=1000)
    runner, base = await start_relay(service)
    try:
        async with ClientSession() as client:
            _s, reg = await register_pc(client, base, new_identity())
            pc_ws = await attach_pc_reg(client, base, reg)
            _s, match = await match_phone(client, base, reg["route_id"])
            phone_ws = await attach_phone(client, base, match)
            await pc_ws.send_bytes(b"a" * 800)
            await pc_ws.send_bytes(b"b" * 800)
            assert await _recv_close(phone_ws) == 4413
            await pc_ws.close()
            await phone_ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_max_session_bytes_closes() -> None:
    service = new_service(max_session_bytes=1000)
    runner, base = await start_relay(service)
    try:
        async with ClientSession() as client:
            _s, reg = await register_pc(client, base, new_identity())
            pc_ws = await attach_pc_reg(client, base, reg)
            _s, match = await match_phone(client, base, reg["route_id"])
            phone_ws = await attach_phone(client, base, match)
            await pc_ws.send_bytes(b"a" * 600)
            await pc_ws.send_bytes(b"b" * 600)
            assert await _recv_close(phone_ws) == 4413
            await pc_ws.close()
            await phone_ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_per_pc_relay_limit_enforced() -> None:
    service = new_service(max_relays_per_pc=1)
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            _s, reg1 = await register_pc(client, base, identity)
            pc1 = await attach_pc_reg(client, base, reg1)
            _s, m1 = await match_phone(client, base, reg1["route_id"])
            phone1 = await attach_phone(client, base, m1)
            await asyncio.sleep(0.1)
            _s, reg2 = await register_pc(client, base, identity)
            pc2 = await attach_pc_reg(client, base, reg2)
            _s, m2 = await match_phone(client, base, reg1["route_id"])
            phone2 = await attach_phone(client, base, m2)
            assert await _recv_close(phone2) == 4413
            for ws in (pc1, pc2, phone1, phone2):
                await ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_register_rate_limit() -> None:
    service = new_service(register_rate_per_min=1, global_rate_per_min=100)
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            status1, _ = await register_pc(client, base, identity)
            status2, data2 = await register_pc(client, base, identity)
            assert status1 == 200
            assert status2 == 429 and data2["error"] == "rate_limited"
    finally:
        await runner.cleanup()
