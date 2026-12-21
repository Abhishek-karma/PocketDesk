"""Windows cursor compositing and secure-desktop detection for screen capture."""

from __future__ import annotations

import ctypes
import logging
import platform
from typing import Any, Protocol

from pocketdesk.screen.cursor_render import (
    FALLBACK_RADIUS,
    _crop_cursor,
    _premultiplied_pixel,
    composite_cursor,
    composite_image,
    composite_ring,
)
from pocketdesk.screen.cursor_types import CursorImage, CursorSnapshot

LOGGER = logging.getLogger("pocketdesk.screen.cursor")

_DESKTOP_READOBJECTS = 0x0001
_UOI_NAME = 2
_DPI_SET = False

__all__ = [
    "FALLBACK_RADIUS",
    "_DPI_SET",
    "CursorImage",
    "CursorProvider",
    "CursorSnapshot",
    "WindowsCursorProvider",
    "_crop_cursor",
    "_premultiplied_pixel",
    "composite_cursor",
    "composite_image",
    "composite_ring",
    "enable_dpi_awareness",
    "input_desktop_name",
    "is_secure_desktop",
    "is_secure_desktop_name",
]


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
