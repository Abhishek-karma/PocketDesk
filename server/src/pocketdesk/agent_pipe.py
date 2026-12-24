"""ACL-restricted Windows named-pipe transport for the agent IPC.

The service owns one pipe instance with ``FILE_FLAG_FIRST_PIPE_INSTANCE`` and a
DACL that grants full access only to LocalSystem and Administrators. Remote
clients are rejected. When the pipe is not available the caller falls back to
the token-protected loopback TCP path.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import threading
from collections.abc import Awaitable, Callable
from typing import Any

LOGGER = logging.getLogger("pocketdesk.agent_pipe")

PIPE_NAME = r"\\.\pipe\PocketDeskAgent"
# Protected DACL: owner/group SYSTEM, full access for SYSTEM and Administrators.
PIPE_SDDL = "O:SYG:SYD:P(A;;GA;;;SY)(A;;GA;;;BA)"
READ_SIZE = 65536
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
ERROR_FILE_NOT_FOUND = 2
ERROR_PIPE_BUSY = 231
ERROR_PIPE_CONNECTED = 535

try:  # pragma: no cover - Windows-only dependency
    import pywintypes  # type: ignore[import-untyped]
    import win32file  # type: ignore[import-untyped]
    import win32pipe  # type: ignore[import-untyped]
    import win32security  # type: ignore[import-untyped]

    _HAS_WIN32 = True
except ImportError:  # pragma: no cover - non-Windows hosts
    _HAS_WIN32 = False


def default_pipe_name() -> str:
    return PIPE_NAME


def pipe_security_sddl() -> str:
    """Return the DACL SDDL for the agent pipe (SYSTEM and Admins only)."""
    return PIPE_SDDL


class _PipeEndpoint:
    """One connected pipe handle shared by its reader and writer."""

    def __init__(self, handle: Any) -> None:
        self._handle = handle
        self._closed = False
        self._lock = threading.Lock()

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            handle, self._handle = self._handle, None
        if handle is not None:
            with contextlib.suppress(Exception):
                win32file.CloseHandle(handle)

    def blocking_read(self, size: int = READ_SIZE) -> bytes:
        handle = self._handle
        if self._closed or handle is None:
            return b""
        try:
            result = win32file.ReadFile(handle, size, None)
        except Exception:  # noqa: BLE001 - closed or broken pipe is EOF
            return b""
        data = result[1] if isinstance(result, tuple) else result
        return bytes(data) if isinstance(data, (bytes, bytearray)) else b""

    def blocking_write(self, data: bytes) -> None:
        handle = self._handle
        if self._closed or handle is None:
            return
        offset = 0
        while offset < len(data):
            try:
                result = win32file.WriteFile(handle, data[offset:], None)
            except Exception:  # noqa: BLE001 - closed pipe drops output
                return
            if isinstance(result, tuple) and len(result) > 1:
                written = result[1]
            else:
                written = len(data) - offset
            if not isinstance(written, int) or written <= 0:
                return
            offset += written


class PipeReader:
    """Async line reader over a blocking named-pipe endpoint."""

    def __init__(self, endpoint: _PipeEndpoint) -> None:
        self._endpoint = endpoint
        self._buffer = b""
        self._eof = False

    async def readline(self) -> bytes:
        while True:
            index = self._buffer.find(b"\n")
            if index >= 0:
                line = self._buffer[: index + 1]
                self._buffer = self._buffer[index + 1 :]
                return line
            if self._eof:
                if self._buffer:
                    line, self._buffer = self._buffer, b""
                    return line
                return b""
            chunk = await asyncio.to_thread(self._endpoint.blocking_read)
            if not chunk:
                self._eof = True
            else:
                self._buffer += chunk


class PipeWriter:
    """Async writer over a blocking named-pipe endpoint."""

    def __init__(self, endpoint: _PipeEndpoint) -> None:
        self._endpoint = endpoint
        self._buffer = bytearray()

    def write(self, data: bytes) -> None:
        if not self._endpoint.closed:
            self._buffer.extend(data)

    async def drain(self) -> None:
        if not self._buffer or self._endpoint.closed:
            self._buffer.clear()
            return
        data = bytes(self._buffer)
        self._buffer.clear()
        await asyncio.to_thread(self._endpoint.blocking_write, data)

    def close(self) -> None:
        self._endpoint.close()

    async def wait_closed(self) -> None:
        return None

    def is_closing(self) -> bool:
        return self._endpoint.closed


Handler = Callable[[PipeReader, PipeWriter], Awaitable[None]]


def _create_pipe_instance(name: str) -> Any:
    if not _HAS_WIN32:
        raise RuntimeError("named pipes require Windows")
    descriptor = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        PIPE_SDDL, win32security.SDDL_REVISION_1
    )
    attributes = win32security.SECURITY_ATTRIBUTES()
    attributes.SECURITY_DESCRIPTOR = descriptor
    open_mode = win32pipe.PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE
    pipe_mode = (
        win32pipe.PIPE_TYPE_BYTE
        | win32pipe.PIPE_READMODE_BYTE
        | win32pipe.PIPE_WAIT
        | PIPE_REJECT_REMOTE_CLIENTS
    )
    return win32pipe.CreateNamedPipe(
        name,
        open_mode,
        pipe_mode,
        1,
        READ_SIZE,
        READ_SIZE,
        0,
        attributes,
    )


class NamedPipeListener:
    """Accept one authenticated agent pipe connection at a time."""

    def __init__(self, name: str, handler: Handler) -> None:
        self.name = name
        self.handler = handler
        self._endpoint: _PipeEndpoint | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def start(self) -> None:
        if not _HAS_WIN32 or sys.platform != "win32":
            raise RuntimeError("named pipes require Windows")
        first = _create_pipe_instance(self.name)
        with self._lock:
            self._endpoint = _PipeEndpoint(first)
        self._loop = asyncio.get_running_loop()
        self._thread = threading.Thread(
            target=self._accept_loop, name="pocketdesk-agent-pipe", daemon=True
        )
        self._thread.start()
        LOGGER.info("agent IPC listening on named pipe %s", self.name)

    def _accept_loop(self) -> None:  # pragma: no cover - Windows thread
        loop = self._loop
        if loop is None:
            return
        while not self._stop.is_set():
            with self._lock:
                endpoint = self._endpoint
                if endpoint is None:
                    try:
                        endpoint = _PipeEndpoint(_create_pipe_instance(self.name))
                    except Exception:
                        LOGGER.warning(
                            "could not create agent pipe instance", exc_info=True
                        )
                        endpoint = None
                    self._endpoint = endpoint
            if endpoint is None:
                self._stop.wait(0.5)
                continue
            try:
                win32pipe.ConnectNamedPipe(endpoint._handle, None)
            except pywintypes.error as exc:
                if getattr(exc, "winerror", None) != ERROR_PIPE_CONNECTED:
                    endpoint.close()
                    with self._lock:
                        if self._endpoint is endpoint:
                            self._endpoint = None
                    if not self._stop.is_set():
                        self._stop.wait(0.2)
                    continue
            if endpoint.closed:
                break
            future = asyncio.run_coroutine_threadsafe(self._serve(endpoint), loop)
            with contextlib.suppress(Exception):
                future.result()
            endpoint.close()
            with self._lock:
                if self._endpoint is endpoint:
                    self._endpoint = None

    async def _serve(self, endpoint: _PipeEndpoint) -> None:
        await self.handler(PipeReader(endpoint), PipeWriter(endpoint))

    async def stop(self) -> None:
        self._stop.set()
        with self._lock:
            endpoint = self._endpoint
        if endpoint is not None:
            endpoint.close()
        thread = self._thread
        self._thread = None
        if thread is not None:
            await asyncio.to_thread(thread.join, 2.0)


def _connect_pipe(name: str, timeout_ms: int = 2000) -> _PipeEndpoint:
    if not _HAS_WIN32:
        raise RuntimeError("named pipes require Windows")
    flags = win32file.GENERIC_READ | win32file.GENERIC_WRITE
    for _ in range(20):
        try:
            handle = win32file.CreateFile(
                name,
                flags,
                0,
                None,
                win32file.OPEN_EXISTING,
                0,
                None,
            )
        except pywintypes.error as exc:
            if getattr(exc, "winerror", None) == ERROR_PIPE_BUSY:
                win32pipe.WaitNamedPipe(name, timeout_ms)
                continue
            if getattr(exc, "winerror", None) == ERROR_FILE_NOT_FOUND:
                raise
            time_error = exc
            if _ <= 0:
                LOGGER.debug("agent pipe connect failed: %s", time_error)
            break
        win32pipe.SetNamedPipeHandleState(
            handle, win32pipe.PIPE_READMODE_BYTE, None, None
        )
        return _PipeEndpoint(handle)
    raise OSError("could not connect to the PocketDesk agent pipe")


async def open_agent_connection(
    host: str, port: int, *, prefer_pipe: bool = True
) -> tuple[Any, Any]:
    """Open the pipe on Windows when possible, else loopback TCP."""
    if prefer_pipe and _HAS_WIN32 and sys.platform == "win32":
        try:
            endpoint = await asyncio.to_thread(_connect_pipe, default_pipe_name())
            return PipeReader(endpoint), PipeWriter(endpoint)
        except Exception:
            LOGGER.warning("named pipe unavailable; using loopback IPC", exc_info=True)
    reader, writer = await asyncio.open_connection(host, port)
    return reader, writer
