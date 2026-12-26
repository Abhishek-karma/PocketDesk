"""Desktop window for Windows using pywebview (WebView2) and local HTML/CSS/JS.

Runs on the main thread via ``run_blocking()`` on Windows while the asyncio
server and ``pystray`` tray icon run on background threads.  No web framework,
CDN, remote content, or extra network port is used.  If WebView2 Runtime is
missing, a clear message is shown and PocketDesk continues in the system tray.
"""

from __future__ import annotations

import base64
import ctypes
import io
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pocketdesk.ui.status import StatusKind, tray_state, ui_state
from pocketdesk.ui.tray import DEVICE_PERMISSIONS, format_last_seen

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


@dataclass(frozen=True)
class WindowInfo:
    """Read-only server metadata shown in the desktop window."""

    address: str = ""
    cert_fp_short: str = ""
    qr_url: str = ""
    settings_rows: tuple[dict[str, str], ...] = ()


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


def qr_data_uri(url: str) -> str:
    """Render a pairing URL to a base64 PNG data URI in memory (never written)."""
    if not url:
        return ""
    import qrcode

    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(url)
    qr.make(fit=True)
    image = qr.make_image(fill_color="#111827", back_color="#ffffff")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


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


def _format_bytes(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def build_settings_rows(settings: Any) -> tuple[dict[str, str], ...]:
    """Return a read-only display list of existing server settings."""
    return (
        {"label": "Server name", "value": str(settings.server_name)},
        {"label": "Bind address", "value": str(settings.bind_address)},
        {"label": "Port", "value": str(settings.port)},
        {"label": "Panic hotkey", "value": str(settings.panic_hotkey)},
        {
            "label": "Single controller",
            "value": "On" if settings.single_controller else "Off",
        },
        {
            "label": "Allow executable uploads",
            "value": "On" if settings.allow_executables else "Off",
        },
        {
            "label": "Show cursor in screen view",
            "value": "On" if settings.screen_capture_cursor else "Off",
        },
        {
            "label": "Max upload size",
            "value": _format_bytes(int(settings.max_file_size_bytes)),
        },
        {
            "label": "Upload idle timeout",
            "value": f"{int(settings.file_transfer_idle_timeout_s)} s",
        },
        {"label": "Log level", "value": str(settings.log_level)},
    )


def _device_status_text(client: Any) -> str:
    if client is None:
        return "Not connected"
    if getattr(client, "streaming", False):
        return "Connected, sharing screen"
    if getattr(client, "presenting", False):
        return "Connected, presenting"
    return "Connected"


class WindowApi:
    """Minimal Python bridge exposed to the local pywebview page."""

    def __init__(
        self,
        snapshot: Callable[[], Any],
        actions: Any,
        hotkey: str = "",
        info_provider: Callable[[], WindowInfo] | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._actions = actions
        self._hotkey = hotkey
        self._info_provider = info_provider

    def get_state(self) -> dict[str, Any]:
        try:
            snap = self._snapshot()
            state = tray_state(snap)
        except Exception:
            LOGGER.debug("gui state snapshot failed", exc_info=True)
            fallback = ui_state(StatusKind.UNAVAILABLE)
            return {
                "status_kind": fallback.kind.value,
                "status_label": fallback.label,
                "paused": False,
                "panic_hotkey": self._hotkey,
                "allow_system_actions": False,
                "pairing_code": "",
                "qr_data_uri": "",
                "address": "",
                "cert_fp_short": "",
                "connected": [],
                "devices": [],
            }

        info = self._safe_info()
        connected_by_digest = {c.digest: c for c in snap.connected}
        paired_digests = {r.hash for r in snap.paired}
        devices: list[dict[str, Any]] = []
        for record in snap.paired:
            client = connected_by_digest.get(record.hash)
            devices.append(
                {
                    "digest": record.hash,
                    "name": record.device,
                    "connected": client is not None,
                    "status_text": _device_status_text(client),
                    "last_seen": format_last_seen(record.last_seen),
                    "permissions": [
                        {"name": p, "enabled": p in record.permissions}
                        for p in DEVICE_PERMISSIONS
                    ],
                }
            )
        for client in snap.connected:
            if client.digest in paired_digests:
                continue
            devices.append(
                {
                    "digest": client.digest,
                    "name": client.device,
                    "connected": True,
                    "status_text": _device_status_text(client),
                    "last_seen": "now",
                    "permissions": [],
                }
            )

        connected_list = [
            {
                "digest": client.digest,
                "name": client.device,
                "status_text": _device_status_text(client),
            }
            for client in sorted(
                snap.connected,
                key=lambda item: item.last_activity,
                reverse=True,
            )
        ]

        qr_uri = ""
        if info.qr_url and not snap.paused:
            try:
                qr_uri = qr_data_uri(info.qr_url)
            except Exception:
                LOGGER.debug("qr rendering failed", exc_info=True)

        return {
            "status_kind": state.kind.value,
            "status_label": state.label,
            "paused": bool(snap.paused),
            "panic_hotkey": self._hotkey,
            "allow_system_actions": bool(snap.allow_system_actions),
            "pairing_code": str(getattr(snap, "pairing_code", "") or ""),
            "qr_data_uri": qr_uri,
            "address": info.address,
            "cert_fp_short": info.cert_fp_short,
            "connected": connected_list,
            "devices": devices,
        }

    def get_settings(self) -> list[dict[str, str]]:
        return list(self._safe_info().settings_rows)

    def new_pairing_code(self) -> bool:
        self._actions.show_pair_code()
        return True

    def disconnect(self, digest: str) -> bool:
        self._actions.disconnect(str(digest))
        return True

    def revoke(self, digest: str) -> bool:
        self._actions.revoke(str(digest))
        return True

    def revoke_all(self) -> bool:
        self._actions.revoke_all()
        return True

    def set_permission(self, digest: str, permission: str, enabled: bool) -> bool:
        if permission not in DEVICE_PERMISSIONS:
            return False
        return bool(
            self._actions.set_permission(str(digest), permission, bool(enabled))
        )

    def set_allow_system(self, enabled: bool) -> bool:
        self._actions.set_allow_system(bool(enabled))
        return True

    def toggle_pause(self) -> bool:
        if self._snapshot().paused:
            self._actions.resume()
        else:
            self._actions.pause()
        return True

    def stop_all(self) -> bool:
        self._actions.panic()
        return True

    def _safe_info(self) -> WindowInfo:
        if self._info_provider is None:
            return WindowInfo()
        try:
            return self._info_provider()
        except Exception:
            LOGGER.debug("gui info provider failed", exc_info=True)
            return WindowInfo()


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

        self._quitting = False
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


Window = Gui
MainWindow = Gui
GuiWindow = Gui
