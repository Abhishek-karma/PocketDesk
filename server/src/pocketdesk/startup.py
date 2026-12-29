"""Per-user Windows startup (Run registry key) management.

Registers PocketDesk under ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``
so users can enable or disable sign-in launch from Settings without admin rights.
Also detects the optional all-users ``{commonstartup}`` shortcut created by the
Inno Setup installer so the toggle never reports a misleading state or launches
two copies at sign-in.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "PocketDesk"
DEFAULT_STARTUP_NOTE = "Starts PocketDesk in the system tray after you sign in."
INSTALLER_MANAGED_NOTE = (
    "Enabled for all users by the installer. To turn this off, re-run the "
    "installer or remove the PocketDesk Startup shortcut as Administrator."
)
UNSUPPORTED_NOTE = "Available on Windows."


@dataclass(frozen=True)
class StartupStatus:
    """Current state of the Start with Windows setting."""

    supported: bool
    enabled: bool
    managed_by_installer: bool = False
    note: str = ""


def build_startup_command(
    *,
    frozen: bool | None = None,
    executable: str | None = None,
) -> str:
    """Return the quoted command line registered for Windows sign-in launch."""
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    exe = Path(executable if executable is not None else sys.executable)
    if is_frozen:
        return f'"{exe}"'
    # Prefer pythonw.exe next to python.exe so no console flashes on sign-in.
    pythonw = exe.with_name("pythonw.exe")
    target = pythonw if pythonw.is_file() else exe
    return f'"{target}" -m pocketdesk'


def common_startup_shortcut() -> Path | None:
    """Return the all-users Inno Setup Startup shortcut path on Windows."""
    if sys.platform != "win32":
        return None
    program_data = os.environ.get("PROGRAMDATA") or r"C:\ProgramData"
    return (
        Path(program_data)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "StartUp"
        / "PocketDesk.lnk"
    )


def _import_winreg() -> Any:
    import winreg

    return winreg


def _read_run_value(winreg_mod: Any) -> str | None:
    try:
        with winreg_mod.OpenKey(
            winreg_mod.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg_mod.KEY_READ
        ) as key:
            value, _reg_type = winreg_mod.QueryValueEx(key, RUN_VALUE_NAME)
    except FileNotFoundError:
        return None
    except OSError:
        return None
    return str(value) if isinstance(value, str) and value.strip() else None


def _write_run_value(winreg_mod: Any, command: str) -> None:
    with winreg_mod.CreateKeyEx(
        winreg_mod.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg_mod.KEY_SET_VALUE
    ) as key:
        winreg_mod.SetValueEx(key, RUN_VALUE_NAME, 0, winreg_mod.REG_SZ, command)


def _delete_run_value(winreg_mod: Any) -> None:
    try:
        with winreg_mod.OpenKey(
            winreg_mod.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg_mod.KEY_SET_VALUE
        ) as key:
            winreg_mod.DeleteValue(key, RUN_VALUE_NAME)
    except FileNotFoundError:
        return


def get_startup_status(
    *,
    platform: str | None = None,
    winreg_mod: Any | None = None,
    shortcut_path: Path | None = None,
) -> StartupStatus:
    """Inspect whether PocketDesk is configured to start when Windows signs in."""
    active_platform = sys.platform if platform is None else platform
    if active_platform != "win32":
        return StartupStatus(supported=False, enabled=False, note=UNSUPPORTED_NOTE)
    reg = _import_winreg() if winreg_mod is None else winreg_mod
    shortcut = common_startup_shortcut() if shortcut_path is None else shortcut_path
    has_reg = _read_run_value(reg) is not None
    has_shortcut = bool(shortcut is not None and shortcut.exists())
    if has_reg and has_shortcut:
        return StartupStatus(
            supported=True,
            enabled=True,
            managed_by_installer=True,
            note=INSTALLER_MANAGED_NOTE,
        )
    if has_reg:
        return StartupStatus(supported=True, enabled=True, note=DEFAULT_STARTUP_NOTE)
    if has_shortcut:
        return StartupStatus(
            supported=True,
            enabled=True,
            managed_by_installer=True,
            note=INSTALLER_MANAGED_NOTE,
        )
    return StartupStatus(supported=True, enabled=False, note=DEFAULT_STARTUP_NOTE)


def set_startup_enabled(
    enabled: bool,
    *,
    platform: str | None = None,
    winreg_mod: Any | None = None,
    shortcut_path: Path | None = None,
    command_factory: Callable[[], str] = build_startup_command,
) -> StartupStatus:
    """Enable or disable Start with Windows for the current user."""
    active_platform = sys.platform if platform is None else platform
    if active_platform != "win32":
        return StartupStatus(supported=False, enabled=False, note=UNSUPPORTED_NOTE)
    reg = _import_winreg() if winreg_mod is None else winreg_mod
    shortcut = common_startup_shortcut() if shortcut_path is None else shortcut_path
    has_shortcut = bool(shortcut is not None and shortcut.exists())

    if enabled:
        # Avoid registering a duplicate HKCU Run entry when the all-users
        # installer shortcut already starts PocketDesk on sign-in.
        if has_shortcut:
            return StartupStatus(
                supported=True,
                enabled=True,
                managed_by_installer=True,
                note=INSTALLER_MANAGED_NOTE,
            )
        _write_run_value(reg, command_factory())
        return StartupStatus(supported=True, enabled=True, note=DEFAULT_STARTUP_NOTE)

    _delete_run_value(reg)
    if has_shortcut and shortcut is not None:
        try:
            shortcut.unlink()
        except OSError:
            return StartupStatus(
                supported=True,
                enabled=True,
                managed_by_installer=True,
                note=INSTALLER_MANAGED_NOTE,
            )
    return StartupStatus(supported=True, enabled=False, note=DEFAULT_STARTUP_NOTE)
