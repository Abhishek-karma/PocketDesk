"""Dedicated secure-desktop capture thread for ``PocketDeskHelper``.

Isolated from the input thread: real Windows 11 ``Winlogon`` testing showed
that keeping ``mss``/GDI off the ``SendInput`` thread is required so
``SendInput`` does not fail with ``ERROR_ACCESS_DENIED (5)``.
"""

from __future__ import annotations

import base64
import io
import logging
import queue
import threading
from dataclasses import dataclass

from pocketdesk.desktop import DesktopKind, detect_desktop_state
from pocketdesk.protocol.codec import MAX_SCREEN_JPEG_BYTES
from pocketdesk.secure_desktop import InputDesktopAttachment

LOGGER = logging.getLogger("pocketdesk.helper_capture")


@dataclass(frozen=True)
class HelperCaptureResult:
    ok: bool
    error: str = ""
    code: str = ""
    desktop: str = ""
    session_id: int | None = None
    jpeg_b64: str = ""
    width: int = 0
    height: int = 0
    left: int = 0
    top: int = 0
    monitor_width: int = 0
    monitor_height: int = 0
    desktop_width: int = 0
    desktop_height: int = 0
    monitors: int = 0


@dataclass(frozen=True)
class _CaptureJob:
    monitor: int
    scale: float
    quality: int
    with_cursor: bool
    reply: queue.Queue[HelperCaptureResult]


class HelperCaptureThread:
    """Single clean thread that owns ``mss.MSS()`` and attaches per job."""

    def __init__(self) -> None:
        self._jobs: queue.Queue[_CaptureJob | None] = queue.Queue(maxsize=4)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        with self._lock:
            if not self._started:
                self._thread = threading.Thread(
                    target=self._loop, name="helper-capture", daemon=True
                )
                self._started = True
                self._thread.start()

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            thread = self._thread
            self._thread = None
            self._started = False
        try:
            self._jobs.put_nowait(None)
        except queue.Full:
            pass
        if thread is not None:
            thread.join(timeout=2.0)

    def capture(
        self,
        monitor: int,
        scale: float,
        quality: int,
        with_cursor: bool,
        *,
        timeout_s: float = 3.0,
    ) -> HelperCaptureResult:
        self.start()
        reply: queue.Queue[HelperCaptureResult] = queue.Queue(maxsize=1)
        job = _CaptureJob(monitor, scale, quality, with_cursor, reply)
        try:
            self._jobs.put(job, timeout=0.5)
        except queue.Full:
            return HelperCaptureResult(ok=False, code="busy", error="capture busy")
        try:
            return reply.get(timeout=timeout_s)
        except queue.Empty:
            return HelperCaptureResult(
                ok=False, code="timeout", error="capture timed out"
            )

    def _loop(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                return
            result = self._run_one(job)
            job.reply.put(result)

    def _run_one(self, job: _CaptureJob) -> HelperCaptureResult:
        state = detect_desktop_state()
        if state.kind is DesktopKind.NONE:
            return HelperCaptureResult(
                ok=False,
                code="not_available",
                error="no active console desktop",
                desktop=state.kind.value,
                session_id=state.session_id,
            )
        attachment = InputDesktopAttachment()
        attached = False
        try:
            if state.is_secure:
                attachment.__enter__()
                attached = True
            return self._grab_and_encode(job, state.kind.value, state.session_id)
        except Exception as exc:  # noqa: BLE001
            return HelperCaptureResult(
                ok=False,
                code="not_available",
                error=f"{type(exc).__name__}",
                desktop=state.kind.value,
                session_id=state.session_id,
            )
        finally:
            if attached:
                attachment.__exit__(None, None, None)

    def _grab_and_encode(
        self,
        job: _CaptureJob,
        desktop_kind: str,
        session_id: int | None,
    ) -> HelperCaptureResult:
        import mss
        from PIL import Image

        from pocketdesk.screen.cursor import WindowsCursorProvider, composite_cursor

        with mss.MSS() as sct:
            monitors = sct.monitors
            if job.monitor < 1 or job.monitor >= len(monitors):
                return HelperCaptureResult(
                    ok=False,
                    code="bad_message",
                    error="monitor out of range",
                    desktop=desktop_kind,
                    session_id=session_id,
                )
            info = monitors[job.monitor]
            desktop = monitors[0]
            shot = sct.grab(info)
            bgra: bytes = shot.bgra
            left, top = int(info["left"]), int(info["top"])
            if job.with_cursor:
                try:
                    snapshot = WindowsCursorProvider().snapshot()
                    if snapshot is not None:
                        buf = bytearray(bgra)
                        if composite_cursor(
                            buf,
                            int(shot.width),
                            int(shot.height),
                            snapshot,
                            origin_x=left,
                            origin_y=top,
                        ):
                            bgra = bytes(buf)
                except Exception:
                    LOGGER.debug("helper cursor composite failed", exc_info=True)
            width = max(1, round(int(shot.width) * job.scale))
            height = max(1, round(int(shot.height) * job.scale))
            image = Image.frombuffer(
                "RGB", (int(shot.width), int(shot.height)), bgra, "raw", "BGRX", 0, 1
            )
            if (width, height) != (int(shot.width), int(shot.height)):
                resampling = (
                    Image.Resampling.BOX
                    if job.scale <= 0.5
                    else Image.Resampling.BILINEAR
                )
                image = image.resize((width, height), resampling)
            out = io.BytesIO()
            quality = int(job.quality)
            jpeg = b""
            while True:
                out.seek(0)
                out.truncate(0)
                image.save(
                    out,
                    format="JPEG",
                    quality=quality,
                    optimize=False,
                    subsampling=2,
                )
                jpeg = out.getvalue()
                if len(jpeg) <= MAX_SCREEN_JPEG_BYTES:
                    break
                if quality > 25:
                    quality = max(25, quality - 15)
                    continue
                if width <= 320 or height <= 180:
                    return HelperCaptureResult(
                        ok=False,
                        code="too_large",
                        error="capture exceeds IPC frame limit",
                        desktop=desktop_kind,
                        session_id=session_id,
                    )
                width = max(1, round(width * 0.75))
                height = max(1, round(height * 0.75))
                image = image.resize((width, height), Image.Resampling.BILINEAR)
            return HelperCaptureResult(
                ok=True,
                desktop=desktop_kind,
                session_id=session_id,
                jpeg_b64=base64.b64encode(jpeg).decode("ascii"),
                width=width,
                height=height,
                left=left,
                top=top,
                monitor_width=int(info["width"]),
                monitor_height=int(info["height"]),
                desktop_width=int(desktop["width"]),
                desktop_height=int(desktop["height"]),
                monitors=len(monitors) - 1,
            )
