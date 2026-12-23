"""R6 relay security tests: tokens, signatures, TLS, matching, validation."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.relay.limits import (
    BoundedReplayCache,
    ReplayCacheFull,
    SlidingWindowLimiter,
)
from pocketdesk.relay.tokens import (
    TokenError,
    derive_route_id,
    issue_token,
    public_key_from_b64,
    verify_token,
)
from relay_support import (
    attach_pc,
    attach_pc_reg,
    attach_phone,
    match_phone,
    new_identity,
    new_service,
    register_pc,
    start_relay,
    wait_route,
)


async def _close_details(ws, timeout: float = 5.0) -> tuple[int | None, str]:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        msg = await asyncio.wait_for(ws.receive(), timeout=timeout)
        if msg.type == WSMsgType.CLOSE:
            return msg.data, str(msg.extra)
    raise AssertionError("no close received")


async def _close_code(ws, timeout: float = 5.0) -> int | None:
    code, _reason = await _close_details(ws, timeout)
    return code


@pytest.mark.asyncio
async def test_registration_rejects_bad_signature_route_stale_nonce() -> None:
    service = new_service()
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            status, data = await register_pc(client, base, identity, signature="A" * 86)
            assert status == 401 and data["error"] == "bad_signature"

            status, data = await register_pc(
                client, base, identity, route_id="r_" + "0" * 32
            )
            assert status == 403 and data["error"] == "bad_route"

            status, data = await register_pc(
                client, base, identity, fingerprint="0" * 64
            )
            assert status == 403 and data["error"] == "bad_route"

            stale = int(time.time()) - 600
            status, data = await register_pc(client, base, identity, timestamp=stale)
            assert status == 401 and data["error"] == "stale_timestamp"

            nonce = "fixed-nonce-for-replay-test"
            status, _ = await register_pc(client, base, identity, nonce=nonce)
            assert status == 200
            status, data = await register_pc(client, base, identity, nonce=nonce)
            assert status == 401 and data["error"] == "replayed_nonce"
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_token_expiry_role_route_and_replay() -> None:
    service = new_service()
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        route = "r_" + "a" * 32
        now = int(time.time())
        expired = issue_token(
            service._signing_key,
            typ="pc",
            route_id=route,
            iat=now - 100,
            exp=now - 1,
            jti="expired-token-replay-id",
        )
        async with ClientSession() as client:
            ws = await attach_pc(client, base, expired)
            assert await _close_code(ws) == 4401
            await ws.close()

            # Expired and wrong route tokens fail verification directly.
            with pytest.raises(TokenError) as exc:
                verify_token(
                    expired,
                    public_key_from_b64(service.public_key_b64),
                    now=time.time(),
                    expected_typ="pc",
                )
            assert exc.value.code == "token_expired"

            _s, reg = await register_pc(client, base, identity)
            pc_ws = await attach_pc_reg(client, base, reg)
            # Replaying the same pc token is rejected.
            dup = await attach_pc(client, base, str(reg["pc_token"]))
            assert await _close_code(dup) == 4401
            await dup.close()

            # Wrong role: pc token on the phone path.
            wrong = await attach_pc(
                client, base, str(reg["pc_token"]), path="/relay/phone"
            )
            assert await _close_code(wrong) == 4401
            await wrong.close()

            _s, match = await match_phone(client, base, reg["route_id"])
            phone_ws = await attach_phone(client, base, match)
            # Replaying the same session token is rejected.
            dup_phone = await attach_phone(client, base, match)
            assert await _close_code(dup_phone) == 4401
            await dup_phone.close()
            # Session token cannot attach as PC.
            wrong2 = await attach_pc(
                client, base, str(match["session_token"]), path="/relay/pc"
            )
            assert await _close_code(wrong2) == 4401
            await wrong2.close()
            await pc_ws.close()
            await phone_ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_unauthorized_matching_and_query_tokens_rejected() -> None:
    service = new_service()
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            status, data = await match_phone(client, base, "r_" + "b" * 32)
            assert status == 404 and data["error"] == "unknown_route"

            _s, reg = await register_pc(client, base, identity)
            # Old query-string auth is rejected without touching tokens.
            ws = await client.ws_connect(
                f"{base.replace('http', 'ws')}/relay/pc?token={reg['pc_token']}&role=pc"
            )
            assert await _close_code(ws) == 4401
            await ws.close()

            ws = await client.ws_connect(f"{base.replace('http', 'ws')}/relay/phone")
            assert await _close_code(ws) == 4401
            await ws.close()

            # No auto-attach: match alone does not create a session.
            status, _ = await match_phone(client, base, reg["route_id"])
            assert status == 404  # PC registered but not attached yet.
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_tls_enforcement_and_public_url() -> None:
    service = new_service(require_tls=True)
    runner, base = await start_relay(service)
    try:
        async with ClientSession() as client:
            status, data = await register_pc(client, base, new_identity())
            assert status == 400 and data["error"] == "tls_required"
            status, data = await match_phone(client, base, "r_" + "c" * 32)
            assert status == 400 and data["error"] == "tls_required"
            ws = await client.ws_connect(
                f"{base.replace('http', 'ws')}/relay/pc",
                headers={"Authorization": "Bearer x"},
            )
            assert await _close_code(ws) == 4413
            await ws.close()
    finally:
        await runner.cleanup()

    with pytest.raises(ValueError):
        new_service(require_tls=True, public_url="http://relay.example")

    proxied = new_service(
        require_tls=True,
        trust_proxy_headers=True,
        public_url="https://relay.example",
    )
    runner2, base2 = await start_relay(proxied)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            status, reg = await register_pc(
                client,
                base2,
                identity,
                headers={"X-Forwarded-Proto": "https"},
            )
            assert status == 200
            assert reg["pc_relay_url"] == "wss://relay.example/relay/pc"
            proxy_headers = {"X-Forwarded-Proto": "https"}
            pc_ws = await attach_pc_reg(client, base2, reg, headers=proxy_headers)
            assert await wait_route(proxied, identity) == reg["route_id"]
            status, match = await match_phone(
                client,
                base2,
                reg["route_id"],
                headers=proxy_headers,
            )
            assert status == 200
            assert match["relay_url"] == "wss://relay.example/relay/phone"
            await pc_ws.close()
    finally:
        await runner2.cleanup()


@pytest.mark.asyncio
async def test_host_header_not_trusted_and_tokens_not_in_urls(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service = new_service()
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            status, reg = await register_pc(
                client, base, identity, headers={"Host": "evil.example"}
            )
            assert status == 200
            assert "evil.example" not in reg["pc_relay_url"]
            assert "token" not in reg["pc_relay_url"]
            pc_ws = await attach_pc_reg(client, base, reg)
            status, match = await match_phone(
                client,
                base,
                reg["route_id"],
                headers={"Host": "evil.example"},
            )
            assert status == 200
            assert "evil.example" not in match["relay_url"]
            assert "token" not in match["relay_url"]
            assert "session_token" not in match["relay_url"]
            assert reg["pc_token"] not in caplog.text
            assert match["session_token"] not in caplog.text
            await pc_ws.close()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_payload_validation_and_binary_only_tunnel() -> None:
    service = new_service()
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            resp = await client.post(
                f"{base}/register",
                data=b"[]",
                headers={"Content-Type": "application/json"},
            )
            assert resp.status == 400
            resp = await client.post(
                f"{base}/register",
                data=b"x" * 20_000,
                headers={"Content-Type": "application/json"},
            )
            assert resp.status == 413
            resp = await client.post(f"{base}/match", json={})
            assert resp.status == 400
            resp = await client.post(f"{base}/match", json={"route_id": "bad"})
            assert resp.status == 400
            resp = await client.post(f"{base}/register", json={"v": 2})
            assert resp.status == 400

            _s, reg = await register_pc(client, base, identity)
            pc_ws = await attach_pc_reg(client, base, reg)
            _s, match = await match_phone(client, base, reg["route_id"])
            phone_ws = await attach_phone(client, base, match)
            await pc_ws.send_str("not-binary")
            assert await _close_code(phone_ws) == 4409
            await pc_ws.close()
            await phone_ws.close()
    finally:
        await runner.cleanup()


def test_client_rejects_public_plain_http_relay_url() -> None:
    from pocketdesk.relay.client import _require_secure_url

    with pytest.raises(ValueError):
        _require_secure_url("http://8.8.8.8")
    with pytest.raises(ValueError):
        _require_secure_url("ws://relay.example/relay/pc", ws=True)
    assert _require_secure_url("https://relay.example")
    assert _require_secure_url("wss://relay.example/relay/pc", ws=True)
    assert _require_secure_url("http://127.0.0.1:8080")
    assert _require_secure_url("http://10.0.0.5:8080")


def test_bounded_limit_state_rejects_overflow_without_forgetting() -> None:
    cache = BoundedReplayCache(max_entries=2)

    def add(key: str, now: float) -> bool:
        return cache.check_and_add(key, now, expires_at=60.0)

    assert add("a", 0.0) is True
    assert add("b", 0.0) is True
    # A full cache must not evict a live replay entry.
    with pytest.raises(ReplayCacheFull):
        add("c", 0.0)
    assert add("a", 0.1) is False
    assert add("b", 0.1) is False
    assert len(cache) == 2
    # A full cache keeps rejecting new keys until an entry actually expires.
    with pytest.raises(ReplayCacheFull):
        add("c", 59.9)
    assert add("a", 61.0) is True
    assert add("b", 61.0) is True

    limiter = SlidingWindowLimiter(window_s=60, max_keys=2)
    assert limiter.allow("x", 5, 0.0)
    assert limiter.allow("y", 5, 0.0)
    assert limiter.allow("z", 5, 0.0)
    assert len(limiter) == 2
    assert not limiter.allow("z", 1, 0.1)


@pytest.mark.asyncio
async def test_registration_nonce_replay_survives_cache_overflow() -> None:
    service = new_service(max_nonces=1)
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        first_nonce = "first-registration-nonce"
        second_nonce = "second-registration-nonce"
        async with ClientSession() as client:
            status, _ = await register_pc(client, base, identity, nonce=first_nonce)
            assert status == 200
            # The second unique nonce cannot displace the first live nonce.
            status, data = await register_pc(client, base, identity, nonce=second_nonce)
            assert status == 503
            assert data["error"] == "replay_cache_full"
            status, data = await register_pc(client, base, identity, nonce=first_nonce)
            assert status == 401
            assert data["error"] == "replayed_nonce"
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_future_timestamp_nonce_remains_single_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = new_service()
    runner, base = await start_relay(service)
    clock = {"now": int(time.time())}
    fake_time = SimpleNamespace(
        time=lambda: clock["now"], monotonic=lambda: clock["now"]
    )
    monkeypatch.setattr("pocketdesk.relay.rendezvous.time", fake_time)
    try:
        identity = new_identity()
        nonce = "future-timestamp-registration-nonce"
        timestamp = clock["now"] + 300
        async with ClientSession() as client:
            status, _ = await register_pc(
                client, base, identity, nonce=nonce, timestamp=timestamp
            )
            assert status == 200

            # Advance beyond the old monotonic retention period. The signed
            # request is still valid, so its nonce must still be remembered.
            clock["now"] += 361
            status, data = await register_pc(
                client, base, identity, nonce=nonce, timestamp=timestamp
            )
            assert status == 401
            assert data["error"] == "replayed_nonce"

            # At the last valid second the replay is still rejected. One second
            # later the timestamp itself is stale.
            clock["now"] = timestamp + 300
            status, data = await register_pc(
                client, base, identity, nonce=nonce, timestamp=timestamp
            )
            assert status == 401
            assert data["error"] == "replayed_nonce"
            clock["now"] += 1
            status, data = await register_pc(
                client, base, identity, nonce=nonce, timestamp=timestamp
            )
            assert status == 401
            assert data["error"] == "stale_timestamp"
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_token_replays_survive_cache_overflow() -> None:
    service = new_service(max_token_replays=1)
    runner, base = await start_relay(service)
    sockets = []
    try:
        identity = new_identity()
        route = derive_route_id(identity.public_bytes)
        now = int(time.time())
        original = issue_token(
            service._signing_key,
            typ="pc",
            route_id=route,
            iat=now,
            exp=now + 300,
            jti="original-token-replay-id",
        )
        other = issue_token(
            service._signing_key,
            typ="pc",
            route_id=route,
            iat=now,
            exp=now + 300,
            jti="other-token-replay-id",
        )

        async with ClientSession() as client:
            first = await attach_pc(client, base, original)
            sockets.append(first)
            assert await wait_route(service, identity) == route

            # A new token cannot displace the live replay entry.
            new = await attach_pc(client, base, other)
            sockets.append(new)
            assert await _close_details(new) == (4413, "replay_cache_full")

            replay = await attach_pc(client, base, original)
            sockets.append(replay)
            assert await _close_details(replay) == (4401, "token_reused")
    finally:
        for ws in sockets:
            await ws.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_bounded_runtime_state_and_cleanup() -> None:
    service = new_service(
        max_tracked_keys=2,
        max_nonces=2,
        max_token_replays=2,
        sweep_interval=0.05,
    )
    runner, base = await start_relay(service)
    try:
        identity = new_identity()
        async with ClientSession() as client:
            registrations = [
                await register_pc(client, base, identity) for _ in range(5)
            ]
            assert [status for status, _ in registrations] == [200, 200, 503, 503, 503]
            assert all(
                data["error"] == "replay_cache_full" for _, data in registrations[2:]
            )
            assert len(service._limiter) <= 2
            assert len(service._nonces) <= 2

            _s, reg = registrations[0]
            assert _s == 200
            pc_ws = await attach_pc_reg(client, base, reg)
            _s, match = await match_phone(client, base, reg["route_id"])
            phone_ws = await attach_phone(client, base, match)
            assert service.active_relays == 1
            await pc_ws.send_bytes(b"cleanup")
            msg = await asyncio.wait_for(phone_ws.receive(), timeout=5.0)
            assert msg.data == b"cleanup"
            await phone_ws.close()
            for _ in range(100):
                if service.active_relays == 0:
                    break
                await asyncio.sleep(0.02)
            assert service.active_relays == 0
            assert service._route_relays == {}
            assert not service._active_pairs
            await pc_ws.close()
            for _ in range(100):
                if not service.active_routes:
                    break
                await asyncio.sleep(0.02)
            assert service.active_routes == ()
    finally:
        await runner.cleanup()
