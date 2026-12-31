"""Minimal Python bridge exposed to the local pywebview desktop window."""

from __future__ import annotations

import base64
import io
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pocketdesk import __version__
from pocketdesk.startup import (
    StartupStatus,
    get_startup_status,
    set_startup_enabled,
)
from pocketdesk.ui.status import StatusKind, tray_state, ui_state
from pocketdesk.ui.tray import DEVICE_PERMISSIONS, format_last_seen
from pocketdesk.updater import (
    UpdateCheckResult,
    UpdateError,
    check_for_update,
    download_and_verify_update,
    launch_verified_update,
)

LOGGER = logging.getLogger("pocketdesk.ui.gui")


@dataclass(frozen=True)
class WindowInfo:
    """Read-only server metadata shown in the desktop window."""

    address: str = ""
    cert_fp_short: str = ""
    qr_url: str = ""
    settings_rows: tuple[dict[str, str], ...] = ()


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
        startup_status: Callable[[], StartupStatus] = get_startup_status,
        startup_setter: Callable[[bool], StartupStatus] = set_startup_enabled,
        update_checker: Callable[[str], UpdateCheckResult] = check_for_update,
        update_downloader: Callable[[UpdateCheckResult], Path] = (
            download_and_verify_update
        ),
        update_launcher: Callable[..., str] = launch_verified_update,
        quit_scheduler: Callable[[Callable[[], None]], object] | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._actions = actions
        self._hotkey = hotkey
        self._info_provider = info_provider
        self._startup_status = startup_status
        self._startup_setter = startup_setter
        self._update_checker = update_checker
        self._update_downloader = update_downloader
        self._update_launcher = update_launcher
        self._quit_scheduler = quit_scheduler
        # Held strictly in Python so JS never supplies update URLs or paths.
        self._pending_update: UpdateCheckResult | None = None
        self._verified_update_path: Path | None = None

    def _schedule_quit(self) -> None:
        quit_fn = getattr(self._actions, "quit", None)
        if not callable(quit_fn):
            return
        if self._quit_scheduler is not None:
            self._quit_scheduler(quit_fn)
            return
        timer = threading.Timer(0.75, quit_fn)
        timer.daemon = True
        timer.start()

    def _safe_startup(self) -> StartupStatus:
        try:
            return self._startup_status()
        except Exception:
            LOGGER.debug("startup status check failed", exc_info=True)
            return StartupStatus(
                supported=False,
                enabled=False,
                note="Could not read Windows startup setting.",
            )

    def get_state(self) -> dict[str, Any]:
        startup = self._safe_startup()
        try:
            snap = self._snapshot()
            state = tray_state(snap)
        except Exception:
            LOGGER.debug("gui state snapshot failed", exc_info=True)
            fallback = ui_state(StatusKind.UNAVAILABLE)
            return {
                "status_kind": fallback.kind.value,
                "status_label": fallback.label,
                "current_version": __version__,
                "paused": False,
                "panic_hotkey": self._hotkey,
                "allow_system_actions": False,
                "start_with_windows_supported": startup.supported,
                "start_with_windows": startup.enabled,
                "start_with_windows_note": startup.note,
                "pairing_code": "",
                "qr_data_uri": "",
                "address": "",
                "cert_fp_short": "",
                "connected": [],
                "devices": [],
                "pending_pairings": [],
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

        pending_pairings = [
            {
                "id": request.request_id,
                "device": request.device,
                "peer": request.peer,
            }
            for request in getattr(snap, "pending_pairings", ())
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
            "current_version": __version__,
            "paused": bool(snap.paused),
            "panic_hotkey": self._hotkey,
            "allow_system_actions": bool(snap.allow_system_actions),
            "start_with_windows_supported": startup.supported,
            "start_with_windows": startup.enabled,
            "start_with_windows_note": startup.note,
            "pairing_code": str(getattr(snap, "pairing_code", "") or ""),
            "qr_data_uri": qr_uri,
            "address": info.address,
            "cert_fp_short": info.cert_fp_short,
            "connected": connected_list,
            "devices": devices,
            "pending_pairings": pending_pairings,
        }

    def get_settings(self) -> list[dict[str, str]]:
        return list(self._safe_info().settings_rows)

    def new_pairing_code(self) -> bool:
        self._actions.show_pair_code()
        return True

    def allow_pairing(self, request_id: str) -> bool:
        handler = getattr(self._actions, "allow_pairing", None)
        if not callable(handler):
            return False
        return bool(handler(str(request_id)))

    def deny_pairing(self, request_id: str) -> bool:
        handler = getattr(self._actions, "deny_pairing", None)
        if not callable(handler):
            return False
        return bool(handler(str(request_id)))

    def disconnect(self, digest: str) -> bool:
        self._actions.disconnect(str(digest))
        return True

    def rename_device(self, digest: str, name: str) -> bool:
        handler = getattr(self._actions, "rename_device", None)
        if not callable(handler):
            return False
        return bool(handler(str(digest), str(name)))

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

    def set_start_with_windows(self, enabled: bool) -> bool:
        try:
            status = self._startup_setter(bool(enabled))
        except Exception:
            LOGGER.warning("could not update Start with Windows", exc_info=True)
            return False
        return bool(status.supported and status.enabled == bool(enabled))

    def check_for_updates(self) -> dict[str, Any]:
        self._verified_update_path = None
        result = self._update_checker(__version__)
        self._pending_update = result if result.has_update else None
        return result.to_dict()

    def download_update(self) -> dict[str, Any]:
        pending = self._pending_update
        if pending is None or not pending.has_update:
            return {"status": "error", "message": "Check for updates first."}
        try:
            path = self._update_downloader(pending)
        except UpdateError as exc:
            self._verified_update_path = None
            return {"status": "error", "message": str(exc)}
        except Exception:
            LOGGER.warning("update download failed", exc_info=True)
            self._verified_update_path = None
            return {
                "status": "error",
                "message": "Could not download the update. Try again later.",
            }
        self._verified_update_path = path
        action = (
            "Click Install update to launch the verified setup."
            if pending.is_installer
            else "Click Open folder to replace your portable PocketDesk.exe."
        )
        return {
            "status": "ready",
            "is_installer": pending.is_installer,
            "message": f"Downloaded and verified {pending.asset_name} (SHA-256 OK). {action}",
        }

    def install_update(self) -> dict[str, Any]:
        pending = self._pending_update
        path = self._verified_update_path
        if pending is None or path is None:
            return {
                "status": "error",
                "message": "Download and verify an update first.",
            }
        try:
            outcome = self._update_launcher(path, is_installer=pending.is_installer)
        except UpdateError as exc:
            return {"status": "error", "message": str(exc)}
        except Exception:
            LOGGER.warning("update launch failed", exc_info=True)
            return {
                "status": "error",
                "message": "Could not launch the verified installer.",
            }
        if outcome == "launched":
            self._schedule_quit()
            msg = "Installer launched. PocketDesk is closing so Setup can finish updating."
        else:
            msg = "Opened the folder containing the verified PocketDesk.exe."
        return {"status": outcome, "message": msg}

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
