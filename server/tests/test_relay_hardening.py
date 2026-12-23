"""Abuse-limit and duplicate/stale socket tests for the relay (R6)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from aiohttp import ClientSession, WSMsgType

import pocketdesk.relay.service as relay_service_module
from pocketdesk.relay import pump as pump_module
from pocketdesk.relay.pump import Tunnel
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
async def test_frame_rate_limit_closes() -> None:
    service = new_service(max_frames_per_second=3)
    runner, base = await start_relay(service)
    try:
        async with ClientSession() as client:
            _s, reg = await register_pc(client, base, new_identity())
            pc_ws = await attach_pc_reg(client, base, reg)
            _s, match = await match_phone(client, base, reg["route_id"])
            phone_ws = await attach_phone(client, base, match)
            for _ in range(4):
                await pc_ws.send_bytes(b"x")
            assert await _recv_close(phone_ws) == 4413
            await pc_ws.close()
            await phone_ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_rate_window_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr(
        pump_module, "time", SimpleNamespace(monotonic=lambda: now[0])
    )
    pc_ws = _FakeWS()
    phone_ws = _FakeWS()
    tunnel = Tunnel(
        pc_ws,  # type: ignore[arg-type]
        phone_ws,  # type: ignore[arg-type]
        idle_timeout=1.0,
        max_message_bytes=1000,
        max_session_bytes=10_000,
        max_bytes_per_second=1200,
        max_frames_per_second=2,
    )
    msg = SimpleNamespace(type=WSMsgType.BINARY, data=b"x" * 600)
    assert await tunnel.forward(pc_ws, phone_ws, msg) is True  # type: ignore[arg-type]
    assert await tunnel.forward(pc_ws, phone_ws, msg) is True  # type: ignore[arg-type]
    now[0] = 1.1
    # The old window expired, so new frames and bytes fit again.
    assert await tunnel.forward(pc_ws, phone_ws, msg) is True  # type: ignore[arg-type]
    assert await tunnel.forward(pc_ws, phone_ws, msg) is True  # type: ignore[arg-type]
    tiny = SimpleNamespace(type=WSMsgType.BINARY, data=b"x")
    assert (
        await tunnel.forward(pc_ws, phone_ws, tiny)  # type: ignore[arg-type]
        is False
    )
    assert pc_ws.close_codes == [4413]
    assert phone_ws.close_codes == [4413]


@pytest.mark.asyncio
async def test_idle_pc_socket_closes() -> None:
    service = new_service(idle_timeout=0.1)
    runner, base = await start_relay(service)
    try:
        async with ClientSession() as client:
            _s, reg = await register_pc(client, base, new_identity())
            pc_ws = await attach_pc_reg(client, base, reg)
            assert await _recv_close(pc_ws) == 4413
            await pc_ws.close()
    finally:
        await runner.cleanup()


class _FakeWS:
    def __init__(self, *, block_send: bool = False) -> None:
        self.closed = False
        self.block_send = block_send
        self.close_codes: list[int] = []

    async def send_bytes(self, _data: bytes) -> None:
        if self.block_send:
            await asyncio.Event().wait()

    async def close(
        self, code: int = 1000, message: bytes = b"", drain: bool = True
    ) -> None:
        self.closed = True
        self.close_codes.append(code)


@pytest.mark.asyncio
async def test_slow_receiver_send_timeout_closes_pair() -> None:
    pc_ws = _FakeWS()
    phone_ws = _FakeWS(block_send=True)
    tunnel = Tunnel(
        pc_ws,  # type: ignore[arg-type]
        phone_ws,  # type: ignore[arg-type]
        idle_timeout=0.05,
        max_message_bytes=1024,
        max_session_bytes=1024,
        max_bytes_per_second=1024,
        max_frames_per_second=100,
    )
    msg = SimpleNamespace(type=WSMsgType.BINARY, data=b"x")
    assert await tunnel.forward(pc_ws, phone_ws, msg) is False  # type: ignore[arg-type]
    assert pc_ws.close_codes == [4413]
    assert phone_ws.close_codes == [4413]


@pytest.mark.asyncio
async def test_slow_close_does_not_hold_global_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = new_service(max_pc_sockets=0)
    real_close = relay_service_module.force_close
    entered = asyncio.Event()
    release = asyncio.Event()

    async def slow_close(
        ws, code: int = 1000, message: bytes = b""
    ) -> None:
        entered.set()
        await release.wait()
        await real_close(ws, code, message)

    monkeypatch.setattr(relay_service_module, "force_close", slow_close)
    runner, base = await start_relay(service)
    try:
        async with ClientSession() as client:
            _s, reg = await register_pc(client, base, new_identity())
            pc_ws = await asyncio.wait_for(
                attach_pc_reg(client, base, reg), timeout=2.0
            )
            await asyncio.wait_for(entered.wait(), timeout=2.0)
            assert not service._lock.locked()
            async with service._lock:
                pass
            release.set()
            assert await _recv_close(pc_ws) == 4413
            await pc_ws.close()
    finally:
        release.set()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_relay_cleanup_closes_active_pair() -> None:
    service = new_service()
    runner, base = await start_relay(service)
    async with ClientSession() as client:
        _s, reg = await register_pc(client, base, new_identity())
        pc_ws = await attach_pc_reg(client, base, reg)
        _s, match = await match_phone(client, base, reg["route_id"])
        phone_ws = await attach_phone(client, base, match)
        await pc_ws.send_bytes(b"alive")
        msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
        assert msg.data == b"alive"
        await asyncio.wait_for(runner.cleanup(), timeout=3.0)
        assert await _recv_close(pc_ws) == 1001
        assert await _recv_close(phone_ws) == 1001
        await pc_ws.close()
        await phone_ws.close()
    assert not service._active_pairs
    assert service.active_relays == 0
    assert service._route_relays == {}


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
