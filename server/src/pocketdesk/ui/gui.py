"""Desktop window for Windows using pywebview (WebView2) and local HTML/CSS/JS.

Runs on the main thread via ``run_blocking()`` on Windows while the asyncio
server and ``pystray`` tray icon run on background threads.  No web framework,
CDN, remote content, or extra network port is used.  If WebView2 Runtime is
missing, a clear message is shown and PocketDesk continues in the system tray.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pocketdesk.ui.gui_api import (
    WindowApi,
    WindowInfo,
    build_settings_rows,
    qr_data_uri,
)

__all__ = [
    "WINDOW_HEIGHT",
    "WINDOW_MIN_HEIGHT",
    "WINDOW_MIN_WIDTH",
    "WINDOW_TITLE",
    "WINDOW_WIDTH",
    "Gui",
    "GuiWindow",
    "MainWindow",
    "Window",
    "WindowApi",
    "WindowInfo",
    "build_settings_rows",
    "has_webview2_runtime",
    "qr_data_uri",
    "show_webview2_missing_dialog",
    "web_asset_dir",
]

LOGGER = logging.getLogger("pocketdesk.ui.gui")

WINDOW_TITLE = "PocketDesk"
WINDOW_WIDTH = 920
WINDOW_HEIGHT = 640
WINDOW_MIN_WIDTH = 720
WINDOW_MIN_HEIGHT = 520

_WEBVIEW2_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_WEBVIEW2_MISSING_MESSAGE = (
    "PocketDesk could not open its window because Microsoft Edge WebView2 "
    "Runtime is not installed.\n\n"
    "Install Microsoft Edge WebView2 Runtime from Microsoft, then reopen "
    "PocketDesk. The server will keep running in the system tray."
)


def web_asset_dir() -> Path:
    """Locate the bundled ``ui/web`` directory in source and PyInstaller builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if isinstance(meipass, str):
        candidate = Path(meipass) / "pocketdesk" / "ui" / "web"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent / "web"


def has_webview2_runtime() -> bool:
    """Return True if Microsoft Edge WebView2 Runtime is installed (Windows)."""
    if sys.platform != "win32":
        return False
    import winreg

    keys = (
        (
            winreg.HKEY_LOCAL_MACHINE,
            rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_CLIENT_GUID}",
        ),
        (
            winreg.HKEY_LOCAL_MACHINE,
            rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_CLIENT_GUID}",
        ),
        (
            winreg.HKEY_CURRENT_USER,
            rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_CLIENT_GUID}",
        ),
    )
    for hive, subkey in keys:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                value, _ = winreg.QueryValueEx(key, "pv")
                if (
                    isinstance(value, str)
                    and value.strip()
                    and value.strip() != "0.0.0.0"
                ):
                    return True
        except OSError:
            continue
    return False


def show_webview2_missing_dialog() -> None:
    """Notify the user clearly when WebView2 Runtime is not available."""
    LOGGER.warning("WebView2 runtime missing; continuing in system tray")
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW(None, _WEBVIEW2_MISSING_MESSAGE, WINDOW_TITLE, 0x30)
    except Exception:
        LOGGER.debug("could not show WebView2 missing dialog", exc_info=True)


class Gui:
    """Resizable pywebview (WebView2) window running alongside the tray icon."""

    def __init__(
        self,
        snapshot: Callable[[], Any],
        actions: Any,
        hotkey: str = "",
        poll_seconds: float = 1.0,
        info_provider: Callable[[], WindowInfo] | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._actions = actions
        self._hotkey = hotkey
        self._poll_seconds = poll_seconds
        self._info_provider = info_provider
        self._api = WindowApi(snapshot, actions, hotkey, info_provider)
        self._window: Any = None
        self._quitting = False

    def bind(
        self,
        snapshot: Callable[[], Any],
        actions: Any,
        info_provider: Callable[[], WindowInfo] | None = None,
    ) -> None:
        """Attach live server callbacks when the window starts before the server."""
        self._snapshot = snapshot
        self._actions = actions
        self._info_provider = info_provider
        self._api._snapshot = snapshot
        self._api._actions = actions
        self._api._info_provider = info_provider

    def start(self) -> bool:
        """Non-blocking stub kept for callers on non-Windows platforms."""
        if sys.platform != "win32":
            return False
        if not has_webview2_runtime():
            show_webview2_missing_dialog()
            return False
        return self._window is not None

    def run_blocking(self) -> bool:
        """Open the WebView2 window on the main thread (Windows only)."""
        if sys.platform != "win32":
            return False
        if not has_webview2_runtime():
            show_webview2_missing_dialog()
            return False
        try:
            import webview
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("pywebview unavailable: %s", type(exc).__name__)
            show_webview2_missing_dialog()
            return False

        index_path = web_asset_dir() / "index.html"
        if not index_path.is_file():
            LOGGER.error("missing desktop UI asset: %s", index_path)
            return False

        if self._quitting:
            return False

        window = webview.create_window(
            WINDOW_TITLE,
            url=index_path.resolve().as_uri(),
            js_api=self._api,
            width=WINDOW_WIDTH,
            height=WINDOW_HEIGHT,
            min_size=(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT),
            resizable=True,
            confirm_close=False,
        )
        self._window = window

        def _on_closing() -> bool:
            if self._quitting:
                return True
            try:
                window.hide()
            except Exception:
                LOGGER.debug("gui hide failed", exc_info=True)
            return False

        window.events.closing += _on_closing
        if self._quitting:
            self._window = None
            return False
        webview.start(gui="edgechromium", private_mode=True, debug=False)
        self._window = None
        return True

    def show(self) -> None:
        window = self._window
        if window is None:
            return
        try:
            window.show()
            window.restore()
        except Exception:
            LOGGER.debug("gui show failed", exc_info=True)

    def stop(self) -> None:
        self._quitting = True
        window = self._window
        if window is None:
            return
        try:
            window.destroy()
        except Exception:
            LOGGER.debug("gui destroy failed", exc_info=True)
        self._window = None

    def notify(self, device: str) -> None:
        """No-op: the tray already shows the notification toast."""

    def notify_file(self, name: str, size: int) -> None:
        """No-op: the tray already shows the notification toast."""

    def notify_pairing(self, device: str) -> None:
        """No-op: the tray already shows the pairing notification toast."""


Window = Gui
MainWindow = Gui
GuiWindow = Gui
