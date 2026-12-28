"""Windows secure-desktop privilege checks and input desktop transitions.

Reused and refined from ``06cbcfb~1`` with explicit Win32 error codes in
diagnostics so real-Windows proof failures are actionable.
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import sys
import threading
from collections.abc import Iterator
from typing import Any, Self

from pocketdesk.desktop import DesktopKind, detect_desktop_state

LOGGER = logging.getLogger("pocketdesk.secure_desktop")

_DESKTOP_READOBJECTS = 0x0001
_DESKTOP_CREATEWINDOW = 0x0002
_DESKTOP_CREATEMENU = 0x0004
_DESKTOP_HOOKCONTROL = 0x0008
_DESKTOP_JOURNALRECORD = 0x0010
_DESKTOP_JOURNALPLAYBACK = 0x0020
_DESKTOP_ENUMERATE = 0x0040
_DESKTOP_WRITEOBJECTS = 0x0080
_DESKTOP_SWITCHDESKTOP = 0x0100
# Full desktop access (0x01FF): real Windows 11 Winlogon testing showed that
# SendInput returns ERROR_ACCESS_DENIED (5) without the full mask + a clean
# input thread separate from mss/GDI + TokenUIAccess.
_SECURE_DESKTOP_ACCESS = (
    _DESKTOP_READOBJECTS
    | _DESKTOP_CREATEWINDOW
    | _DESKTOP_CREATEMENU
    | _DESKTOP_HOOKCONTROL
    | _DESKTOP_JOURNALRECORD
    | _DESKTOP_JOURNALPLAYBACK
    | _DESKTOP_ENUMERATE
    | _DESKTOP_WRITEOBJECTS
    | _DESKTOP_SWITCHDESKTOP
)
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_LOCAL_SYSTEM_SID = "S-1-5-18"

_local = threading.local()


def _session_ids() -> tuple[int | None, int | None]:
    """Return ``(active_console_session, current_process_session)``."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_active = kernel32.WTSGetActiveConsoleSessionId
    get_active.restype = wintypes.DWORD
    raw_active = int(get_active())
    active = None if raw_active == 0xFFFFFFFF else raw_active
    get_pid = kernel32.GetCurrentProcessId
    get_pid.restype = wintypes.DWORD
    to_session = kernel32.ProcessIdToSessionId
    to_session.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    to_session.restype = wintypes.BOOL
    current = wintypes.DWORD()
    ok = to_session(wintypes.DWORD(int(get_pid())), ctypes.byref(current))
    return active, int(current.value) if ok else None


def _process_is_local_system() -> bool:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    get_current = kernel32.GetCurrentProcess
    get_current.restype = wintypes.HANDLE
    open_token = advapi32.OpenProcessToken
    open_token.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    open_token.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not open_token(get_current(), _TOKEN_QUERY, ctypes.byref(token)):
        return False
    try:
        get_info = advapi32.GetTokenInformation
        get_info.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        get_info.restype = wintypes.BOOL
        needed = wintypes.DWORD()
        get_info(token, _TOKEN_USER, None, 0, ctypes.byref(needed))
        if needed.value == 0:
            return False
        buffer = ctypes.create_string_buffer(needed.value)
        if not get_info(token, _TOKEN_USER, buffer, needed.value, ctypes.byref(needed)):
            return False
        sid_pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        convert = advapi32.ConvertSidToStringSidW
        convert.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
        convert.restype = wintypes.BOOL
        sid_text = wintypes.LPWSTR()
        if not convert(sid_pointer, ctypes.byref(sid_text)):
            return False
        try:
            return str(sid_text.value) == _LOCAL_SYSTEM_SID
        finally:
            kernel32.LocalFree(sid_text)
    finally:
        kernel32.CloseHandle(token)


def has_secure_desktop_access() -> bool:
    """Return True when this process runs as LocalSystem in the console session."""
    if sys.platform != "win32":
        return False
    try:
        active, current = _session_ids()
        if active is None or current is None or active != current:
            return False
        return _process_is_local_system()
    except OSError:
        LOGGER.debug("secure desktop privilege check failed", exc_info=True)
        return False


class InputDesktopAttachment:
    """Attach the calling thread to the active input desktop (Windows only).

    Must be used from a dedicated thread that owns no windows or hooks,
    otherwise ``SetThreadDesktop`` fails with ``ERROR_BUSY`` (170).
    """

    def __init__(self) -> None:
        self._handle: Any = None
        self._previous: Any = None
        self._restore: Any = None
        self._close: Any = None

    def __enter__(self) -> Self:
        depth = int(getattr(_local, "depth", 0))
        _local.depth = depth + 1
        if depth == 0 and sys.platform == "win32":
            try:
                self._attach()
            except Exception:
                _local.depth = depth
                raise
        return self

    def __exit__(self, *exc: object) -> None:
        depth = int(getattr(_local, "depth", 1)) - 1
        _local.depth = max(0, depth)
        if depth == 0:
            self._detach()

    def _attach(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_desktop = user32.OpenInputDesktop
        open_desktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        open_desktop.restype = wintypes.HANDLE
        get_thread = kernel32.GetCurrentThreadId
        get_thread.restype = wintypes.DWORD
        get_desktop = user32.GetThreadDesktop
        get_desktop.argtypes = [wintypes.DWORD]
        get_desktop.restype = wintypes.HANDLE
        set_desktop = user32.SetThreadDesktop
        set_desktop.argtypes = [wintypes.HANDLE]
        set_desktop.restype = wintypes.BOOL
        close_desktop = user32.CloseDesktop
        close_desktop.argtypes = [wintypes.HANDLE]
        close_desktop.restype = wintypes.BOOL

        handle = open_desktop(0, False, _SECURE_DESKTOP_ACCESS)
        if not handle:
            err = ctypes.get_last_error()
            raise PermissionError(f"OpenInputDesktop failed (winerror={err})")
        previous = get_desktop(get_thread())
        if not set_desktop(handle):
            err = ctypes.get_last_error()
            close_desktop(handle)
            raise PermissionError(f"SetThreadDesktop failed (winerror={err})")
        self._handle = handle
        self._previous = previous
        self._restore = set_desktop
        self._close = close_desktop

    def _detach(self) -> None:
        handle = self._handle
        if handle is None:
            return
        try:
            if self._previous:
                self._restore(self._previous)
        finally:
            self._close(handle)
            self._handle = None
            self._previous = None
            self._restore = None
            self._close = None


@contextlib.contextmanager
def ensure_desktop_access() -> Iterator[bool]:
    """Attach the calling thread to the active input desktop when non-Default."""
    if sys.platform != "win32":
        yield True
        return
    state = detect_desktop_state()
    if state.kind is DesktopKind.ACTIVE:
        yield True
        return
    if state.kind is DesktopKind.NONE or not has_secure_desktop_access():
        yield False
        return
    attachment = InputDesktopAttachment()
    try:
        attachment.__enter__()
    except OSError:
        LOGGER.warning("could not attach to the secure desktop", exc_info=True)
        yield False
        return
    try:
        yield True
    finally:
        attachment.__exit__(None, None, None)
