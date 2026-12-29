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

_EXCLUDE_FORMAT_NAMES = (
    "ExcludeClipboardContentFromMonitorProcessing",
    "Clipboard Viewer Ignore",
)
_HISTORY_FORMAT_NAME = "CanIncludeInClipboardHistory"
_CLOUD_FORMAT_NAME = "CanUploadToCloudClipboard"


def encode_utf16le_z(text: str) -> bytes:
    """Encode Unicode text as NUL-terminated UTF-16LE bytes for Win32."""
    return text.encode("utf-16-le") + b"\x00\x00"


def decode_utf16le_z(raw: bytes) -> str:
    """Decode NUL-terminated UTF-16LE clipboard bytes safely."""
    text = raw.decode("utf-16-le", errors="replace")
    nul_index = text.find("\x00")
    return text if nul_index == -1 else text[:nul_index]


def is_excluded_clipboard(
    *,
    excluded_flag: bool = False,
    history_allowed: int | None = None,
    cloud_allowed: int | None = None,
) -> bool:
    """Return True when clipboard metadata forbids monitoring or syncing."""
    if excluded_flag:
        return True
    if history_allowed is not None and history_allowed == 0:
        return True
    return cloud_allowed is not None and cloud_allowed == 0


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
        self._format_ids: dict[str, int] = {}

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
        user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
        user32.RegisterClipboardFormatW.restype = wintypes.UINT
        user32.GetClipboardSequenceNumber.argtypes = []
        user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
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

    def _format_id(self, user32: Any, name: str) -> int:
        cached = self._format_ids.get(name)
        if cached is not None:
            return cached
        fmt = int(user32.RegisterClipboardFormatW(name))
        if fmt:
            self._format_ids[name] = fmt
        return fmt

    @staticmethod
    def _read_dword(user32: Any, kernel32: Any, fmt: int) -> int | None:
        if not fmt or not user32.IsClipboardFormatAvailable(fmt):
            return None
        handle = user32.GetClipboardData(fmt)
        if not handle:
            return None
        size = int(kernel32.GlobalSize(handle))
        if size < 4:
            return None
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            raw = ctypes.string_at(pointer, 4)
            return int.from_bytes(raw, "little", signed=False)
        finally:
            kernel32.GlobalUnlock(handle)

    @staticmethod
    def _open(user32: Any) -> None:
        for attempt in range(_RETRY_ATTEMPTS):
            if user32.OpenClipboard(None):
                return
            if attempt + 1 < _RETRY_ATTEMPTS:
                time.sleep(_RETRY_DELAY_S)
        raise OSError("clipboard is currently busy")

    def sequence_number(self) -> int:
        """Return the Windows clipboard change counter without opening it."""
        user32, _ = self._handles()
        return int(user32.GetClipboardSequenceNumber())

    def is_sensitive(self) -> bool:
        """Return True if clipboard formats mark the content excluded/sensitive."""
        user32, kernel32 = self._handles()
        excluded = any(
            fmt and bool(user32.IsClipboardFormatAvailable(fmt))
            for fmt in (self._format_id(user32, n) for n in _EXCLUDE_FORMAT_NAMES)
        )
        if excluded:
            return True
        history_fmt = self._format_id(user32, _HISTORY_FORMAT_NAME)
        cloud_fmt = self._format_id(user32, _CLOUD_FORMAT_NAME)
        has_history = bool(
            history_fmt and user32.IsClipboardFormatAvailable(history_fmt)
        )
        has_cloud = bool(cloud_fmt and user32.IsClipboardFormatAvailable(cloud_fmt))
        if not has_history and not has_cloud:
            return False
        self._open(user32)
        try:
            history_val = (
                self._read_dword(user32, kernel32, history_fmt) if has_history else None
            )
            cloud_val = (
                self._read_dword(user32, kernel32, cloud_fmt) if has_cloud else None
            )
            return is_excluded_clipboard(
                excluded_flag=False,
                history_allowed=history_val,
                cloud_allowed=cloud_val,
            )
        finally:
            user32.CloseClipboard()

    def get_text_if_allowed(self) -> tuple[str, bool]:
        """Atomically check sensitivity flags and read text under one lock.

        Returns ``(text, skipped_sensitive)``.
        """
        user32, kernel32 = self._handles()
        self._open(user32)
        try:
            excluded = any(
                fmt and bool(user32.IsClipboardFormatAvailable(fmt))
                for fmt in (self._format_id(user32, n) for n in _EXCLUDE_FORMAT_NAMES)
            )
            if excluded:
                return "", True
            history_fmt = self._format_id(user32, _HISTORY_FORMAT_NAME)
            cloud_fmt = self._format_id(user32, _CLOUD_FORMAT_NAME)
            history_val = self._read_dword(user32, kernel32, history_fmt)
            cloud_val = self._read_dword(user32, kernel32, cloud_fmt)
            if is_excluded_clipboard(
                excluded_flag=False,
                history_allowed=history_val,
                cloud_allowed=cloud_val,
            ):
                return "", True
            return self._read_unicode_locked(user32, kernel32), False
        finally:
            user32.CloseClipboard()

    @staticmethod
    def _read_unicode_locked(user32: Any, kernel32: Any) -> str:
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

    def get_text(self) -> str:
        user32, kernel32 = self._handles()
        self._open(user32)
        try:
            return self._read_unicode_locked(user32, kernel32)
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
