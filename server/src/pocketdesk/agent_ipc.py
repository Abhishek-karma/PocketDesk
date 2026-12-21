"""Minimal IPC between the service and an interactive agent."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any

LOGGER = logging.getLogger("pocketdesk.agent_ipc")


class AgentIPCServer:
    def __init__(self, server: Any, host: str = "127.0.0.1", port: int = 8766) -> None:
        self.server = server
        self.host = host
        self.port = port
        self._sites: list[asyncio.AbstractServer] = []
        self._connections: set[asyncio.Task[None]] = set()

    async def start(self) -> None:
        site = await asyncio.start_server(self._handle, self.host, self.port)
        self._sites.append(site)
        LOGGER.info("agent IPC listening on %s:%d", self.host, self.port)

    async def stop(self) -> None:
        for site in self._sites:
            site.close()
            await site.wait_closed()
        self._sites.clear()
        for task in list(self._connections):
            task.cancel()
        self._connections.clear()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._connections.add(task)
        try:
            await self.server.register_agent()
            while True:
                data = await reader.readline()
                if not data:
                    break
                try:
                    message = json.loads(data.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if message.get("t") == "heartbeat":
                    writer.write(b'{"t":"pong"}\n')
                    await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            await self.server.unregister_agent()
            if task is not None:
                self._connections.discard(task)

