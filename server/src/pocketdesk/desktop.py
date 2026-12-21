"""Active-desktop detection for the R4 no-active-desktop behaviour."""

from __future__ import annotations

import ctypes
import sys


def active_desktop_available() -> bool:
    """Return whether an interactive, unlocked desktop is available."""
    if sys.platform != "win32":
        # Development and tests on non-Windows hosts assume a usable desktop.
        return True
    try:
        user32 = ctypes.windll.user32
        # DESKTOP_READOBJECTS
        desktop = user32.OpenInputDesktop(0, False, 0x0001)
        if not desktop:
            return False
        user32.CloseDesktop(desktop)
        return bool(user32.GetForegroundWindow() != 0)
    except Exception:  # noqa: BLE001 - best effort on older Windows
        return False
