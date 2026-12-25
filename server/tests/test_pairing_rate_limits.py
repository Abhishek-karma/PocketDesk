"""Layered pairing rate-limit tests (per-source bucket, lockout and global)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pocketdesk.auth.pairing import PairingError, PairingManager
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings


def _wrong_code(pairing: PairingManager) -> str:
    current = pairing.current_code()
    return "000000" if current != "000000" else "111111"


def _settings(tmp_path: Path, **kwargs: object) -> Settings:
    defaults: dict[str, object] = {
        "config_dir": tmp_path,
        "pairing_global_rate_per_min": 100,
    }
    defaults.update(kwargs)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_source_lockout_does_not_lock_another_source(tmp_path: Path) -> None:
    clock = FakeClock()
    pairing = PairingManager(_settings(tmp_path), clock)
    for _ in range(5):
        with pytest.raises(PairingError) as exc:
            pairing.consume(_wrong_code(pairing), "192.168.1.10")
        assert exc.value.code == "auth_failed"

    with pytest.raises(PairingError) as exc:
        pairing.consume(_wrong_code(pairing), "192.168.1.10")
    assert exc.value.code == "rate_limited"
    assert exc.value.close is False

    # Another source is not locked and the lock expires after 5 minutes.
    with pytest.raises(PairingError) as exc:
        pairing.consume(_wrong_code(pairing), "192.168.1.11")
    assert exc.value.code == "auth_failed"
    clock.advance(301)
    with pytest.raises(PairingError) as exc:
        pairing.consume(_wrong_code(pairing), "192.168.1.10")
    assert exc.value.code == "auth_failed"


def test_repeated_abuse_after_lockout_requests_close(tmp_path: Path) -> None:
    clock = FakeClock()
    pairing = PairingManager(_settings(tmp_path), clock)
    for _ in range(5):
        with pytest.raises(PairingError):
            pairing.consume(_wrong_code(pairing), "192.168.1.10")
    closes = []
    for _ in range(3):
        with pytest.raises(PairingError) as exc:
            pairing.consume(_wrong_code(pairing), "192.168.1.10")
        assert exc.value.code == "rate_limited"
        closes.append(exc.value.close)
    assert closes == [False, False, True]


def test_one_source_cannot_exhaust_global_limit(tmp_path: Path) -> None:
    clock = FakeClock()
    pairing = PairingManager(_settings(tmp_path, pairing_global_rate_per_min=4), clock)
    # Per-source cap is global // 4 = 1.
    with pytest.raises(PairingError) as exc:
        pairing.consume(_wrong_code(pairing), "192.168.1.10")
    assert exc.value.code == "auth_failed"
    with pytest.raises(PairingError) as exc:
        pairing.consume(_wrong_code(pairing), "192.168.1.10")
    assert exc.value.code == "rate_limited"

    # Other sources still get through the per-source layer until the global
    # bucket (4 requests/min per PC) is full.
    for ip in ("192.168.1.11", "192.168.1.12", "192.168.1.13"):
        with pytest.raises(PairingError) as exc:
            pairing.consume(_wrong_code(pairing), ip)
        assert exc.value.code == "auth_failed"
    with pytest.raises(PairingError) as exc:
        pairing.consume(_wrong_code(pairing), "192.168.1.14")
    assert exc.value.code == "rate_limited"
