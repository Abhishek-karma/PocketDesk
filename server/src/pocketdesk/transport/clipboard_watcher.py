"""Opt-in foreground clipboard watcher with echo suppression and throttling.

Polls ``sequence_number()`` only while at least one authenticated session has
``clipboard_watch = True``, the ``clipboard`` capability is active, and
``clipboard.text`` permission is granted. Never logs or persists contents.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from pocketdesk.protocol.messages import (
    ClipboardChanged,
    encode_message,
    sanitize_clipboard_output,
)

if TYPE_CHECKING:
    from pocketdesk.input.base import ClipboardBackend
    from pocketdesk.transport.session import Session

LOGGER = logging.getLogger("pocketdesk.transport.clipboard_watcher")

DEFAULT_POLL_INTERVAL_S = 0.4
MIN_PUSH_INTERVAL_S = 0.5


def _text_hash(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()


class ClipboardWatcher:
    """Pushes PC clipboard changes to eligible watching sessions."""

    def __init__(
        self,
        *,
        backend: Callable[[], ClipboardBackend | None],
        sessions: Callable[[], tuple[Session, ...]],
        capabilities: Callable[[], tuple[str, ...]],
        permissions: Callable[[Session], frozenset[str]],
        clock: Callable[[], float] = time.monotonic,
        poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
        min_push_interval_s: float = MIN_PUSH_INTERVAL_S,
    ) -> None:
        self._backend = backend
        self._sessions = sessions
        self._capabilities = capabilities
        self._permissions = permissions
        self._clock = clock
        self._poll_interval_s = poll_interval_s
        self._min_push_interval_s = min_push_interval_s
        self._last_seq: int | None = None
        self._last_written_hash: bytes | None = None
        self._last_pushed_hash: bytes | None = None
        self._last_push_time: float = float("-inf")
        self._task: asyncio.Task[None] | None = None

    def note_written(self, text: str) -> None:
        """Record the SHA-256 of text written by a phone so it won't echo back."""
        self._last_written_hash = _text_hash(text)

    def clear_hashes(self) -> None:
        """Clear in-memory hashes and sequence state."""
        self._last_seq = None
        self._last_written_hash = None
        self._last_pushed_hash = None
        self._last_push_time = float("-inf")

    def _eligible_sessions(self) -> list[Session]:
        if "clipboard" not in self._capabilities():
            return []
        eligible: list[Session] = []
        for session in self._sessions():
            if not session.authenticated or session.ws.closed:
                continue
            if not session.clipboard_watch:
                continue
            if "clipboard.text" not in self._permissions(session):
                continue
            eligible.append(session)
        return eligible

    async def poll_once(self) -> bool:
        """Check for one clipboard change and push if eligible. Returns True if pushed."""
        eligible = self._eligible_sessions()
        backend = self._backend()
        if not eligible or backend is None:
            self._last_seq = None
            self._last_pushed_hash = None
            return False

        seq_fn = getattr(backend, "sequence_number", None)
        if not callable(seq_fn):
            return False
        seq = int(await asyncio.to_thread(seq_fn))
        if self._last_seq is None:
            # Do not push pre-existing clipboard when a watch first starts.
            self._last_seq = seq
            return False
        if seq == self._last_seq:
            return False

        now = self._clock()
        if now - self._last_push_time < self._min_push_interval_s:
            # Defer updating _last_seq so the latest value is pushed next window.
            return False

        atomic_fn = getattr(backend, "get_text_if_allowed", None)
        if callable(atomic_fn):
            try:
                raw, skipped = await asyncio.to_thread(atomic_fn)
            except (OSError, RuntimeError):
                LOGGER.warning("clipboard watcher read failed")
                return False
            self._last_seq = seq
            if skipped or not raw:
                return False
        else:
            sensitive_fn = getattr(backend, "is_sensitive", None)
            if callable(sensitive_fn):
                try:
                    if bool(await asyncio.to_thread(sensitive_fn)):
                        self._last_seq = seq
                        return False
                except (OSError, RuntimeError):
                    LOGGER.warning("clipboard sensitivity check failed")
                    return False

            try:
                raw = await asyncio.to_thread(backend.get_text)
            except (OSError, RuntimeError):
                LOGGER.warning("clipboard watcher read failed")
                return False
            self._last_seq = seq
            if not raw:
                return False

        sanitized, truncated = sanitize_clipboard_output(raw)
        if not sanitized:
            return False
        digest = _text_hash(sanitized)
        if digest == self._last_written_hash or digest == self._last_pushed_hash:
            return False

        self._last_pushed_hash = digest
        self._last_push_time = now
        frame = encode_message(ClipboardChanged(s=sanitized, truncated=truncated))

        pushed = False
        for session in eligible:
            if session.ws.closed or not session.clipboard_watch:
                continue
            if "clipboard.text" not in self._permissions(session):
                continue
            try:
                await session.ws.send_str(frame)
                pushed = True
            except (ConnectionError, OSError, RuntimeError):
                LOGGER.debug("clipboard push failed for closed session")
        return pushed

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        if self._task is None or self._task.done():
            self._task = loop.create_task(self._loop())

    async def stop(self) -> None:
        task, self._task = self._task, None
        self.clear_hashes()
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._poll_interval_s)
                try:
                    await self.poll_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    LOGGER.warning("clipboard watcher poll error", exc_info=True)
        except asyncio.CancelledError:
            return
