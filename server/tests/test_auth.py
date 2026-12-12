"""Unit tests for token storage, pairing lockout and TLS material."""

from __future__ import annotations

from pathlib import Path

import pytest

from pocketdesk.auth.pairing import PairingError, PairingManager
from pocketdesk.auth.tls import load_or_create
from pocketdesk.auth.tokens import TokenStore, token_hash
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings


def test_token_hashing_and_issue(tmp_path: Path) -> None:
    clock = FakeClock()
    store = TokenStore(tmp_path / "tokens.json", clock)
    token = store.issue("Pixel 8")
    assert len(token) == 43
    assert len(token_hash(token)) == 64
    assert not store._path.read_text(encoding="utf-8").count(token)
    record = store.verify(token)
    assert record is not None
    assert record.device == "Pixel 8"
    assert record.last_seen == clock.now()


def test_revoke_and_persistence(tmp_path: Path) -> None:
    clock = FakeClock()
    store = TokenStore(tmp_path / "tokens.json", clock)
    first = store.issue("Phone A")
    second = store.issue("Phone B")
    assert store.revoke(first) is True
    assert store.verify(first) is None
    assert store.verify(second) is not None
    reloaded = TokenStore(tmp_path / "tokens.json", clock)
    assert reloaded.verify(second) is not None
    reloaded.revoke_all()
    assert reloaded.all() == ()
    assert TokenStore(tmp_path / "tokens.json", clock).all() == ()


def test_revoke_hash_and_atomic_save(tmp_path: Path) -> None:
    clock = FakeClock()
    path = tmp_path / "tokens.json"
    store = TokenStore(path, clock)
    token = store.issue("Pixel 8")
    record = store.verify(token)
    assert record is not None
    assert store.revoke_hash(record.hash) is True
    assert store.verify(token) is None
    assert not (tmp_path / "tokens.json.tmp").exists()


def test_pairing_success_and_one_time_use(tmp_path: Path) -> None:
    clock = FakeClock()
    settings = Settings(config_dir=tmp_path, pairing_global_rate_per_min=100)
    pairing = PairingManager(settings, clock)
    code = pairing.current_code()
    assert len(code) == 6 and code.isdigit()
    pairing.consume(code, "192.168.1.20")
    with pytest.raises(PairingError) as exc:
        pairing.consume(code, "192.168.1.20")
    assert exc.value.code == "auth_failed"


def test_pairing_expiry(tmp_path: Path) -> None:
    clock = FakeClock()
    settings = Settings(config_dir=tmp_path, pairing_global_rate_per_min=100)
    pairing = PairingManager(settings, clock)
    code = pairing.current_code()
    clock.advance(121)
    with pytest.raises(PairingError) as exc:
        pairing.consume(code, "192.168.1.20")
    assert exc.value.code == "auth_failed"


def test_pairing_lockout_after_five_failures(tmp_path: Path) -> None:
    clock = FakeClock()
    settings = Settings(config_dir=tmp_path, pairing_global_rate_per_min=100)
    pairing = PairingManager(settings, clock)
    pairing.current_code()
    ip = "192.168.1.21"
    for _ in range(5):
        with pytest.raises(PairingError) as exc:
            pairing.consume(
                "000000" if pairing.current_code() != "000000" else "111111", ip
            )
        assert exc.value.code == "auth_failed"
    clock.advance(1)
    with pytest.raises(PairingError) as exc:
        pairing.consume(pairing.current_code(), ip)
    assert exc.value.code == "rate_limited"


def test_pairing_lockout_honors_configured_minutes(tmp_path: Path) -> None:
    clock = FakeClock()
    settings = Settings(
        config_dir=tmp_path, ip_lockout_minutes=1, pairing_global_rate_per_min=100
    )
    pairing = PairingManager(settings, clock)
    ip = "192.168.1.22"
    for _ in range(5):
        with pytest.raises(PairingError):
            pairing.consume(
                "000000" if pairing.current_code() != "000000" else "111111", ip
            )
    with pytest.raises(PairingError) as exc:
        pairing.consume(pairing.current_code(), ip)
    assert exc.value.code == "rate_limited"

    clock.advance(61)
    pairing.consume(pairing.current_code(), ip)


def test_qr_url_carries_code_and_fingerprint(tmp_path: Path) -> None:
    pairing = PairingManager(Settings(config_dir=tmp_path), FakeClock())
    url = pairing.qr_url("192.168.1.5", 8765, "f" * 64)
    assert url.startswith("https://192.168.1.5:8765/?code=")
    assert f"fp={'f' * 64}" in url
    ipv6 = pairing.qr_url("fd00::1", 8765, "f" * 64)
    assert ipv6.startswith("https://[fd00::1]:8765/?code=")


def test_pairing_global_rate_limit(tmp_path: Path) -> None:
    clock = FakeClock()
    settings = Settings(config_dir=tmp_path, pairing_global_rate_per_min=2)
    pairing = PairingManager(settings, clock)
    with pytest.raises(PairingError):
        pairing.consume("bad", "192.168.1.30")
    with pytest.raises(PairingError):
        pairing.consume("bad", "192.168.1.31")
    with pytest.raises(PairingError) as exc:
        pairing.consume("bad", "192.168.1.32")
    assert exc.value.code == "rate_limited"


def test_tls_regeneration_on_address_change(tmp_path: Path) -> None:
    first = load_or_create(tmp_path, ("192.168.1.5",), "TEST-PC")
    assert len(first.fingerprint) == 64
    again = load_or_create(tmp_path, ("192.168.1.5",), "TEST-PC")
    assert again.fingerprint == first.fingerprint
    changed = load_or_create(tmp_path, ("192.168.1.6",), "TEST-PC")
    assert changed.fingerprint != first.fingerprint
