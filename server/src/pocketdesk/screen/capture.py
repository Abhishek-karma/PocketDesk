"""Screen capture via mss, with a testable source protocol."""

from __future__ import annotations

import io
import logging
import platform
import threading
from dataclasses import dataclass
from typing import Protocol

LOGGER = logging.getLogger("pocketdesk.screen.capture")


class ScreenError(Exception):
    """The requested monitor/frame cannot be produced right now."""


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
    def capture(self, monitor: int, scale: float, quality: int) -> CapturedFrame: ...


class MssScreen:
    """Windows capture source. One mss handle per worker thread."""

    def __init__(self) -> None:
        self._local = threading.local()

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

    def capture(self, monitor: int, scale: float, quality: int) -> CapturedFrame:
        from PIL import Image

        handle = self._handle()
        monitors = handle.monitors  # type: ignore[attr-defined]
        if monitor < 1 or monitor >= len(monitors):
            raise ScreenError("monitor out of range")
        info = monitors[monitor]
        shot = handle.grab(info)  # type: ignore[attr-defined]
        image = Image.frombuffer(
            "RGB", (shot.width, shot.height), shot.bgra, "raw", "BGRX", 0, 1
        )
        width = max(1, round(shot.width * scale))
        height = max(1, round(shot.height * scale))
        if (width, height) != (shot.width, shot.height):
            image = image.resize((width, height), Image.Resampling.BILINEAR)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=quality, optimize=False)
        desktop = monitors[0]
        return CapturedFrame(
            jpeg=buffer.getvalue(),
            width=width,
            height=height,
            left=int(info["left"]),
            top=int(info["top"]),
            monitor_width=int(info["width"]),
            monitor_height=int(info["height"]),
            desktop_width=int(desktop["width"]),
            desktop_height=int(desktop["height"]),
            monitors=len(monitors) - 1,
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
