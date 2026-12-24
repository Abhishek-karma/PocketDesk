"""Adaptive screen streaming loop: capture, idle-skip, encode, send, react."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, TypeVar

from pocketdesk.protocol.codec import MAX_SCREEN_JPEG_BYTES, encode_screen_frame
from pocketdesk.protocol.messages import ScreenInfo
from pocketdesk.screen.capture import (
    CapturedFrame,
    RawCapture,
    ScreenError,
    ScreenSource,
)
from pocketdesk.screen.idle import SKIP, IdleTracker, frame_signature

LOGGER = logging.getLogger("pocketdesk.screen.streamer")
_T = TypeVar("_T")
QUALITY_FLOOR = 10
LAG_DROP_THRESHOLD = 3
RECOVERY_SECONDS = 3.0


@dataclass(frozen=True)
class ScreenSettings:
    fps: int = 15
    quality: int = 60
    scale: float = 0.5
    monitor: int = 1


class ScreenStreamer:
    """One monitor stream for one authenticated WebSocket connection."""

    def __init__(
        self,
        source: ScreenSource,
        settings: ScreenSettings,
        send_info: Callable[[ScreenInfo], Awaitable[None]],
        send_frame: Callable[[bytes], Awaitable[None]],
        send_error: Callable[[str, str], Awaitable[None]],
        on_geometry: Callable[[tuple[int, int, int, int]], None],
        on_stopped: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        capture_cursor: bool = True,
    ) -> None:
        self._source = source
        self._settings = settings
        self._send_info = send_info
        self._send_frame = send_frame
        self._send_error = send_error
        self._on_geometry = on_geometry
        self._on_stopped = on_stopped
        self._clock = clock
        self._capture_cursor = capture_cursor
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="pocketdesk-screen"
        )
        self._quality = settings.quality
        self._fps = float(settings.fps)
        self._sequence = 0
        self._last_sent = 0
        self._last_acked = 0
        self._good_since: float | None = None
        self._resend_info = True
        self._force_next = False
        self._grab_monitor = settings.monitor
        self._idle = IdleTracker()
        self._task: asyncio.Task[None] | None = None
        self._active = False
        self._rect: tuple[int, int, int, int] | None = None
        self._desktop_size: tuple[int, int] | None = None
        self._monitors: int | None = None
        self._resources_closed = False

    @property
    def active(self) -> bool:
        return self._active

    @property
    def rect(self) -> tuple[int, int, int, int] | None:
        return self._rect

    @property
    def settings_monitor(self) -> int:
        return self._settings.monitor

    async def start(self) -> None:
        """Capture a first frame, announce geometry, and start the loop."""
        self._active = True
        try:
            raw = await self._grab()
            self._monitors = raw.monitors
            frame = await self._encode_fitting(raw)
            await self._emit_info(frame)
            signature = await self._run_blocking(frame_signature, raw)
            self._idle.classify(signature, raw.cursor, self._clock())
            await self._send_encoded(frame, 0)
            self._last_sent = 0
            self._sequence = 1
        except BaseException:
            await self.stop()
            raise
        self._task = asyncio.create_task(self._run())

    async def update(
        self,
        fps: int | None = None,
        quality: int | None = None,
        scale: float | None = None,
        monitor: int | None = None,
    ) -> bool:
        """Apply screen_update fields; return False when rejected as invalid."""
        if (
            monitor is not None
            and self._monitors is not None
            and not (1 <= monitor <= self._monitors)
        ):
            await self._report_error("bad_message", "monitor out of range")
            return False
        changed_geometry = (
            monitor is not None and monitor != self._settings.monitor
        ) or (scale is not None and scale != self._settings.scale)
        self._settings = ScreenSettings(
            fps=fps if fps is not None else self._settings.fps,
            quality=quality if quality is not None else self._settings.quality,
            scale=scale if scale is not None else self._settings.scale,
            monitor=monitor if monitor is not None else self._settings.monitor,
        )
        self._quality = self._settings.quality
        self._fps = float(self._settings.fps)
        self._good_since = None
        self._force_next = True
        if changed_geometry:
            self._resend_info = True
        return True

    def ack(self, sequence: int) -> None:
        self._last_acked = sequence

    async def stop(self) -> None:
        self._active = False
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self._finish_resources()

    async def _finish_resources(self) -> None:
        if self._resources_closed:
            return
        self._resources_closed = True
        close = getattr(self._source, "close", None)
        if close is not None:
            try:
                loop = asyncio.get_running_loop()
                await loop.run_in_executor(self._executor, close)
            except Exception:
                LOGGER.debug("screen source close failed", exc_info=True)
        self._executor.shutdown(wait=False, cancel_futures=True)

    async def _run_blocking(self, function: Callable[..., _T], *args: Any) -> _T:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, function, *args)

    async def _grab(self) -> RawCapture:
        return await self._run_blocking(
            self._source.grab,
            self._settings.monitor,
            self._capture_cursor,
        )

    async def _encode_fitting(self, raw: RawCapture) -> CapturedFrame:
        for _ in range(12):
            frame = await self._run_blocking(
                self._source.encode,
                raw,
                self._settings.scale,
                self._quality,
            )
            if len(frame.jpeg) <= MAX_SCREEN_JPEG_BYTES:
                return frame
            if self._quality <= QUALITY_FLOOR:
                raise ScreenError(
                    "frame exceeds the 512 KiB screen frame limit; lower scale"
                )
            self._quality = max(QUALITY_FLOOR, self._quality - 10)
        raise ScreenError("could not fit the frame into the 512 KiB screen frame limit")

    async def _emit_info(self, frame: CapturedFrame) -> None:
        info = ScreenInfo(
            w=frame.desktop_width,
            h=frame.desktop_height,
            sw=frame.width,
            sh=frame.height,
            mx=frame.left,
            my=frame.top,
            mw=frame.monitor_width,
            mh=frame.monitor_height,
            monitors=frame.monitors,
        )
        await self._send_info(info)
        self._rect = (frame.left, frame.top, frame.monitor_width, frame.monitor_height)
        self._desktop_size = (frame.desktop_width, frame.desktop_height)
        self._monitors = frame.monitors
        self._on_geometry(self._rect)
        self._resend_info = False

    async def _send_encoded(self, frame: CapturedFrame, sequence: int) -> None:
        await self._send_frame(
            encode_screen_frame(sequence, frame.width, frame.height, frame.jpeg)
        )

    async def _run(self) -> None:
        try:
            while self._active:
                started = self._clock()
                try:
                    self._grab_monitor = self._settings.monitor
                    raw = await self._grab()
                    self._monitors = raw.monitors
                    signature = await self._run_blocking(frame_signature, raw)
                    decision = self._idle.classify(signature, raw.cursor, self._clock())
                    force = self._force_next or self._resend_info
                    self._force_next = False
                    changed_geometry = self._rect is not None and (
                        (
                            raw.left,
                            raw.top,
                            raw.monitor_width,
                            raw.monitor_height,
                        )
                        != self._rect
                        or (raw.desktop_width, raw.desktop_height) != self._desktop_size
                    )
                    if changed_geometry:
                        # A lock/UAC/sign-in transition can change resolution.
                        self._resend_info = True
                        force = True
                    if decision != SKIP or force:
                        frame = await self._encode_fitting(raw)
                        if (
                            self._resend_info
                            and self._grab_monitor == self._settings.monitor
                        ):
                            await self._emit_info(frame)
                        sequence = self._sequence
                        self._sequence = (self._sequence + 1) & 0xFFFFFFFF
                        await self._send_encoded(frame, sequence)
                        self._last_sent = sequence
                    self._adapt(self._clock())
                except ScreenError as exc:
                    await self._report_error(exc.code, str(exc))
                    break
                except asyncio.CancelledError:
                    raise
                except Exception:
                    LOGGER.exception("screen stream failed")
                    await self._report_error("internal", "screen stream failed")
                    break

                now = self._clock()
                fps = self._idle.cadence(now, self._fps)
                delay = 1.0 / max(fps, 1.0) - (now - started)
                if delay > 0:
                    await asyncio.sleep(delay)
                else:
                    await asyncio.sleep(0)
        finally:
            self._active = False
            self._rect = None
            with contextlib.suppress(Exception):
                await self._finish_resources()
            if self._on_stopped is not None:
                try:
                    self._on_stopped()
                except Exception:
                    LOGGER.debug("screen stop callback failed", exc_info=True)

    def _adapt(self, now: float) -> None:
        lag = (self._last_sent - self._last_acked) & 0xFFFFFFFF
        if lag > LAG_DROP_THRESHOLD:
            self._quality = max(QUALITY_FLOOR, self._quality - 10)
            self._fps = min(self._fps, 10.0)
            self._good_since = None
        elif lag <= 1:
            if self._good_since is None:
                self._good_since = now
            elif now - self._good_since >= RECOVERY_SECONDS:
                self._quality = min(self._settings.quality, self._quality + 5)
                self._fps = float(self._settings.fps)
                self._good_since = None
        else:
            self._good_since = None

    async def _report_error(self, code: str, message: str) -> None:
        try:
            await self._send_error(code, message)
        except Exception:
            LOGGER.debug("could not report screen error", exc_info=True)
