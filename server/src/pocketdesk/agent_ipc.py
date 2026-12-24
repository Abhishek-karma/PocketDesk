"""Minimal IPC between the service and an interactive agent."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
import sys
from pathlib import Path
from typing import Any

from pocketdesk.desktop import DesktopState
from pocketdesk.fs_security import restrict_file

LOGGER = logging.getLogger("pocketdesk.agent_ipc")


class AgentSession:
    def __init__(
        self,
        server: Any,
        reader: Any,
        writer: Any,
        handle: str = "",
    ) -> None:
        self.server = server
        self.reader = reader
        self.writer = writer
        self.handle = handle
        self.pending: dict[int, asyncio.Future[Any]] = {}
        self._next_id = 0
        self._lock = asyncio.Lock()
        self._closed = False
        self._loop = asyncio.get_event_loop()
        self.reader_task = self._loop.create_task(self._read_loop())

    @property
    def closed(self) -> bool:
        return self._closed

    async def _read_loop(self) -> None:
        try:
            while not self._closed:
                line = await self.reader.readline()
                if not line:
                    break
                try:
                    message = json.loads(line.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if not isinstance(message, dict):
                    continue
                if "session" in message and message.get("session") != self.handle:
                    break
                if message.get("t") == "response" and "id" in message:
                    future = self.pending.pop(int(message["id"]), None)
                    if future is not None and not future.done():
                        if "error" in message:
                            future.set_exception(RuntimeError(str(message["error"])))
                        else:
                            future.set_result(message.get("result"))
                elif message.get("t") == "heartbeat":
                    if message.get("session") != self.handle:
                        break
                    state = message.get("desktop")
                    if state is not None:
                        try:
                            await self.server.on_agent_desktop_state(state)
                        except Exception:
                            LOGGER.debug("desktop state update failed", exc_info=True)
                    try:
                        self.writer.write(b'{"t":"pong"}\n')
                        await self.writer.drain()
                    except (ConnectionError, RuntimeError, OSError):
                        break
        except (ConnectionError, asyncio.IncompleteReadError, RuntimeError, OSError):
            pass
        finally:
            await self.close()

    async def call(
        self, method: str, args: dict[str, Any] | None = None, timeout: float = 10.0
    ) -> Any:
        if self._closed:
            raise RuntimeError("agent is not connected")
        async with self._lock:
            self._next_id += 1
            request_id = self._next_id
        future = self._loop.create_future()
        self.pending[request_id] = future
        request = {
            "t": "request",
            "id": request_id,
            "session": self.handle,
            "method": method,
            "args": args or {},
        }
        try:
            self.writer.write((json.dumps(request) + "\n").encode("utf-8"))
            await self.writer.drain()
        except Exception:
            self.pending.pop(request_id, None)
            raise
        try:
            return await asyncio.wait_for(future, timeout=timeout)
        except (TimeoutError, Exception):
            self.pending.pop(request_id, None)
            raise

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for future in list(self.pending.values()):
            if not future.done():
                future.set_exception(ConnectionError("agent disconnected"))
        self.pending.clear()
        try:
            self.writer.close()
            await self.writer.wait_closed()
        except Exception:
            LOGGER.debug("writer close failed", exc_info=True)
        self.reader_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self.reader_task


def use_named_pipe() -> bool:
    """Named pipes are the default IPC transport on Windows."""
    return sys.platform == "win32"


def _make_pipe_listener(pipe_name: str, handler: Any) -> Any:
    from pocketdesk.agent_pipe import NamedPipeListener

    return NamedPipeListener(pipe_name, handler)


class AgentIPCServer:
    def __init__(
        self,
        server: Any,
        host: str = "127.0.0.1",
        port: int = 8766,
        token: str | None = None,
        *,
        pipe_name: str | None = None,
        prefer_pipe: bool = True,
    ) -> None:
        self.server = server
        self.host = host
        self.port = port
        self.token = token
        self.pipe_name = pipe_name
        self.prefer_pipe = prefer_pipe
        self.transport = "tcp"
        self._site: asyncio.AbstractServer | None = None
        self._pipe: Any = None
        self.session: AgentSession | None = None

    async def start(self) -> None:
        if self.prefer_pipe and use_named_pipe():
            try:
                from pocketdesk.agent_pipe import default_pipe_name

                name = self.pipe_name or default_pipe_name()
                listener = _make_pipe_listener(name, self._handle)
                await listener.start()
                self._pipe = listener
                self.transport = "pipe"
                LOGGER.info("agent IPC listening on named pipe %s", name)
                return
            except Exception:
                LOGGER.warning(
                    "agent named pipe unavailable; falling back to loopback TCP",
                    exc_info=True,
                )
        self._site = await asyncio.start_server(self._handle, self.host, self.port)
        self.transport = "tcp"
        LOGGER.info("agent IPC listening on %s:%d", self.host, self.port)

    async def stop(self) -> None:
        # Close the active session first: Server.wait_closed() waits for all
        # connection handlers, and a live session handler waits for the agent.
        if self.session is not None:
            await self.session.close()
            self.session = None
        if self._pipe is not None:
            await self._pipe.stop()
            self._pipe = None
        if self._site is not None:
            self._site.close()
            await self._site.wait_closed()
            self._site = None

    async def _reject(self, writer: Any, code: str) -> None:
        with contextlib.suppress(Exception):
            writer.write(
                (json.dumps({"t": "error", "code": code}) + "\n").encode("utf-8")
            )
            await writer.drain()
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()

    async def _handle(self, reader: Any, writer: Any) -> None:
        try:
            first = await asyncio.wait_for(reader.readline(), timeout=5.0)
        except TimeoutError:
            first = b""
        try:
            hello = json.loads(first.decode("utf-8")) if first else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            hello = {}
        if (
            not isinstance(hello, dict)
            or hello.get("t") != "hello"
            or (self.token is not None and hello.get("token") != self.token)
        ):
            await self._reject(writer, "unauthorized")
            return
        if self.session is not None and not self.session.closed:
            LOGGER.warning("rejected second agent connection")
            await self._reject(writer, "agent_busy")
            return
        handle = secrets.token_urlsafe(24)
        writer.write(
            (json.dumps({"t": "hello_ack", "session": handle}) + "\n").encode("utf-8")
        )
        try:
            await writer.drain()
        except (ConnectionError, RuntimeError, OSError):
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            return
        capabilities = hello.get("capabilities")
        secure_supported = bool(
            capabilities.get("secure_desktop")
            if isinstance(capabilities, dict)
            else False
        )
        try:
            desktop = (
                DesktopState.from_payload(hello["desktop"])
                if "desktop" in hello
                else None
            )
        except (TypeError, ValueError):
            desktop = None
        session = AgentSession(self.server, reader, writer, handle)
        self.session = session
        self.server.agent_session = session
        try:
            await self.server.register_agent(
                desktop=desktop, secure_supported=secure_supported
            )
            await session.reader_task
        except asyncio.CancelledError:
            raise
        except Exception:
            LOGGER.debug("agent connection ended", exc_info=True)
        finally:
            if self.session is session:
                self.session = None
            if self.server.agent_session is session:
                self.server.agent_session = None
            await self.server.unregister_agent()
            await session.close()


def agent_token_path(settings: Any) -> Path:
    """Return the shared location of the agent IPC token."""
    if sys.platform == "win32":
        base = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "PocketDesk"
        created = not base.exists()
        base.mkdir(parents=True, exist_ok=True)
        if created:
            restrict_file(base)
        return base / "agent_ipc.token"
    return settings.config_dir / "agent_ipc.token"
