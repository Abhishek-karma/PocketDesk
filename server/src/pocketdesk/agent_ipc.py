"""Minimal IPC between the service and an interactive agent."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger("pocketdesk.agent_ipc")


class AgentSession:
    def __init__(
        self, server: Any, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.server = server
        self.reader = reader
        self.writer = writer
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
                if message.get("t") == "response" and "id" in message:
                    future = self.pending.pop(int(message["id"]), None)
                    if future is not None and not future.done():
                        if "error" in message:
                            future.set_exception(RuntimeError(str(message["error"])))
                        else:
                            future.set_result(message.get("result"))
                elif message.get("t") == "heartbeat":
                    try:
                        self.writer.write(b'{"t":"pong"}\n')
                        await self.writer.drain()
                    except (ConnectionError, RuntimeError):
                        break
                elif message.get("t") == "hello":
                    pass
        except (ConnectionError, asyncio.IncompleteReadError, RuntimeError):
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
            "method": method,
            "args": args or {},
        }
        self.writer.write((json.dumps(request) + "\n").encode("utf-8"))
        await self.writer.drain()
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


class AgentIPCServer:
    def __init__(
        self,
        server: Any,
        host: str = "127.0.0.1",
        port: int = 8766,
        token: str | None = None,
    ) -> None:
        self.server = server
        self.host = host
        self.port = port
        self.token = token
        self._site: asyncio.AbstractServer | None = None
        self.session: AgentSession | None = None

    async def start(self) -> None:
        self._site = await asyncio.start_server(self._handle, self.host, self.port)
        LOGGER.info("agent IPC listening on %s:%d", self.host, self.port)

    async def stop(self) -> None:
        if self._site is not None:
            self._site.close()
            await self._site.wait_closed()
            self._site = None
        if self.session is not None:
            await self.session.close()
            self.session = None

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            first = await asyncio.wait_for(reader.readline(), timeout=5.0)
        except TimeoutError:
            first = b""
        try:
            hello = json.loads(first.decode("utf-8")) if first else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            hello = {}
        if hello.get("t") != "hello" or (
            self.token is not None and hello.get("token") != self.token
        ):
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            return
        session = AgentSession(self.server, reader, writer)
        self.session = session
        self.server.agent_session = session
        try:
            await self.server.register_agent()
            await session.reader_task
        except Exception:
            LOGGER.debug("agent connection ended", exc_info=True)
        finally:
            if self.session is session:
                self.session = None
            self.server.agent_session = None
            await self.server.unregister_agent()
            await session.close()


def agent_token_path(settings: Any) -> Path:
    """Return the shared location of the agent IPC token."""
    if sys.platform == "win32":
        base = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "PocketDesk"
        base.mkdir(parents=True, exist_ok=True)
        return base / "agent_ipc.token"
    return settings.config_dir / "agent_ipc.token"
