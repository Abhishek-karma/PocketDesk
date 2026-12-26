"""Windows Unicode clipboard backend using private ctypes WinDLL handles.

Never logs clipboard contents. Uses dedicated WinDLL instances so pynput's
shared ctypes prototypes are never mutated (same rule as QA-001).
"""

from __future__ import annotations

import ctypes
import time
from typing import Any

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_RETRY_ATTEMPTS = 5
_RETRY_DELAY_S = 0.02


def encode_utf16le_z(text: str) -> bytes:
    """Encode Unicode text as NUL-terminated UTF-16LE bytes for Win32."""
    return text.encode("utf-16-le") + b"\x00\x00"


def decode_utf16le_z(raw: bytes) -> str:
    """Decode NUL-terminated UTF-16LE clipboard bytes safely."""
    text = raw.decode("utf-16-le", errors="replace")
    nul_index = text.find("\x00")
    return text if nul_index == -1 else text[:nul_index]


class WindowsClipboard:
    """Read and write plain Unicode text on the Windows clipboard."""

    def __init__(
        self,
        *,
        user32: Any | None = None,
        kernel32: Any | None = None,
    ) -> None:
        self._user32 = user32
        self._kernel32 = kernel32

    def _handles(self) -> tuple[Any, Any]:
        if self._user32 is not None and self._kernel32 is not None:
            return self._user32, self._kernel32
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = wintypes.BOOL
        user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
        user32.GetClipboardData.argtypes = [wintypes.UINT]
        user32.GetClipboardData.restype = wintypes.HANDLE
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        user32.SetClipboardData.restype = wintypes.HANDLE

        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = wintypes.LPVOID
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalSize.restype = ctypes.c_size_t
        kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalFree.restype = wintypes.HGLOBAL

        self._user32 = user32
        self._kernel32 = kernel32
        return user32, kernel32

    @staticmethod
    def _open(user32: Any) -> None:
        for attempt in range(_RETRY_ATTEMPTS):
            if user32.OpenClipboard(None):
                return
            if attempt + 1 < _RETRY_ATTEMPTS:
                time.sleep(_RETRY_DELAY_S)
        raise OSError("clipboard is currently busy")

    def get_text(self) -> str:
        user32, kernel32 = self._handles()
        self._open(user32)
        try:
            if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                return ""
            handle = user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return ""
            size = int(kernel32.GlobalSize(handle))
            if size <= 0:
                return ""
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise OSError("failed to lock clipboard memory")
            try:
                raw = ctypes.string_at(pointer, size)
            finally:
                kernel32.GlobalUnlock(handle)
            return decode_utf16le_z(raw)
        finally:
            user32.CloseClipboard()

    def set_text(self, text: str) -> None:
        user32, kernel32 = self._handles()
        encoded = encode_utf16le_z(text)
        handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(encoded))
        if not handle:
            raise OSError("failed to allocate clipboard memory")
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            raise OSError("failed to lock allocated clipboard memory")
        try:
            ctypes.memmove(pointer, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(handle)

        try:
            self._open(user32)
        except Exception:
            kernel32.GlobalFree(handle)
            raise
        try:
            if not user32.EmptyClipboard():
                kernel32.GlobalFree(handle)
                raise OSError("failed to clear clipboard")
            if not user32.SetClipboardData(_CF_UNICODETEXT, handle):
                kernel32.GlobalFree(handle)
                raise OSError("failed to set clipboard data")
            # Ownership of handle transfers to Windows on SetClipboardData success.
        finally:
            user32.CloseClipboard()
