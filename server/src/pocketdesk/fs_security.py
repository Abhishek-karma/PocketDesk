"""Restrict secret files to the current user (SECURITY.md §2, §3, §10)."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

LOGGER = logging.getLogger("pocketdesk.fs_security")


def _windows_token_sid() -> str:
    """Return the current process user SID string without trusting env vars."""
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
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

    TOKEN_QUERY = 0x0008
    TokenUser = 1

    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)
    ):
        return ""
    try:
        needed = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, TokenUser, None, 0, ctypes.byref(needed))
        if needed.value == 0:
            return ""
        buf = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(
            token, TokenUser, buf, needed, ctypes.byref(needed)
        ):
            return ""

        class _SID_AND_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

        sid_ptr = _SID_AND_ATTRIBUTES.from_buffer(buf).Sid
        str_ptr = wintypes.LPWSTR()
        if not advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(str_ptr)):
            return ""
        try:
            return str(str_ptr.value or "")
        finally:
            kernel32.LocalFree(ctypes.cast(str_ptr, ctypes.c_void_p))
    finally:
        kernel32.CloseHandle(token)


def _windows_principal() -> str:
    if os.name == "nt":
        try:
            sid = _windows_token_sid()
            if sid:
                return f"*{sid}"
        except (OSError, AttributeError):
            pass
    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or ""
    if user and domain:
        return f"{domain}\\{user}"
    return user


def _icacls_executable() -> str:
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = os.path.join(system_root, "System32", "icacls.exe")
    return candidate if os.path.isfile(candidate) else "icacls"


def _restrict_windows(path: Path) -> None:
    principal = _windows_principal()
    if not principal:
        LOGGER.warning("could not determine the current user to restrict %s", path.name)
        return
    grant = f"{principal}:(OI)(CI)F" if path.is_dir() else f"{principal}:(F)"
    result = subprocess.run(
        [
            _icacls_executable(),
            str(path),
            "/inheritance:r",
            "/grant:r",
            grant,
        ],
        capture_output=True,
        text=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        LOGGER.warning("icacls failed for %s (code %d)", path.name, result.returncode)


def restrict_file(path: Path) -> None:
    """Apply owner-only permissions: ``0600`` on POSIX, an owner ACL on Windows."""
    try:
        if os.name == "posix":
            path.chmod(0o600)
        elif os.name == "nt":
            _restrict_windows(path)
    except OSError:
        LOGGER.warning("could not restrict permissions on %s", path.name)
