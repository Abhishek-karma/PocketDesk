"""Unit tests for per-connection token buckets."""

from __future__ import annotations

from pocketdesk.clock import FakeClock
from pocketdesk.transport.rate_limit import (
    CLIPBOARD,
    FILE_CREDIT,
    OTHER,
    POINTER,
    TEXT,
    RateLimiter,
)


def test_pointer_bucket_reports_once_per_window() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock)

    assert all(limiter.check("move").allowed for _ in range(200))
    first = limiter.check("move")
    assert not first.allowed
    assert first.emit_error
    assert not first.close
    assert not limiter.check("move").emit_error

    clock.advance(1.0)
    assert limiter.check("move").allowed


def test_release_is_never_rate_limited() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock)
    assert all(limiter.check("move").allowed for _ in range(200))
    assert not limiter.check("move").allowed
    # Button releases bypass the pointer bucket and do not consume it.
    assert all(limiter.check("up").allowed for _ in range(50))


def test_three_violation_windows_close() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock)

    decisions = []
    for _ in range(3):
        for _ in range(201):
            decision = limiter.check("move")
        decisions.append(decision)
        clock.advance(1.5)

    assert decisions[0].emit_error and not decisions[0].close
    assert decisions[1].emit_error and not decisions[1].close
    assert decisions[2].close and decisions[2].emit_error


def test_text_and_hotkey_buckets() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock)

    assert all(limiter.check("text").allowed for _ in range(20))
    assert not limiter.check("text").allowed

    clock.advance(1.0)
    assert all(limiter.check("hotkey").allowed for _ in range(10))
    assert not limiter.check("hotkey").allowed


def test_bucket_mapping() -> None:
    limiter = RateLimiter(FakeClock())
    assert limiter.bucket_for("move") == POINTER
    assert limiter.bucket_for("tap_abs") == POINTER
    assert limiter.bucket_for("pointer_abs") == POINTER
    assert limiter.bucket_for("key") == TEXT
    assert limiter.bucket_for("key_batch") == TEXT
    assert limiter.bucket_for("clipboard_set") == CLIPBOARD
    assert limiter.bucket_for("clipboard_get") == CLIPBOARD
    assert limiter.bucket_for("ping") == OTHER
    assert limiter.bucket_for("media") == OTHER
    assert limiter.bucket_for("nonsense") == OTHER
    assert limiter.bucket_for("file_credit_request") == FILE_CREDIT
    assert all(limiter.check("file_credit_request").allowed for _ in range(100))


def test_clipboard_bucket_limit() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock)
    assert all(limiter.check("clipboard_set").allowed for _ in range(10))
    denied = limiter.check("clipboard_get")
    assert not denied.allowed
    assert denied.emit_error
    clock.advance(1.0)
    assert limiter.check("clipboard_get").allowed


def test_pointer_abs_shares_pointer_bucket() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock)
    assert all(limiter.check("pointer_abs").allowed for _ in range(200))
    denied = limiter.check("move")
    assert not denied.allowed
    assert denied.emit_error
    assert limiter.check("pointer_abs").allowed is False
