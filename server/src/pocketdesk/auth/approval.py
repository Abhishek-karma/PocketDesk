"""Pending v2 pairing approvals shown on the PC (Allow/Deny, timeout = deny)."""

from __future__ import annotations

import asyncio
import logging
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass

LOGGER = logging.getLogger("pocketdesk.auth.approval")
DEFAULT_APPROVAL_TIMEOUT_S = 30.0


@dataclass(frozen=True)
class PendingPairing:
    """One v2 pairing request waiting for the PC user to allow or deny it."""

    request_id: str
    device: str
    peer: str
    created: float


@dataclass
class _Entry:
    pending: PendingPairing
    future: asyncio.Future[bool]
    loop: asyncio.AbstractEventLoop


class PairingApprovals:
    """Track pending v2 pairing requests until the PC user responds.

    The request coroutine runs on the server loop. The tray/window calls
    :meth:`respond` from another thread. A timeout, cancellation or missing
    response is always a denial (fail closed).
    """

    def __init__(
        self,
        timeout: float = DEFAULT_APPROVAL_TIMEOUT_S,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.timeout = float(timeout)
        self._clock = clock or (lambda: 0.0)
        self._lock = threading.RLock()
        self._entries: dict[str, _Entry] = {}
        # Set by the app to show a PC notification; must not block.
        self.on_request: Callable[[PendingPairing], None] | None = None

    def snapshot(self) -> tuple[PendingPairing, ...]:
        with self._lock:
            return tuple(entry.pending for entry in self._entries.values())

    def pending(self, request_id: str) -> PendingPairing | None:
        with self._lock:
            entry = self._entries.get(request_id)
            return entry.pending if entry is not None else None

    async def request(self, device: str, peer: str) -> bool:
        """Ask the PC user to allow pairing; return False on deny/timeout."""
        loop = asyncio.get_running_loop()
        future: asyncio.Future[bool] = loop.create_future()
        pending = PendingPairing(
            request_id=secrets.token_hex(8),
            device=device,
            peer=peer,
            created=self._clock(),
        )
        entry = _Entry(pending=pending, future=future, loop=loop)
        with self._lock:
            self._entries[pending.request_id] = entry
        callback = self.on_request
        if callback is not None:
            try:
                callback(pending)
            except Exception:
                LOGGER.debug("pairing request notifier failed", exc_info=True)
        try:
            return bool(await asyncio.wait_for(future, timeout=self.timeout))
        except TimeoutError:
            return False
        finally:
            with self._lock:
                self._entries.pop(pending.request_id, None)

    def respond(self, request_id: str, allow: bool) -> bool:
        """Resolve a pending request from the PC UI/tray thread."""
        with self._lock:
            entry = self._entries.get(request_id)
        if entry is None:
            return False

        def resolve() -> None:
            if not entry.future.done():
                entry.future.set_result(bool(allow))

        try:
            entry.loop.call_soon_threadsafe(resolve)
        except RuntimeError:
            LOGGER.debug("pairing approval loop closed")
            return False
        return True
