"""Opaque binary-frame tunnel helpers between one PC and one phone socket."""

from __future__ import annotations

import asyncio
import collections
import time
from typing import Any

from aiohttp import WSMsgType, web

# Never wait longer than this for one peer write to drain.
_MAX_SEND_TIMEOUT_S = 10.0


async def force_close(
    ws: web.WebSocketResponse, code: int = 1000, message: bytes = b""
) -> None:
    """Send a close frame without waiting long for a peer close reply."""
    if ws.closed:
        return
    try:
        await asyncio.wait_for(
            ws.close(code=code, message=message, drain=False), timeout=0.25
        )
    except (TimeoutError, ConnectionError, RuntimeError):
        return


class Tunnel:
    """Shared byte, frame-rate and close state for one PC/phone relay pair."""

    def __init__(
        self,
        pc_ws: web.WebSocketResponse,
        phone_ws: web.WebSocketResponse,
        *,
        idle_timeout: float,
        max_message_bytes: int,
        max_session_bytes: int,
        max_bytes_per_second: int,
        max_frames_per_second: int,
    ) -> None:
        self.pc_ws = pc_ws
        self.phone_ws = phone_ws
        self.idle_timeout = idle_timeout
        self.max_message_bytes = max_message_bytes
        self.max_session_bytes = max_session_bytes
        self.max_bytes_per_second = max_bytes_per_second
        self.max_frames_per_second = max_frames_per_second
        self._recent: collections.deque[tuple[float, int]] = collections.deque()
        self._recent_bytes = 0
        self._total_bytes = 0
        self._closed = False
        self._send_timeout = (
            min(idle_timeout, _MAX_SEND_TIMEOUT_S)
            if idle_timeout > 0
            else _MAX_SEND_TIMEOUT_S
        )

    async def fail(self, code: int, reason: bytes) -> None:
        if self._closed:
            return
        self._closed = True
        await asyncio.gather(
            force_close(self.pc_ws, code, reason),
            force_close(self.phone_ws, code, reason),
        )

    async def forward(
        self, src: web.WebSocketResponse, dst: web.WebSocketResponse, msg: Any
    ) -> bool:
        """Forward one received message. Return False when the pair must end."""
        msg_type = getattr(msg, "type", None)
        if msg_type != WSMsgType.BINARY:
            if msg_type == WSMsgType.TEXT:
                await self.fail(4409, b"binary frames only")
            elif msg_type in (
                WSMsgType.CLOSE,
                WSMsgType.ERROR,
                WSMsgType.CLOSED,
            ):
                await force_close(dst)
            else:
                await self.fail(4409, b"binary frames only")
            return False
        data = bytes(msg.data)
        if len(data) > self.max_message_bytes:
            await self.fail(4409, b"message too large")
            return False
        now = time.monotonic()
        self._recent.append((now, len(data)))
        self._recent_bytes += len(data)
        while self._recent and now - self._recent[0][0] > 1.0:
            _, expired_size = self._recent.popleft()
            self._recent_bytes -= expired_size
        if len(self._recent) > self.max_frames_per_second:
            await self.fail(4413, b"frame rate limit")
            return False
        if self._recent_bytes > self.max_bytes_per_second:
            await self.fail(4413, b"byte rate limit")
            return False
        self._total_bytes += len(data)
        if self._total_bytes > self.max_session_bytes:
            await self.fail(4413, b"session byte limit")
            return False
        try:
            await asyncio.wait_for(
                dst.send_bytes(data), timeout=self._send_timeout
            )
        except TimeoutError:
            await self.fail(4413, b"send timeout")
            return False
        except (ConnectionError, RuntimeError):
            await force_close(src)
            return False
        return True
