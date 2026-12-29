"""Windows desktop state detection for the secure-desktop helper.

Reused and refined from ``06cbcfb~1``: adds an explicit ``UAC`` kind for
``consent.exe`` while still treating every non-``Default`` input desktop as
secure.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from dataclasses import dataclass
from enum import Enum

LOGGER = logging.getLogger("pocketdesk.desktop")

_DESKTOP_READOBJECTS = 0x0001
_UOI_NAME = 2
_WTS_USERNAME = 5
_TH32CS_SNAPPROCESS = 0x00000002


class DesktopKind(str, Enum):
    """State of the Windows desktop that receives input right now."""

    ACTIVE = "active"
    LOCKED = "locked"
    SIGN_IN = "sign_in"
    UAC = "uac"
    SECURE = "secure"
    NONE = "none"


@dataclass(frozen=True)
class DesktopState:
    """Desktop state reported by the session worker."""

    kind: DesktopKind = DesktopKind.ACTIVE
    name: str = "Default"
    session_id: int | None = None

    @property
    def is_secure(self) -> bool:
        return self.kind not in (DesktopKind.ACTIVE, DesktopKind.NONE)

    @property
    def usable(self) -> bool:
        return self.kind is not DesktopKind.NONE

    def as_payload(self) -> dict[str, object]:
        return {
            "kind": self.kind.value,
            "name": self.name,
            "session_id": self.session_id,
        }


def desktop_kind_from_name(
    name: str | None,
    *,
    signed_in: bool = True,
    consent_running: bool = False,
) -> DesktopKind:
    """Map an input desktop name to a desktop state.

    ``Default`` is the unlocked user desktop. Any non-``Default`` desktop is
    treated as secure; ``consent_running`` refines it to ``UAC`` and
    ``Winlogon`` maps to ``LOCKED`` (signed in) or ``SIGN_IN`` (no user).
    """
    if name is None or name == "":
        return DesktopKind.NONE
    lower = name.lower()
    if lower == "default":
        return DesktopKind.ACTIVE
    if consent_running:
        return DesktopKind.UAC
    if lower == "winlogon":
        return DesktopKind.LOCKED if signed_in else DesktopKind.SIGN_IN
    return DesktopKind.SECURE


def _active_console_session_id() -> int | None:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_active = kernel32.WTSGetActiveConsoleSessionId
    get_active.restype = wintypes.DWORD
    value = int(get_active())
    return None if value == 0xFFFFFFFF else value


def _session_id_for_pid(pid: int) -> int | None:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    to_session = kernel32.ProcessIdToSessionId
    to_session.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    to_session.restype = wintypes.BOOL
    session = wintypes.DWORD()
    if not to_session(wintypes.DWORD(pid), ctypes.byref(session)):
        return None
    return int(session.value)


def _process_session_id() -> int | None:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_pid = kernel32.GetCurrentProcessId
    get_pid.restype = wintypes.DWORD
    return _session_id_for_pid(int(get_pid()))


def _session_user_name(session_id: int) -> str | None:
    from ctypes import wintypes

    wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)
    query = wtsapi32.WTSQuerySessionInformationW
    query.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.DWORD),
    ]
    query.restype = wintypes.BOOL
    buffer = ctypes.c_void_p()
    returned = wintypes.DWORD()
    if not query(
        None,
        wintypes.DWORD(session_id),
        _WTS_USERNAME,
        ctypes.byref(buffer),
        ctypes.byref(returned),
    ):
        return None
    try:
        if not buffer.value or returned.value < 2:
            return ""
        return str(ctypes.wstring_at(buffer.value))
    finally:
        wtsapi32.WTSFreeMemory(buffer)


def _input_desktop_name() -> str | None:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    open_input = user32.OpenInputDesktop
    open_input.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    open_input.restype = wintypes.HANDLE
    get_info = user32.GetUserObjectInformationW
    get_info.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    get_info.restype = wintypes.BOOL
    close_desktop = user32.CloseDesktop
    close_desktop.argtypes = [wintypes.HANDLE]
    close_desktop.restype = wintypes.BOOL
    handle = open_input(0, False, _DESKTOP_READOBJECTS)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(256)
        needed = wintypes.DWORD()
        ok = get_info(
            handle,
            _UOI_NAME,
            buffer,
            ctypes.sizeof(buffer),
            ctypes.byref(needed),
        )
        return str(buffer.value) if ok else None
    finally:
        close_desktop(handle)


def _consent_running(session_id: int) -> bool:
    """Best-effort UI hint: whether ``consent.exe`` runs in ``session_id``."""
    from ctypes import wintypes

    class _ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel32.CreateToolhelp32Snapshot
    create.argtypes = [wintypes.DWORD, wintypes.DWORD]
    create.restype = wintypes.HANDLE
    first = kernel32.Process32FirstW
    first.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    first.restype = wintypes.BOOL
    next_process = kernel32.Process32NextW
    next_process.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    next_process.restype = wintypes.BOOL
    close = kernel32.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL

    snapshot = create(_TH32CS_SNAPPROCESS, 0)
    invalid = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid:
        return False
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        ok = first(snapshot, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == "consent.exe" and (
                _session_id_for_pid(int(entry.th32ProcessID)) == session_id
            ):
                return True
            ok = next_process(snapshot, ctypes.byref(entry))
        return False
    finally:
        close(snapshot)


def detect_desktop_state() -> DesktopState:
    """Return the current desktop state. Non-Windows hosts behave as active."""
    if sys.platform != "win32":
        return DesktopState()
    try:
        active = _active_console_session_id()
        current = _process_session_id()
        if active is None or current is None or active != current:
            return DesktopState(DesktopKind.NONE, "", session_id=current)
        name = _input_desktop_name()
        if name is None or name == "":
            return DesktopState(DesktopKind.NONE, "", session_id=current)
        if name.lower() == "default":
            return DesktopState(DesktopKind.ACTIVE, name, session_id=current)
        signed_in = bool(_session_user_name(active))
        kind = desktop_kind_from_name(
            name, signed_in=signed_in, consent_running=_consent_running(active)
        )
        return DesktopState(kind, name, session_id=current)
    except OSError:
        LOGGER.debug("desktop state query failed", exc_info=True)
        return DesktopState(DesktopKind.NONE, "")
