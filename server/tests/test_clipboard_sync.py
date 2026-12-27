"""Tests for opt-in foreground clipboard sync, echo loops, and sensitive skips."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from pocketdesk.clock import FakeClock
from pocketdesk.input.base import FakeClipboardBackend
from pocketdesk.input.clipboard import is_excluded_clipboard
from pocketdesk.protocol.messages import (
    MAX_CLIPBOARD_CHARS,
    ClipboardWatch,
    parse_client_message,
)
from pocketdesk.transport.clipboard_watcher import ClipboardWatcher
from pocketdesk.transport.rate_limit import CLIPBOARD, RateLimiter


class _FakeWs:
    def __init__(self, *, closed: bool = False) -> None:
        self.closed = closed
        self.sent: list[str] = []

    async def send_str(self, data: str) -> None:
        self.sent.append(data)


def _session(
    *,
    watch: bool = True,
    authenticated: bool = True,
    closed: bool = False,
) -> SimpleNamespace:
    return SimpleNamespace(
        ws=_FakeWs(closed=closed),
        authenticated=authenticated,
        clipboard_watch=watch,
    )


def test_parse_clipboard_watch_and_rate_bucket() -> None:
    msg = parse_client_message('{"t":"clipboard_watch","enabled":true}')
    assert isinstance(msg, ClipboardWatch)
    assert msg.enabled is True
    limiter = RateLimiter(FakeClock())
    assert limiter.bucket_for("clipboard_watch") == CLIPBOARD


def test_is_excluded_clipboard_rules() -> None:
    assert is_excluded_clipboard() is False
    assert is_excluded_clipboard(excluded_flag=True) is True
    assert is_excluded_clipboard(history_allowed=0) is True
    assert is_excluded_clipboard(cloud_allowed=0) is True
    assert is_excluded_clipboard(history_allowed=1, cloud_allowed=1) is False


async def test_watcher_skips_initial_and_echo_and_pushes_unicode(
    caplog: pytest.LogCaptureFixture,
) -> None:
    backend = FakeClipboardBackend(text="initial", sequence=1)
    session = _session(watch=True)
    now = [10.0]
    perms = [frozenset({"clipboard.text"})]
    watcher = ClipboardWatcher(
        backend=lambda: backend,
        sessions=lambda: (session,),  # type: ignore[arg-type,return-value]
        capabilities=lambda: ("clipboard",),
        permissions=lambda _s: perms[0],
        clock=lambda: now[0],
        min_push_interval_s=0.5,
    )

    # First poll initializes sequence; does not push pre-existing clipboard.
    assert await watcher.poll_once() is False
    assert session.ws.sent == []

    # Writing from the phone records its hash and must NOT echo back.
    secret_from_phone = "FromPhone-ñ-😀"
    watcher.note_written(secret_from_phone)
    backend.set_text(secret_from_phone)
    now[0] += 1.0
    assert await watcher.poll_once() is False
    assert session.ws.sent == []

    # A genuine PC clipboard change pushes Unicode text without logging it.
    pc_text = "PC-copy-日本語-🚀"
    backend.text = pc_text
    backend.sequence += 1
    now[0] += 1.0
    with caplog.at_level(logging.DEBUG):
        assert await watcher.poll_once() is True
    assert len(session.ws.sent) == 1
    assert '"t":"clipboard_changed"' in session.ws.sent[0]
    assert pc_text in session.ws.sent[0]
    assert pc_text not in caplog.text
    assert secret_from_phone not in caplog.text

    # Repeating the same content on a new sequence does not echo again.
    backend.sequence += 1
    now[0] += 1.0
    assert await watcher.poll_once() is False
    assert len(session.ws.sent) == 1


async def test_watcher_skips_sensitive_and_revoked_and_truncates_large() -> None:
    backend = FakeClipboardBackend(text="start", sequence=1)
    session = _session(watch=True)
    now = [10.0]
    perms = [frozenset({"clipboard.text"})]
    watcher = ClipboardWatcher(
        backend=lambda: backend,
        sessions=lambda: (session,),  # type: ignore[arg-type,return-value]
        capabilities=lambda: ("clipboard",),
        permissions=lambda _s: perms[0],
        clock=lambda: now[0],
        min_push_interval_s=0.5,
    )
    assert await watcher.poll_once() is False

    # Sensitive item must be skipped without even reading get_text().
    backend.text = "SuperSecretPassword!"
    backend.sensitive = True
    backend.sequence += 1
    reads_before = sum(1 for c in backend.calls if c[0] == "get")
    now[0] += 1.0
    assert await watcher.poll_once() is False
    assert sum(1 for c in backend.calls if c[0] == "get") == reads_before
    assert session.ws.sent == []

    # Oversized non-sensitive text is truncated safely with truncated=true.
    backend.sensitive = False
    backend.text = "x" * (MAX_CLIPBOARD_CHARS + 500)
    backend.sequence += 1
    now[0] += 1.0
    assert await watcher.poll_once() is True
    assert '"truncated":true' in session.ws.sent[-1]

    # Revoking clipboard.text stops pushes immediately.
    perms[0] = frozenset()
    backend.text = "should not send"
    backend.sequence += 1
    now[0] += 1.0
    assert await watcher.poll_once() is False
    assert len(session.ws.sent) == 1


async def test_watcher_throttles_bursts_and_coalesces_latest() -> None:
    backend = FakeClipboardBackend(text="start", sequence=1)
    session = _session(watch=True)
    now = [10.0]
    watcher = ClipboardWatcher(
        backend=lambda: backend,
        sessions=lambda: (session,),  # type: ignore[arg-type,return-value]
        capabilities=lambda: ("clipboard",),
        permissions=lambda _s: frozenset({"clipboard.text"}),
        clock=lambda: now[0],
        min_push_interval_s=0.5,
    )
    assert await watcher.poll_once() is False

    backend.text = "first"
    backend.sequence += 1
    now[0] += 1.0
    assert await watcher.poll_once() is True
    assert len(session.ws.sent) == 1

    # Within throttle window: skipped, then coalesced to latest once window passes.
    backend.text = "second"
    backend.sequence += 1
    now[0] += 0.2
    assert await watcher.poll_once() is False
    backend.text = "third"
    backend.sequence += 1
    now[0] += 0.4
    assert await watcher.poll_once() is True
    assert len(session.ws.sent) == 2
    assert "third" in session.ws.sent[-1]
