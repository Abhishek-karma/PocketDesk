"""Thread-safe IPC client for the optional ``PocketDeskHelper`` service."""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from pocketdesk.helper_pipe import (
    close_pipe,
    open_client_pipe,
    read_pipe_frame,
    write_pipe_frame,
)
from pocketdesk.helper_protocol import (
    PIPE_NAME,
    HelperRequest,
    HelperResponse,
    IpcError,
    decode_ipc_response,
    encode_ipc_frame,
)

LOGGER = logging.getLogger("pocketdesk.helper_client")

_RETRY_COOLDOWN_S = 1.5


class HelperClient:
    """Lazy, thread-safe client for ``\\\\.\\pipe\\PocketDeskHelper``."""

    def __init__(
        self,
        pipe_name: str = PIPE_NAME,
        *,
        opener: Callable[[str], Any] | None = None,
        writer: Callable[[Any, bytes], None] | None = None,
        reader: Callable[[Any], bytes] | None = None,
        closer: Callable[[Any], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._pipe_name = pipe_name
        self._opener = opener or open_client_pipe
        self._writer = writer or write_pipe_frame
        self._reader = reader or read_pipe_frame
        self._closer = closer or (lambda handle: close_pipe(handle, disconnect=False))
        self._clock = clock
        self._lock = threading.Lock()
        self._handle: Any | None = None
        self._retry_after = 0.0

    def request(self, req: HelperRequest) -> HelperResponse | None:
        """Send one request and return its response, or ``None`` if unavailable."""
        if sys.platform != "win32" and self._opener is open_client_pipe:
            return None
        try:
            frame = encode_ipc_frame(req)
        except IpcError:
            return None
        with self._lock:
            now = self._clock()
            if self._handle is None and now < self._retry_after:
                return None
            handle = self._ensure_connected(now)
            if handle is None:
                return None
            try:
                self._writer(handle, frame)
                raw = self._reader(handle)
                return decode_ipc_response(raw)
            except Exception as exc:  # noqa: BLE001
                LOGGER.debug("helper IPC failed: %s", type(exc).__name__)
                self._drop_locked(now)
                return None

    def close(self) -> None:
        with self._lock:
            if self._handle is not None:
                self._closer(self._handle)
                self._handle = None

    def _ensure_connected(self, now: float) -> Any | None:
        if self._handle is not None:
            return self._handle
        try:
            handle = self._opener(self._pipe_name)
            self._handle = handle
            return handle
        except PermissionError as exc:
            LOGGER.warning("helper pipe refused: %s", exc)
            self._retry_after = now + _RETRY_COOLDOWN_S
            return None
        except Exception:  # noqa: BLE001
            self._retry_after = now + _RETRY_COOLDOWN_S
            return None

    def _drop_locked(self, now: float) -> None:
        if self._handle is not None:
            self._closer(self._handle)
            self._handle = None
        self._retry_after = now + _RETRY_COOLDOWN_S
