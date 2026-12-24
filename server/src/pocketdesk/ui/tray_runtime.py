"""Tray icon, status colours and device actions (Windows)."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pocketdesk.app import ServerSnapshot

    from .tray import TrayActions

LOGGER = logging.getLogger("pocketdesk.ui.tray")

IDLE_COLOR = "#6b7280"
PAIRED_COLOR = "#22c55e"
CONNECTED_COLOR = "#f59e0b"
STREAMING_COLOR = "#3b82f6"

DEVICE_PERMISSIONS = (
    "input.pointer",
    "input.keyboard",
    "input.media",
    "input.system",
    "screen.view",
    "files.upload",
    "files.download",
    "unattended",
)
TRUST_LABELS = {
    "attended_only": "attended only",
    "trusted_attended": "trusted (attended)",
    "trusted_unattended": "unattended",
}


@dataclass(frozen=True)
class TrayState:
    color: str
    label: str


def _format_size(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def trust_label(trust: str) -> str:
    return TRUST_LABELS.get(trust, trust or "unknown")


def format_last_seen(last_seen: float) -> str:
    if last_seen <= 0:
        return "never"
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(last_seen))


def unattended_prompt(device: str, enabled: bool) -> str:
    if enabled:
        return (
            f"Enable unattended access for {device}?\n\n"
            "This device can then connect and control this PC without a person "
            "at the PC. Turn it off or revoke the device if the phone is lost."
        )
    return (
        f"Turn off unattended access for {device}?\n\n"
        "Live sessions for this device will be closed."
    )


def _confirm_windows(text: str) -> bool:
    if sys.platform != "win32":
        return False
    try:
        result = ctypes.windll.user32.MessageBoxW(
            None,
            text,
            "PocketDesk",
            0x134,  # Yes/No + warning, default No
        )
        return bool(result == 6)  # IDYES
    except Exception:
        LOGGER.debug("confirmation dialog failed", exc_info=True)
        return False


def tray_state(snapshot: ServerSnapshot) -> TrayState:
    """Map the server snapshot to the SECURITY.md §5 indicator states."""
    if snapshot.paused:
        return TrayState(IDLE_COLOR, "PocketDesk paused")
    connected = snapshot.connected
    for client in connected:
        if client.streaming:
            return TrayState(STREAMING_COLOR, f"Screen shared with {client.device}")
    for client in connected:
        if client.presenting:
            return TrayState(CONNECTED_COLOR, f"Presenting: {client.device}")
    if connected:
        return TrayState(CONNECTED_COLOR, f"Controlled by {connected[0].device}")
    if snapshot.paired:
        return TrayState(PAIRED_COLOR, "Waiting for device")
    return TrayState(IDLE_COLOR, "PocketDesk running (no device)")


from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pocketdesk.app import ServerSnapshot


class TrayProtocol(Protocol):
    _snapshot: Callable[[], ServerSnapshot]
    _actions: TrayActions
    _hotkey: str
    _poll_seconds: float
    _confirm: Callable[[str], bool]
    _icon: Any
    _running: bool
    _thread: threading.Thread | None
    _poll_thread: threading.Thread | None
    _permission_action: Callable[[str, str, str], Callable[..., None]]
    _toggle_system: Callable[[Any, Any], None]
    _wrap: Callable[[Callable[[], None]], Callable[[], None]]

    def _menu(self, snapshot: ServerSnapshot) -> Any: ...


class TrayMixin(TrayProtocol):
    def _menu(self, snapshot: ServerSnapshot) -> Any:
        import pystray

        connected = list(snapshot.connected)
        items: list[Any] = []
        show_window = self._actions.show_window
        if show_window is not None:
            items.append(
                pystray.MenuItem(
                    "Open PocketDesk",
                    self._wrap(show_window),
                    default=True,
                )
            )
        items.append(
            pystray.MenuItem("Show pairing QR", self._wrap(self._actions.show_qr))
        )
        if snapshot.pairing_code:
            items.append(
                pystray.MenuItem(
                    f"Pairing code: {snapshot.pairing_code} (enter on phone)",
                    None,
                    enabled=False,
                )
            )
        else:
            items.append(
                pystray.MenuItem(
                    "Show pairing code",
                    self._wrap(self._actions.show_pair_code),
                )
            )
        for device, code in snapshot.approval_prompts:
            items.append(
                pystray.MenuItem(
                    f"Approval code for {device}: {code}", None, enabled=False
                )
            )

        connected_by_digest = {client.digest: client for client in connected}
        paired_digests = {record.hash for record in snapshot.paired}
        device_items: list[Any] = []
        for record in snapshot.paired:
            client = connected_by_digest.get(record.hash)
            if client is not None:
                status = "connected"
                if client.streaming:
                    status = "connected, sharing screen"
            else:
                status = trust_label(record.trust)
            submenu: list[Any] = [
                pystray.MenuItem(trust_label(record.trust), None, enabled=False),
                pystray.MenuItem(
                    f"Last seen: {format_last_seen(record.last_seen)}",
                    None,
                    enabled=False,
                ),
                pystray.Menu.SEPARATOR,
            ]
            for permission in DEVICE_PERMISSIONS:
                submenu.append(
                    pystray.MenuItem(
                        permission,
                        self._permission_action(record.hash, permission, record.device),
                        checked=lambda _item, p=permission, r=record: (
                            p in r.permissions
                        ),
                    )
                )
            submenu.append(pystray.Menu.SEPARATOR)
            if client is not None:
                submenu.append(
                    pystray.MenuItem(
                        "Disconnect",
                        self._wrap(self._actions.disconnect, client.digest),
                    )
                )
            submenu.append(
                pystray.MenuItem(
                    "Revoke",
                    self._wrap(self._actions.revoke, record.hash),
                )
            )
            device_items.append(
                pystray.MenuItem(f"{record.device} ({status})", pystray.Menu(*submenu))
            )
        for client in connected:
            if client.digest in paired_digests:
                continue
            device_items.append(
                pystray.MenuItem(
                    f"{client.device} (connected)",
                    pystray.Menu(
                        pystray.MenuItem(
                            "Disconnect",
                            self._wrap(self._actions.disconnect, client.digest),
                        ),
                        pystray.MenuItem(
                            "Revoke",
                            self._wrap(self._actions.revoke, client.digest),
                        ),
                    ),
                )
            )
        if not device_items:
            device_items.append(pystray.MenuItem("No devices", None, enabled=False))
        items.append(pystray.MenuItem("Devices", pystray.Menu(*device_items)))

        items.extend(
            [
                pystray.MenuItem(
                    "Revoke all",
                    self._wrap(self._actions.revoke_all),
                    enabled=bool(snapshot.paired),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "Allow system actions",
                    self._toggle_system,
                    checked=lambda _item: snapshot.allow_system_actions,
                ),
                pystray.MenuItem(
                    "Resume server" if snapshot.paused else "Pause server",
                    self._wrap(
                        self._actions.resume if snapshot.paused else self._actions.pause
                    ),
                ),
                pystray.MenuItem(
                    "Panic: disconnect all", self._wrap(self._actions.panic)
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(f"Panic hotkey: {self._hotkey}", None, enabled=False),
                pystray.MenuItem("Quit", self._wrap(self._actions.quit)),
            ]
        )
        return pystray.Menu(*items)

    def _toggle_system(self, _icon: Any, _item: Any) -> None:
        try:
            enabled = not self._snapshot().allow_system_actions
            self._actions.set_allow_system(enabled)
        except Exception:
            LOGGER.exception("tray system toggle failed")

    @staticmethod
    def _wrap(action: Callable[..., object], *args: object) -> Callable[..., None]:
        def run(_icon: Any = None, _item: Any = None) -> None:
            try:
                action(*args)
            except Exception:
                LOGGER.exception("tray action failed")

        return run
