"""Validated protected directory helpers for SYSTEM/Admin-only state.

Rejects symlinks, junctions, reparse points, and existing directories owned by
unexpected principals. Disables ACL inheritance so normal users cannot read
private keys or modify anything inside the directory.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
ALLOWED_WINDOWS_OWNER_SIDS = frozenset({"S-1-5-18", "S-1-5-32-544"})
# Protected DACL: owner/group SYSTEM, Full Control for SYSTEM and Administrators only.
SYSTEM_ADMIN_SDDL = "O:SYG:SYD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"


class SecureDirError(RuntimeError):
    """Raised when a protected directory fails safety or ownership checks."""


def is_reparse_point(path: Path) -> bool:
    """Return True if ``path`` is a symlink, junction, or reparse point."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def _check_no_links_in_path(path: Path) -> None:
    for candidate in (path, *path.parents):
        if is_reparse_point(candidate):
            raise SecureDirError(f"refusing symlink/junction at {candidate}")


def _windows_owner_sid(path: Path) -> str:
    import win32security  # type: ignore[import-untyped]

    sd = win32security.GetFileSecurity(
        str(path), win32security.OWNER_SECURITY_INFORMATION
    )
    owner = sd.GetSecurityDescriptorOwner()
    return str(win32security.ConvertSidToStringSid(owner))


def _icacls_executable() -> str:
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = os.path.join(system_root, "System32", "icacls.exe")
    return candidate if os.path.isfile(candidate) else "icacls"


def _apply_windows_protected_acl(path: Path) -> None:
    result = subprocess.run(
        [
            _icacls_executable(),
            str(path),
            "/inheritance:r",
            "/grant:r",
            "*S-1-5-18:(OI)(CI)F",
            "*S-1-5-32-544:(OI)(CI)F",
        ],
        capture_output=True,
        text=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        raise SecureDirError(
            f"icacls failed for {path.name} (code {result.returncode})"
        )


def verify_secure_dir(path: Path) -> None:
    """Verify an existing directory is not a link/junction and has a valid owner."""
    _check_no_links_in_path(path)
    if not path.exists():
        raise SecureDirError(f"protected directory does not exist: {path}")
    if not path.is_dir():
        raise SecureDirError(f"expected a directory at {path}")
    if sys.platform == "win32":
        owner_sid = _windows_owner_sid(path)
        if owner_sid not in ALLOWED_WINDOWS_OWNER_SIDS:
            raise SecureDirError(
                f"unexpected owner SID {owner_sid} on {path}; refusing to use it"
            )
    else:
        st = os.lstat(path)
        if st.st_uid not in (0, os.geteuid()):
            raise SecureDirError(f"unexpected owner uid {st.st_uid} on {path}")


def ensure_secure_dir(path: Path) -> Path:
    """Create or verify a protected SYSTEM/Admin-only directory.

    Rejects an existing symlink, junction, reparse point, file, or directory
    owned by an unexpected principal. Never modifies an untrusted folder.
    """
    _check_no_links_in_path(path)
    if path.exists():
        verify_secure_dir(path)
    else:
        path.mkdir(parents=True, exist_ok=False)
        if sys.platform == "win32":
            _apply_windows_protected_acl(path)
            verify_secure_dir(path)
        else:
            path.chmod(0o700)
    return path


def verify_secure_file(path: Path) -> None:
    """Verify a file inside a protected folder is a regular file, not a link."""
    _check_no_links_in_path(path)
    if not path.exists() or not path.is_file():
        raise SecureDirError(f"expected regular file at {path}")
    if sys.platform == "win32":
        owner_sid = _windows_owner_sid(path)
        if owner_sid not in ALLOWED_WINDOWS_OWNER_SIDS:
            raise SecureDirError(
                f"unexpected owner SID {owner_sid} on {path}; refusing to read it"
            )
    else:
        st = os.lstat(path)
        if st.st_uid not in (0, os.geteuid()):
            raise SecureDirError(f"unexpected owner uid {st.st_uid} on {path}")
