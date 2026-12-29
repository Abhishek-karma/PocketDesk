"""Route mouse, keyboard, and screen calls to ``PocketDeskHelper`` on Winlogon."""

from __future__ import annotations

import base64
import io
import logging
from collections.abc import Callable
from typing import Any

from pocketdesk.desktop import DesktopKind, DesktopState, detect_desktop_state
from pocketdesk.helper_client import HelperClient
from pocketdesk.helper_protocol import (
    ButtonReq,
    CaptureReq,
    ClickReq,
    HelperRequest,
    HotkeyReq,
    KeyReq,
    MoveReq,
    PointerAbsReq,
    ReleaseAllReq,
    ScrollReq,
    TapAbsReq,
    TextReq,
    ZoomReq,
)
from pocketdesk.input.base import Rect
from pocketdesk.screen.capture import (
    CapturedFrame,
    MonitorError,
    RawCapture,
    ScreenError,
)

LOGGER = logging.getLogger("pocketdesk.desktop_router")

_shared_client: HelperClient | None = None


def shared_helper_client() -> HelperClient:
    global _shared_client
    if _shared_client is None:
        _shared_client = HelperClient()
    return _shared_client


def _needs_helper(detector: Callable[[], DesktopState]) -> bool:
    """Return True when the normal-user process cannot access ``Default``.

    On Windows, a normal-user process gets ``ERROR_ACCESS_DENIED`` from
    ``OpenInputDesktop`` while ``Winlogon`` (lock, sign-in, password) or a UAC
    prompt is active, so ``detect_desktop_state()`` returns ``DesktopKind.NONE``.
    Every non-``ACTIVE`` state must route through the ``LocalSystem`` helper.
    """
    return detector().kind is not DesktopKind.ACTIVE


class DesktopAwareMouse:
    """Use ``HelperClient`` on secure desktops and ``local`` on ``Default``."""

    def __init__(
        self,
        local: Any,
        helper: HelperClient,
        *,
        detector: Callable[[], DesktopState] = detect_desktop_state,
    ) -> None:
        self._local = local
        self._helper = helper
        self._detector = detector
        self._was_secure = False
        self._logged_unavailable = False

    def _send(self, req: HelperRequest) -> bool:
        response = self._helper.request(req)
        if response is not None and response.ok:
            self._logged_unavailable = False
            return True
        if not self._logged_unavailable:
            self._logged_unavailable = True
            LOGGER.info("secure desktop active; helper unavailable for mouse input")
        return False

    def _check_transition(self) -> bool:
        secure = _needs_helper(self._detector)
        if self._was_secure != secure:
            self._helper.request(ReleaseAllReq(op="release_all"))
            self._logged_unavailable = False
            if not secure:
                from pocketdesk.input.mouse import restore_hidden_cursor_windows

                restore_hidden_cursor_windows()
        self._was_secure = secure
        return secure

    def move(self, dx: int, dy: int) -> None:
        if self._check_transition():
            self._send(MoveReq(op="move", dx=int(dx), dy=int(dy)))
            return
        self._local.move(dx, dy)

    def click(self, button: str, count: int) -> None:
        if self._check_transition():
            self._send(ClickReq(op="click", button=button, count=count))  # type: ignore[arg-type]
            return
        self._local.click(button, count)

    def down(self, button: str) -> None:
        if self._check_transition():
            self._send(ButtonReq(op="down", button=button))  # type: ignore[arg-type]
            return
        self._local.down(button)

    def up(self, button: str) -> None:
        if self._check_transition():
            self._send(ButtonReq(op="up", button=button))  # type: ignore[arg-type]
            return
        self._local.up(button)

    def scroll(self, dx: int, dy: int) -> None:
        if self._check_transition():
            self._send(ScrollReq(op="scroll", dx=int(dx), dy=int(dy)))
            return
        self._local.scroll(dx, dy)

    def zoom(self, steps: int) -> None:
        if self._check_transition():
            self._send(ZoomReq(op="zoom", steps=int(steps)))
            return
        self._local.zoom(steps)

    def tap_abs(
        self, x: float, y: float, button: str, rect: Rect | None = None
    ) -> None:
        if self._check_transition():
            self._send(
                TapAbsReq(
                    op="tap_abs",
                    x=float(x),
                    y=float(y),
                    button=button,  # type: ignore[arg-type]
                    rect=list(rect) if rect is not None else None,
                )
            )
            return
        self._local.tap_abs(x, y, button, rect)

    def pointer_abs(
        self, action: str, x: float, y: float, button: str, rect: Rect
    ) -> None:
        if self._check_transition():
            self._send(
                PointerAbsReq(
                    op="pointer_abs",
                    action=action,  # type: ignore[arg-type]
                    x=float(x),
                    y=float(y),
                    button=button,  # type: ignore[arg-type]
                    rect=list(rect),
                )
            )
            return
        self._local.pointer_abs(action, x, y, button, rect)

    def release_all(self) -> None:
        """Release any held mouse/key state on the helper if it was used."""
        if self._was_secure or _needs_helper(self._detector):
            self._helper.request(ReleaseAllReq(op="release_all"))
            self._was_secure = False


class DesktopAwareKeyboard:
    """Use ``HelperClient`` on secure desktops and ``local`` on ``Default``."""

    def __init__(
        self,
        local: Any,
        helper: HelperClient,
        *,
        detector: Callable[[], DesktopState] = detect_desktop_state,
    ) -> None:
        self._local = local
        self._helper = helper
        self._detector = detector
        self._was_secure = False
        self._logged_unavailable = False

    def _check_transition(self) -> bool:
        secure = _needs_helper(self._detector)
        if self._was_secure != secure:
            self._helper.request(ReleaseAllReq(op="release_all"))
            self._logged_unavailable = False
            if not secure:
                from pocketdesk.input.mouse import restore_hidden_cursor_windows

                restore_hidden_cursor_windows()
        self._was_secure = secure
        return secure

    def _send(self, req: HelperRequest) -> None:
        response = self._helper.request(req)
        if response is not None and response.ok:
            self._logged_unavailable = False
            return
        if not self._logged_unavailable:
            self._logged_unavailable = True
            LOGGER.info("secure desktop active; helper unavailable for keyboard input")

    def key(self, name: str, action: str) -> None:
        if self._check_transition():
            self._send(KeyReq(op="key", key=name, action=action))  # type: ignore[arg-type]
            return
        self._local.key(name, action)

    def hotkey(self, keys: list[str]) -> None:
        if self._check_transition():
            self._send(HotkeyReq(op="hotkey", keys=keys))
            return
        self._local.hotkey(keys)

    def type_text(self, text: str) -> None:
        if self._check_transition():
            self._send(TextReq(op="text", text=text))
            return
        self._local.type_text(text)


class DesktopAwareScreen:
    """Serve ``Winlogon`` frames via ``HelperClient`` when the desktop is secure."""

    def __init__(
        self,
        local: Any,
        helper: HelperClient,
        *,
        detector: Callable[[], DesktopState] = detect_desktop_state,
    ) -> None:
        self._local = local
        self._helper = helper
        self._detector = detector
        self._last_jpeg: dict[bytes, CapturedFrame] = {}
        self._last_scale: float = 0.5
        self._last_quality: int = 60

    def probe(self) -> None:
        self._local.probe()

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        if not _needs_helper(self._detector):
            try:
                return self._local.grab(monitor, with_cursor=with_cursor)  # type: ignore[no-any-return]
            except Exception as exc:
                # Desktop transitions (Win+L, UAC) can race right between
                # OpenInputDesktop() and mss BitBlt(). Fall through to the
                # helper instead of killing the screen stream.
                if _needs_helper(self._detector) or "BitBlt" in str(exc):
                    LOGGER.debug(
                        "local grab failed during desktop switch; trying helper: %s",
                        type(exc).__name__,
                    )
                else:
                    raise
        response = self._helper.request(
            CaptureReq(
                op="capture",
                monitor=monitor,
                scale=self._last_scale,
                quality=self._last_quality,
                with_cursor=with_cursor,
            )
        )
        if response is None:
            raise ScreenError("secure desktop helper unavailable")
        if not response.ok:
            if response.code == "bad_message":
                raise MonitorError(response.error or "monitor out of range")
            raise ScreenError(response.error or "secure desktop capture unavailable")
        import binascii

        try:
            jpeg = base64.b64decode(response.jpeg_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ScreenError("invalid JPEG from helper") from exc
        frame = CapturedFrame(
            jpeg=jpeg,
            width=response.width,
            height=response.height,
            left=response.left,
            top=response.top,
            monitor_width=response.monitor_width,
            monitor_height=response.monitor_height,
            desktop_width=response.desktop_width,
            desktop_height=response.desktop_height,
            monitors=response.monitors,
        )
        # Keep only the latest encoded secure-desktop frame for zero re-encode.
        self._last_jpeg = {jpeg: frame}
        return RawCapture(
            bgra=jpeg,
            width=response.width,
            height=response.height,
            left=response.left,
            top=response.top,
            monitor_width=response.monitor_width,
            monitor_height=response.monitor_height,
            desktop_width=response.desktop_width,
            desktop_height=response.desktop_height,
            monitors=response.monitors,
        )

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        import math

        raw_scale = float(scale)
        clamped_scale = (
            max(0.06, min(1.0, raw_scale)) if math.isfinite(raw_scale) else 0.5
        )
        clamped_quality = max(10, min(95, int(quality)))
        self._last_scale = clamped_scale
        self._last_quality = clamped_quality
        cached = self._last_jpeg.get(raw.bgra)
        if cached is not None:
            if (
                round(cached.monitor_width * clamped_scale) == cached.width
                and cached.jpeg[:2] == b"\xff\xd8"
            ):
                return cached
            from PIL import Image

            image: Any = Image.open(io.BytesIO(cached.jpeg))
            width = max(1, round(cached.monitor_width * clamped_scale))
            height = max(1, round(cached.monitor_height * clamped_scale))
            if (width, height) != image.size:
                image = image.resize((width, height), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            image.save(
                buf,
                format="JPEG",
                quality=clamped_quality,
                optimize=False,
                subsampling=2,
            )
            return CapturedFrame(
                jpeg=buf.getvalue(),
                width=width,
                height=height,
                left=cached.left,
                top=cached.top,
                monitor_width=cached.monitor_width,
                monitor_height=cached.monitor_height,
                desktop_width=cached.desktop_width,
                desktop_height=cached.desktop_height,
                monitors=cached.monitors,
            )
        return self._local.encode(raw, clamped_scale, clamped_quality)  # type: ignore[no-any-return]

    def close(self) -> None:
        self._last_jpeg.clear()
        self._local.close()
