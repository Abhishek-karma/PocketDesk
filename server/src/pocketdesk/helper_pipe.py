"""Hardened Windows named-pipe transport for ``PocketDeskHelper``.

Server pipe invariants (docs/adr/0009-secure-desktop-helper.md):
- ``PIPE_REJECT_REMOTE_CLIENTS`` (local machine only, never SMB/network).
- ``max_instances = 1``.
- SDDL DACL: ``SYSTEM`` and ``Administrators`` full access, plus the active
  console user SID read/write only. Never ``Everyone``, ``Users``, or ``NETWORK``.
- Verifies connecting client PID is inside the active console session.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Any

from pocketdesk.helper_protocol import (
    LENGTH_HEADER,
    MAX_IPC_MESSAGE_BYTES,
    PIPE_NAME,
    IpcError,
)

LOGGER = logging.getLogger("pocketdesk.helper_pipe")

_PIPE_ACCESS_DUPLEX = 0x00000003
_FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
_PIPE_TYPE_BYTE = 0x00000000
_PIPE_READMODE_BYTE = 0x00000000
_PIPE_WAIT = 0x00000000
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
_SECURITY_SQOS_PRESENT = 0x00100000
_SECURITY_IDENTIFICATION = 0x00010000
_ERROR_PIPE_CONNECTED = 535
_ERROR_BROKEN_PIPE = 109
_ERROR_NO_DATA = 232
_ERROR_PIPE_BUSY = 231
_ERROR_ACCESS_DENIED = 5
_TRUSTED_PIPE_OWNER_SIDS = frozenset({"S-1-5-18", "S-1-5-32-544"})
_WTS_USERNAME = 5
_WTS_DOMAINNAME = 7


def build_pipe_sddl(console_user_sid: str | None) -> str:
    """Build a least-privilege SDDL protecting the helper named pipe."""
    parts = [
        "D:P",
        "(A;;GA;;;SY)",  # LocalSystem full access
        "(A;;GA;;;BA)",  # Built-in Administrators full access
    ]
    if console_user_sid and console_user_sid.startswith("S-1-"):
        parts.append(f"(A;;GRGW;;;{console_user_sid})")
    # Allow Medium-integrity tray process while blocking Low-integrity callers.
    parts.append("S:(ML;;NW;;;ME)")
    return "".join(parts)


def active_console_user_sid(session_id: int) -> str | None:
    """Look up the SID of the interactive user signed into ``session_id``."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    wtsapi32.WTSQuerySessionInformationW.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.DWORD),
    ]
    wtsapi32.WTSQuerySessionInformationW.restype = wintypes.BOOL
    wtsapi32.WTSFreeMemory.argtypes = [ctypes.c_void_p]

    def _query(info_class: int) -> str:
        buf = ctypes.c_void_p()
        returned = wintypes.DWORD()
        if not wtsapi32.WTSQuerySessionInformationW(
            None,
            wintypes.DWORD(session_id),
            info_class,
            ctypes.byref(buf),
            ctypes.byref(returned),
        ):
            return ""
        try:
            if not buf.value or returned.value < 2:
                return ""
            return str(ctypes.wstring_at(buf.value))
        finally:
            wtsapi32.WTSFreeMemory(buf)

    user = _query(_WTS_USERNAME)
    if not user:
        return None
    domain = _query(_WTS_DOMAINNAME)
    account = f"{domain}\\{user}" if domain else user

    sid_size = wintypes.DWORD(0)
    dom_size = wintypes.DWORD(0)
    sid_use = wintypes.DWORD(0)
    advapi32.LookupAccountNameW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.LookupAccountNameW.restype = wintypes.BOOL
    advapi32.LookupAccountNameW(
        None,
        account,
        None,
        ctypes.byref(sid_size),
        None,
        ctypes.byref(dom_size),
        ctypes.byref(sid_use),
    )
    if sid_size.value == 0:
        return None
    sid_buf = ctypes.create_string_buffer(sid_size.value)
    dom_buf = ctypes.create_unicode_buffer(max(1, dom_size.value))
    if not advapi32.LookupAccountNameW(
        None,
        account,
        sid_buf,
        ctypes.byref(sid_size),
        dom_buf,
        ctypes.byref(dom_size),
        ctypes.byref(sid_use),
    ):
        return None

    advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    sid_text = wintypes.LPWSTR()
    if not advapi32.ConvertSidToStringSidW(sid_buf, ctypes.byref(sid_text)):
        return None
    try:
        return str(sid_text.value)
    finally:
        kernel32.LocalFree(sid_text)


def read_pipe_frame(handle: Any) -> bytes:
    """Read one length-prefixed frame from a Windows pipe handle."""
    header = _read_exact(handle, LENGTH_HEADER.size)
    (length,) = LENGTH_HEADER.unpack(header)
    if length == 0 or length > MAX_IPC_MESSAGE_BYTES:
        raise IpcError(f"invalid IPC frame length: {length}")
    return _read_exact(handle, length)


def write_pipe_frame(handle: Any, frame: bytes) -> None:
    """Write a complete frame to a Windows pipe handle."""
    import win32file  # type: ignore[import-untyped]

    view = memoryview(frame)
    written = 0
    while written < len(frame):
        _err, count = win32file.WriteFile(handle, view[written:])
        if count <= 0:
            raise OSError(_ERROR_BROKEN_PIPE, "pipe write failed")
        written += int(count)


def _read_exact(handle: Any, count: int) -> bytes:
    import win32file

    chunks: list[bytes] = []
    remaining = count
    while remaining > 0:
        _err, data = win32file.ReadFile(handle, remaining)
        if not data:
            raise OSError(_ERROR_BROKEN_PIPE, "pipe closed")
        chunks.append(bytes(data))
        remaining -= len(data)
    return b"".join(chunks)


def verify_client_session(handle: Any, expected_session_id: int) -> bool:
    """Verify the connected pipe client PID runs in ``expected_session_id``."""
    if sys.platform != "win32":
        return True
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetNamedPipeClientProcessId.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.GetNamedPipeClientProcessId.restype = wintypes.BOOL
    kernel32.ProcessIdToSessionId.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.ProcessIdToSessionId.restype = wintypes.BOOL
    pid = wintypes.DWORD()
    if not kernel32.GetNamedPipeClientProcessId(int(handle), ctypes.byref(pid)):
        return False
    session = wintypes.DWORD()
    if not kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)):
        return False
    return int(session.value) == expected_session_id


def create_server_pipe(
    console_user_sid: str | None,
    pipe_name: str = PIPE_NAME,
) -> Any:
    """Create one local-only, ACL-protected named-pipe server instance.

    Returns the ``PyHANDLE`` itself (converting to ``int`` drops the reference
    and immediately closes the pipe on Windows).
    """
    import win32pipe  # type: ignore[import-untyped]
    import win32security  # type: ignore[import-untyped]

    sddl = build_pipe_sddl(console_user_sid)
    sd = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        sddl, win32security.SDDL_REVISION_1
    )
    sa = win32security.SECURITY_ATTRIBUTES()
    sa.SECURITY_DESCRIPTOR = sd
    sa.bInheritHandle = False
    return win32pipe.CreateNamedPipe(
        pipe_name,
        _PIPE_ACCESS_DUPLEX | _FILE_FLAG_FIRST_PIPE_INSTANCE,
        _PIPE_TYPE_BYTE
        | _PIPE_READMODE_BYTE
        | _PIPE_WAIT
        | _PIPE_REJECT_REMOTE_CLIENTS,
        1,  # max_instances: single tray server connection
        65536,
        65536,
        0,
        sa,
    )


def _pipe_owner_sid(handle: Any) -> str:
    """Return the kernel owner SID string of a named-pipe handle."""
    import win32security

    sd = win32security.GetSecurityInfo(
        handle,
        win32security.SE_KERNEL_OBJECT,
        win32security.OWNER_SECURITY_INFORMATION,
    )
    owner = sd.GetSecurityDescriptorOwner()
    if owner is None:
        return ""
    return str(win32security.ConvertSidToStringSid(owner) or "")


def verify_server_is_system(handle: Any) -> bool:
    """Verify the connected named-pipe server runs as LocalSystem/Admins.

    A normal-user client cannot ``OpenProcess`` a ``LocalSystem`` worker
    (``ERROR_ACCESS_DENIED``), so on access-denied we fall back to verifying
    the pipe object's kernel owner SID is ``SYSTEM`` or ``Administrators``
    (which an unprivileged process cannot assign).
    """
    if sys.platform != "win32":
        return True
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32.GetNamedPipeServerProcessId.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.GetNamedPipeServerProcessId.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

    pid = wintypes.DWORD()
    if not kernel32.GetNamedPipeServerProcessId(int(handle), ctypes.byref(pid)):
        return False
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TokenUser = 1
    proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not proc:
        if ctypes.get_last_error() == _ERROR_ACCESS_DENIED:
            try:
                return _pipe_owner_sid(handle) in _TRUSTED_PIPE_OWNER_SIDS
            except Exception:  # noqa: BLE001 - fail closed
                return False
        return False
    try:
        tok = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(proc, TOKEN_QUERY, ctypes.byref(tok)):
            return False
        try:
            needed = wintypes.DWORD(0)
            advapi32.GetTokenInformation(tok, TokenUser, None, 0, ctypes.byref(needed))
            if needed.value == 0:
                return False
            buf = ctypes.create_string_buffer(needed.value)
            if not advapi32.GetTokenInformation(
                tok, TokenUser, buf, needed, ctypes.byref(needed)
            ):
                return False

            class _SID_AND_ATTRIBUTES(ctypes.Structure):
                _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

            sid_ptr = _SID_AND_ATTRIBUTES.from_buffer(buf).Sid
            str_ptr = wintypes.LPWSTR()
            if not advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(str_ptr)):
                return False
            try:
                return str(str_ptr.value or "") == "S-1-5-18"
            finally:
                kernel32.LocalFree(ctypes.cast(str_ptr, ctypes.c_void_p))
        finally:
            kernel32.CloseHandle(tok)
    finally:
        kernel32.CloseHandle(proc)


def wait_for_client(handle: Any) -> bool:
    """Block until a client connects to ``handle``."""
    import pywintypes  # type: ignore[import-untyped]
    import win32pipe

    try:
        win32pipe.ConnectNamedPipe(handle, None)
        return True
    except pywintypes.error as exc:
        if exc.winerror == _ERROR_PIPE_CONNECTED:
            return True
        LOGGER.debug("ConnectNamedPipe failed: winerror=%s", exc.winerror)
        return False


def open_client_pipe(pipe_name: str = PIPE_NAME, timeout_ms: int = 500) -> Any:
    """Open the local helper named pipe and verify the server is LocalSystem."""
    import pywintypes
    import win32file
    import win32pipe

    try:
        win32pipe.WaitNamedPipe(pipe_name, timeout_ms)
    except pywintypes.error:
        pass
    handle = win32file.CreateFile(
        pipe_name,
        win32file.GENERIC_READ | win32file.GENERIC_WRITE,
        0,
        None,
        win32file.OPEN_EXISTING,
        _SECURITY_SQOS_PRESENT | _SECURITY_IDENTIFICATION,
        None,
    )
    if not verify_server_is_system(handle):
        close_pipe(handle)
        raise PermissionError("refusing helper pipe not owned by LocalSystem")
    return handle


def close_pipe(handle: Any, *, disconnect: bool = False) -> None:
    """Disconnect (server) and close a Windows pipe handle safely."""
    import win32file
    import win32pipe

    if disconnect:
        try:
            win32pipe.DisconnectNamedPipe(handle)
        except Exception:
            LOGGER.debug("DisconnectNamedPipe failed", exc_info=True)
    try:
        win32file.CloseHandle(handle)
    except Exception:
        LOGGER.debug("CloseHandle failed", exc_info=True)


def is_pipe_busy_error(exc: BaseException) -> bool:
    return getattr(exc, "winerror", None) == _ERROR_PIPE_BUSY


def is_pipe_closed_error(exc: BaseException) -> bool:
    winerror = getattr(exc, "winerror", None)
    return winerror in (_ERROR_BROKEN_PIPE, _ERROR_NO_DATA)
