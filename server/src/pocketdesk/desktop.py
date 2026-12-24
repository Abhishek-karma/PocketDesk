"""Windows desktop state detection for service/agent and secure desktop work."""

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
    SECURE = "secure"
    NONE = "none"


@dataclass(frozen=True)
class DesktopState:
    """Desktop state reported by the interactive agent to the service."""

    kind: DesktopKind = DesktopKind.ACTIVE
    name: str = "Default"

    @property
    def usable(self) -> bool:
        return self.kind is not DesktopKind.NONE

    def as_payload(self) -> dict[str, str]:
        return {"kind": self.kind.value, "name": self.name}

    @classmethod
    def from_payload(cls, payload: object) -> DesktopState:
        """Parse an IPC payload; invalid or missing data means no desktop."""
        if not isinstance(payload, dict):
            return cls(DesktopKind.NONE, "")
        try:
            kind = DesktopKind(str(payload.get("kind")))
        except ValueError:
            return cls(DesktopKind.NONE, "")
        raw_name = payload.get("name")
        name = raw_name if isinstance(raw_name, str) else ""
        return cls(kind, name)


def desktop_kind_from_name(
    name: str | None,
    *,
    signed_in: bool = True,
    consent_running: bool = False,
) -> DesktopKind:
    """Map an input desktop name to a desktop state.

    ``Default`` is the unlocked user desktop. ``Winlogon`` is the lock screen,
    the sign-in screen when no user is signed in, or the UAC secure desktop
    while ``consent.exe`` is showing a prompt. Any other input desktop is
    treated as secure.
    """
    if name is None or name == "":
        return DesktopKind.NONE
    if name.lower() == "default":
        return DesktopKind.ACTIVE
    if consent_running:
        return DesktopKind.SECURE
    if name.lower() == "winlogon":
        return DesktopKind.LOCKED if signed_in else DesktopKind.SIGN_IN
    return DesktopKind.SECURE


def desktop_capabilities_available(state: DesktopState, secure_supported: bool) -> bool:
    """Return whether screen and input are usable for the current desktop.

    An unlocked user desktop always works. Lock, sign-in and UAC secure
    desktops work only when the interactive agent has secure-desktop access
    (it runs as LocalSystem inside the active console session). No desktop
    (no signed-in session or another session) is always unavailable.
    """
    if state.kind is DesktopKind.NONE:
        return False
    if state.kind is DesktopKind.ACTIVE:
        return True
    return bool(secure_supported)


def active_desktop_available() -> bool:
    """Return whether an interactive, unlocked desktop is available."""
    if sys.platform != "win32":
        # Development and tests on non-Windows hosts assume a usable desktop.
        return True
    try:
        user32 = ctypes.windll.user32
        # DESKTOP_READOBJECTS
        desktop = user32.OpenInputDesktop(0, False, _DESKTOP_READOBJECTS)
        if not desktop:
            return False
        user32.CloseDesktop(desktop)
        return bool(user32.GetForegroundWindow() != 0)
    except Exception:  # noqa: BLE001 - best effort on older Windows
        return False


def _active_console_session_id() -> int | None:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_active = kernel32.WTSGetActiveConsoleSessionId
    get_active.restype = wintypes.DWORD
    value = int(get_active())
    if value == 0xFFFFFFFF:
        return None
    return value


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
    """Return whether consent.exe (UAC secure desktop) runs in the session."""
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
    if not snapshot or int(snapshot) == -1:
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
            return DesktopState(DesktopKind.NONE, "")
        name = _input_desktop_name()
        if name is None or name == "":
            return DesktopState(DesktopKind.NONE, "")
        if name.lower() == "default":
            return DesktopState(DesktopKind.ACTIVE, name)
        signed_in = bool(_session_user_name(active))
        kind = desktop_kind_from_name(
            name, signed_in=signed_in, consent_running=_consent_running(active)
        )
        return DesktopState(kind, name)
    except Exception:
        LOGGER.debug("desktop state query failed", exc_info=True)
        return DesktopState(DesktopKind.NONE, "")
