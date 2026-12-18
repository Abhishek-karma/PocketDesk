"""Windows cursor compositing and secure-desktop detection for screen capture."""

from __future__ import annotations

import ctypes
import logging
import platform
from dataclasses import dataclass
from typing import Any, Protocol

LOGGER = logging.getLogger("pocketdesk.screen.cursor")

FALLBACK_RADIUS = 7
_DESKTOP_READOBJECTS = 0x0001
_UOI_NAME = 2
_DPI_SET = False


@dataclass(frozen=True)
class CursorImage:
    """A cursor bitmap as premultiplied BGRA with its hotspot."""

    width: int
    height: int
    hotspot_x: int
    hotspot_y: int
    bgra: bytes


@dataclass(frozen=True)
class CursorSnapshot:
    """Cursor position in desktop pixels plus its image (or ``None`` ring)."""

    x: int
    y: int
    image: CursorImage | None


class CursorProvider(Protocol):
    def snapshot(self) -> CursorSnapshot | None: ...


def enable_dpi_awareness() -> None:
    """Make Win32 capture/input APIs use physical pixels (best effort)."""
    global _DPI_SET
    if _DPI_SET or platform.system() != "Windows":
        return
    _DPI_SET = True
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):  # pragma: no cover - old Windows
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            LOGGER.debug("could not enable DPI awareness", exc_info=True)


def is_secure_desktop_name(name: str | None) -> bool:
    """Return True when the input desktop is not the normal ``Default``."""
    return name is None or name.lower() != "default"


def input_desktop_name() -> str | None:
    """Return the active input desktop name, or None when unavailable."""
    if platform.system() != "Windows":
        return "Default"
    from ctypes import wintypes

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.OpenInputDesktop.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        user32.OpenInputDesktop.restype = wintypes.HANDLE
        user32.GetUserObjectInformationW.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetUserObjectInformationW.restype = wintypes.BOOL
        user32.CloseDesktop.argtypes = [wintypes.HANDLE]
        user32.CloseDesktop.restype = wintypes.BOOL
        handle = user32.OpenInputDesktop(0, False, _DESKTOP_READOBJECTS)
        if not handle:
            return None
        try:
            buffer = ctypes.create_unicode_buffer(256)
            needed = wintypes.DWORD()
            ok = user32.GetUserObjectInformationW(
                handle,
                _UOI_NAME,
                buffer,
                ctypes.sizeof(buffer),
                ctypes.byref(needed),
            )
            return buffer.value if ok else None
        finally:
            user32.CloseDesktop(handle)
    except Exception:
        LOGGER.debug("input desktop query failed", exc_info=True)
        return None


def is_secure_desktop() -> bool:
    """True on the lock screen / UAC secure desktop (capture must fail)."""
    if platform.system() != "Windows":
        return False
    return is_secure_desktop_name(input_desktop_name())


def _premultiplied_pixel(
    buffer: bytearray,
    index: int,
    blue: int,
    green: int,
    red: int,
    alpha: int,
) -> None:
    inverse = 255 - alpha
    buffer[index] = min(255, blue + (buffer[index] * inverse + 127) // 255)
    buffer[index + 1] = min(255, green + (buffer[index + 1] * inverse + 127) // 255)
    buffer[index + 2] = min(255, red + (buffer[index + 2] * inverse + 127) // 255)
    buffer[index + 3] = 255


def composite_image(
    buffer: bytearray,
    width: int,
    height: int,
    image: CursorImage,
    left: int,
    top: int,
) -> bool:
    """Composite a premultiplied BGRA cursor image at buffer ``(left, top)``."""
    source = image.bgra
    drew = False
    x_start = max(0, left)
    x_end = min(width, left + image.width)
    y_start = max(0, top)
    y_end = min(height, top + image.height)
    for y in range(y_start, y_end):
        source_row = (y - top) * image.width * 4
        target_row = y * width * 4
        for x in range(x_start, x_end):
            source_index = source_row + (x - left) * 4
            alpha = source[source_index + 3]
            if alpha == 0:
                continue
            _premultiplied_pixel(
                buffer,
                target_row + x * 4,
                source[source_index],
                source[source_index + 1],
                source[source_index + 2],
                alpha,
            )
            drew = True
    return drew


def composite_ring(buffer: bytearray, width: int, height: int, x: int, y: int) -> bool:
    """Draw a high-contrast fallback ring centred on ``(x, y)``."""
    drew = False
    reach = FALLBACK_RADIUS + 1
    for offset_y in range(-reach, reach + 1):
        for offset_x in range(-reach, reach + 1):
            target_x = x + offset_x
            target_y = y + offset_y
            if not (0 <= target_x < width and 0 <= target_y < height):
                continue
            distance = offset_x * offset_x + offset_y * offset_y
            if 25 <= distance <= 49:
                color = (255, 255, 255)
            elif 16 <= distance < 25 or 49 < distance <= 64:
                color = (16, 16, 20)
            else:
                continue
            index = (target_y * width + target_x) * 4
            buffer[index : index + 4] = bytes((*color, 255))
            drew = True
    return drew


def composite_cursor(
    buffer: bytearray,
    width: int,
    height: int,
    cursor: CursorSnapshot,
    *,
    origin_x: int = 0,
    origin_y: int = 0,
) -> bool:
    """Composite ``cursor`` into a monitor capture whose origin is given."""
    if cursor.image is None:
        return composite_ring(
            buffer, width, height, cursor.x - origin_x, cursor.y - origin_y
        )
    left = cursor.x - cursor.image.hotspot_x - origin_x
    top = cursor.y - cursor.image.hotspot_y - origin_y
    return composite_image(buffer, width, height, cursor.image, left, top)


def _crop_cursor(
    pixels: bytes, size: int, margin: int, hotspot_x: int, hotspot_y: int
) -> CursorImage | None:
    min_x = size
    min_y = size
    max_x = -1
    max_y = -1
    for y in range(size):
        row = y * size * 4
        for x in range(size):
            if pixels[row + x * 4 + 3]:
                min_x = min(min_x, x)
                max_x = max(max_x, x)
                min_y = min(min_y, y)
                max_y = max(max_y, y)
    if max_x < 0:
        return None
    width = max_x - min_x + 1
    height = max_y - min_y + 1
    rows = []
    for y in range(min_y, max_y + 1):
        start = (y * size + min_x) * 4
        rows.append(pixels[start : start + width * 4])
    return CursorImage(
        width=width,
        height=height,
        hotspot_x=margin + hotspot_x - min_x,
        hotspot_y=margin + hotspot_y - min_y,
        bgra=b"".join(rows),
    )


class WindowsCursorProvider:
    """Read the live cursor with Win32 and draw it into a small DIB."""

    _SIZE = 128
    _MARGIN = 32

    def snapshot(self) -> CursorSnapshot | None:
        if platform.system() != "Windows":
            return None

        try:
            user32, gdi32, structs = self._bind()
            info = structs["CURSORINFO"]()
            info.cbSize = ctypes.sizeof(info)
            if not user32.GetCursorInfo(ctypes.byref(info)):
                return None
            if not (info.flags & 0x0001) or not info.hCursor:
                return None
            x = int(info.ptScreenPos.x)
            y = int(info.ptScreenPos.y)
            icon_info = structs["ICONINFO"]()
            if not user32.GetIconInfo(info.hCursor, ctypes.byref(icon_info)):
                return CursorSnapshot(x, y, None)
            try:
                hotspot_x = int(icon_info.xHotspot)
                hotspot_y = int(icon_info.yHotspot)
                pixels = self._draw(user32, gdi32, structs, info.hCursor)
            finally:
                for handle in (icon_info.hbmColor, icon_info.hbmMask):
                    if handle:
                        gdi32.DeleteObject(handle)
            if pixels is None:
                return CursorSnapshot(x, y, None)
            image = _crop_cursor(pixels, self._SIZE, self._MARGIN, hotspot_x, hotspot_y)
            return CursorSnapshot(x, y, image)
        except Exception:
            LOGGER.debug("cursor snapshot failed", exc_info=True)
            return None

    def _bind(self) -> tuple[Any, Any, dict[str, Any]]:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

        class _Point(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        class _CursorInfo(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("hCursor", wintypes.HANDLE),
                ("ptScreenPos", _Point),
            ]

        class _IconInfo(ctypes.Structure):
            _fields_ = [
                ("fIcon", wintypes.BOOL),
                ("xHotspot", wintypes.DWORD),
                ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HANDLE),
                ("hbmColor", wintypes.HANDLE),
            ]

        class _BitmapInfoHeader(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class _BitmapInfo(ctypes.Structure):
            _fields_ = [
                ("bmiHeader", _BitmapInfoHeader),
                ("bmiColors", wintypes.DWORD * 3),
            ]

        user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CursorInfo)]
        user32.GetCursorInfo.restype = wintypes.BOOL
        user32.GetIconInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_IconInfo),
        ]
        user32.GetIconInfo.restype = wintypes.BOOL
        user32.DrawIconEx.argtypes = [
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HICON,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.HBRUSH,
            wintypes.UINT,
        ]
        user32.DrawIconEx.restype = wintypes.BOOL
        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC,
            ctypes.POINTER(_BitmapInfo),
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.HANDLE,
            wintypes.DWORD,
        ]
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL
        gdi32.DeleteDC.argtypes = [wintypes.HDC]
        gdi32.DeleteDC.restype = wintypes.BOOL
        return (
            user32,
            gdi32,
            {
                "CURSORINFO": _CursorInfo,
                "ICONINFO": _IconInfo,
                "BITMAPINFO": _BitmapInfo,
                "BITMAPINFOHEADER": _BitmapInfoHeader,
            },
        )

    def _draw(
        self, user32: Any, gdi32: Any, structs: dict[str, Any], icon: Any
    ) -> bytes | None:
        size = self._SIZE
        bmi = structs["BITMAPINFO"]()
        bmi.bmiHeader.biSize = ctypes.sizeof(structs["BITMAPINFOHEADER"])
        bmi.bmiHeader.biWidth = size
        bmi.bmiHeader.biHeight = -size
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bits = ctypes.c_void_p()
        hdc = gdi32.CreateCompatibleDC(None)
        if not hdc:
            return None
        try:
            bitmap = gdi32.CreateDIBSection(
                hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0
            )
            if not bitmap or not bits.value:
                return None
            try:
                old = gdi32.SelectObject(hdc, bitmap)
                try:
                    drawn = user32.DrawIconEx(
                        hdc, self._MARGIN, self._MARGIN, icon, 0, 0, 0, None, 3
                    )
                finally:
                    gdi32.SelectObject(hdc, old)
                if not drawn:
                    return None
                return ctypes.string_at(bits.value, size * size * 4)
            finally:
                gdi32.DeleteObject(bitmap)
        finally:
            gdi32.DeleteDC(hdc)
