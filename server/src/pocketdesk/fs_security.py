"""Restrict secret files to the current user (SECURITY.md §2, §3, §10)."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

LOGGER = logging.getLogger("pocketdesk.fs_security")


def _windows_principal() -> str:
    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or ""
    if user and domain:
        return f"{domain}\\{user}"
    return user


def _restrict_windows(path: Path) -> None:
    principal = _windows_principal()
    if not principal:
        LOGGER.warning("could not determine the current user to restrict %s", path.name)
        return
    grant = f"{principal}:(OI)(CI)F" if path.is_dir() else f"{principal}:(F)"
    result = subprocess.run(
        [
            "icacls",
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
