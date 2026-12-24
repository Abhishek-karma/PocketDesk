"""Screen capture via mss with cursor compositing and JPEG encoding."""

from __future__ import annotations

import io
import logging
import platform
import threading
from dataclasses import dataclass
from typing import Protocol

from pocketdesk.screen.cursor import (
    CursorProvider,
    WindowsCursorProvider,
    composite_cursor,
    enable_dpi_awareness,
    is_secure_desktop,
)
from pocketdesk.secure_desktop import (
    ensure_desktop_access,
    has_secure_desktop_access,
)

LOGGER = logging.getLogger("pocketdesk.screen.capture")


class ScreenError(Exception):
    """The requested monitor/frame cannot be produced right now."""

    code = "not_available"


class MonitorError(ScreenError):
    """The requested monitor does not exist (protocol ``bad_message``)."""

    code = "bad_message"


class SecureDesktopError(ScreenError):
    """The lock screen / UAC secure desktop cannot be captured."""


@dataclass(frozen=True)
class RawCapture:
    """One uncompressed BGRA monitor capture before scaling/JPEG."""

    bgra: bytes
    width: int
    height: int
    left: int
    top: int
    monitor_width: int
    monitor_height: int
    desktop_width: int
    desktop_height: int
    monitors: int
    cursor: tuple[int, int] | None = None


@dataclass(frozen=True)
class CapturedFrame:
    jpeg: bytes
    width: int
    height: int
    left: int
    top: int
    monitor_width: int
    monitor_height: int
    desktop_width: int
    desktop_height: int
    monitors: int


class ScreenSource(Protocol):
    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture: ...

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame: ...


class MssScreen:
    """Windows capture source. One mss handle per worker thread."""

    def __init__(self, cursor_provider: CursorProvider | None = None) -> None:
        self._local = threading.local()
        self._cursor_provider = cursor_provider or WindowsCursorProvider()
        enable_dpi_awareness()

    def _handle(self) -> object:
        handle = getattr(self._local, "handle", None)
        if handle is None:
            import mss

            handle = mss.MSS()
            self._local.handle = handle
        return handle

    def probe(self) -> None:
        """Verify that at least one monitor is available."""
        import mss

        with mss.MSS() as handle:
            if len(handle.monitors) < 2:
                raise ScreenError("no monitor available")

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        handle = self._handle()
        monitors = handle.monitors  # type: ignore[attr-defined]
        if monitor < 1 or monitor >= len(monitors):
            raise MonitorError("monitor out of range")
        if platform.system() == "Windows" and is_secure_desktop():
            if not has_secure_desktop_access():
                raise SecureDesktopError("screen is locked or on a secure desktop")
            with ensure_desktop_access() as allowed:
                if not allowed:
                    raise SecureDesktopError("screen is locked or on a secure desktop")
                return self._grab_monitor(handle, monitors, monitor, with_cursor)
        return self._grab_monitor(handle, monitors, monitor, with_cursor)

    def _grab_monitor(
        self,
        handle: object,
        monitors: list[dict[str, int]],
        monitor: int,
        with_cursor: bool,
    ) -> RawCapture:
        info = monitors[monitor]
        left = int(info["left"])
        top = int(info["top"])
        shot = handle.grab(info)  # type: ignore[attr-defined]
        bgra: bytes = shot.bgra
        cursor: tuple[int, int] | None = None
        if with_cursor:
            composited = self._composite_cursor(shot, left, top)
            if composited is not None:
                cursor, bgra = composited
        desktop = monitors[0]
        return RawCapture(
            bgra=bgra,
            width=int(shot.width),
            height=int(shot.height),
            left=left,
            top=top,
            monitor_width=int(info["width"]),
            monitor_height=int(info["height"]),
            desktop_width=int(desktop["width"]),
            desktop_height=int(desktop["height"]),
            monitors=len(monitors) - 1,
            cursor=cursor,
        )

    def _composite_cursor(
        self, shot: object, left: int, top: int
    ) -> tuple[tuple[int, int], bytes] | None:
        try:
            snapshot = self._cursor_provider.snapshot()
        except Exception:
            LOGGER.debug("cursor provider failed", exc_info=True)
            return None
        if snapshot is None:
            return None
        buffer = bytearray(shot.bgra)  # type: ignore[attr-defined]
        drew = composite_cursor(
            buffer,
            int(shot.width),  # type: ignore[attr-defined]
            int(shot.height),  # type: ignore[attr-defined]
            snapshot,
            origin_x=left,
            origin_y=top,
        )
        if not drew:
            return None
        return (snapshot.x, snapshot.y), bytes(buffer)

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        from PIL import Image

        width = max(1, round(raw.width * scale))
        height = max(1, round(raw.height * scale))
        image = Image.frombuffer(
            "RGB", (raw.width, raw.height), raw.bgra, "raw", "BGRX", 0, 1
        )
        if (width, height) != (raw.width, raw.height):
            resampling = (
                Image.Resampling.BOX if scale <= 0.5 else Image.Resampling.BILINEAR
            )
            image = image.resize((width, height), resampling)
        # Per-call buffer: concurrent streamers share one source across threads.
        buffer = io.BytesIO()
        image.save(
            buffer,
            format="JPEG",
            quality=int(quality),
            optimize=False,
            subsampling=2,
        )
        return CapturedFrame(
            jpeg=buffer.getvalue(),
            width=width,
            height=height,
            left=raw.left,
            top=raw.top,
            monitor_width=raw.monitor_width,
            monitor_height=raw.monitor_height,
            desktop_width=raw.desktop_width,
            desktop_height=raw.desktop_height,
            monitors=raw.monitors,
        )

    def close(self) -> None:
        handle = getattr(self._local, "handle", None)
        if handle is not None:
            handle.close()
            self._local.handle = None


def build_screen_source() -> ScreenSource | None:
    """Return a working capture source, or None when capture is unavailable."""
    if platform.system() != "Windows":
        return None
    try:
        source = MssScreen()
        source.probe()
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - desktop dependent
        LOGGER.warning("screen capture unavailable: %s", type(exc).__name__)
        return None
    LOGGER.info("using mss screen capture")
    return source
