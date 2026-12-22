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


@dataclass(frozen=True)
class TrayActions:
    show_qr: Callable[[], None]
    show_pair_code: Callable[[], object]
    disconnect: Callable[[str], None]
    revoke: Callable[[str], None]
    revoke_all: Callable[[], None]
    set_allow_system: Callable[[bool], None]
    set_unattended: Callable[[str, bool], object]
    set_permission: Callable[[str, str, bool], object]
    pause: Callable[[], None]
    resume: Callable[[], None]
    panic: Callable[[], None]
    quit: Callable[[], None]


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
    return TrayState(IDLE_COLOR, "PocketDesk idle")


class Tray:
    """pystray icon with a polling status refresh and device menus."""

    def __init__(
        self,
        snapshot: Callable[[], ServerSnapshot],
        actions: TrayActions,
        hotkey: str,
        poll_seconds: float = 0.5,
        confirm: Callable[[str], bool] | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._actions = actions
        self._hotkey = hotkey
        self._poll_seconds = poll_seconds
        self._confirm = confirm or _confirm_windows
        self._icon: Any = None
        self._running = False
        self._thread: threading.Thread | None = None
        self._poll_thread: threading.Thread | None = None

    def start(self) -> bool:
        """Start the icon. Returns False when no GUI tray is available."""
        try:
            import pystray
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("tray unavailable: %s", type(exc).__name__)
            return False
        try:
            state = tray_state(self._snapshot())
            self._icon = pystray.Icon(
                "pocketdesk",
                self._image(state.color),
                state.label,
                menu=self._menu(self._snapshot()),
            )
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("tray creation failed: %s", type(exc).__name__)
            return False
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._poll_thread = threading.Thread(target=self._poll, daemon=True)
        self._poll_thread.start()
        LOGGER.info("tray icon started")
        return True

    def stop(self) -> None:
        self._running = False
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                LOGGER.debug("tray stop failed", exc_info=True)
            self._icon = None
        for thread in (self._thread, self._poll_thread):
            if thread is not None and thread.is_alive():
                thread.join(timeout=1.0)
        self._thread = None
        self._poll_thread = None

    def notify(self, device: str) -> None:
        """Non-blocking notification for a newly paired device's first hello."""
        if self._icon is None:
            return
        try:
            self._icon.notify(
                f"{device} connected — use the tray to disconnect or revoke",
                "PocketDesk",
            )
        except Exception:
            LOGGER.debug("tray notification failed", exc_info=True)

    def notify_file(self, name: str, size: int) -> None:
        """Notify the PC that an upload finished."""
        if self._icon is None:
            return
        try:
            self._icon.notify(f"Saved {name} ({_format_size(size)})", "PocketDesk")
        except Exception:
            LOGGER.debug("file notification failed", exc_info=True)

    def notify_approval(self, device: str, code: str) -> None:
        """Show the pending session approval code on the PC."""
        if self._icon is None:
            return
        try:
            self._icon.notify(
                f"Approval code for {device}: {code} (expires soon)",
                "PocketDesk",
            )
        except Exception:
            LOGGER.debug("approval notification failed", exc_info=True)

    def _run(self) -> None:
        try:
            self._icon.run()
        except Exception:
            LOGGER.exception("tray loop failed")
            self._running = False

    def _poll(self) -> None:
        while self._running:
            try:
                snapshot = self._snapshot()
                state = tray_state(snapshot)
                if self._icon is not None:
                    self._icon.icon = self._image(state.color)
                    self._icon.title = state.label
                    self._icon.menu = self._menu(snapshot)
                    self._icon.update_menu()
            except Exception:
                LOGGER.debug("tray refresh failed", exc_info=True)
            time.sleep(self._poll_seconds)

    def _image(self, color: str) -> Any:
        from PIL import Image, ImageDraw

        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((8, 8, 56, 56), fill=color)
        return image

    def _toggle_unattended(self, digest: str, enabled: bool, device: str) -> None:
        if not self._confirm(unattended_prompt(device, enabled)):
            return
        self._actions.set_unattended(digest, enabled)

    def _permission_action(
        self, digest: str, permission: str, device: str
    ) -> Callable[..., None]:
        def run(_icon: Any = None, _item: Any = None) -> None:
            try:
                snapshot = self._snapshot()
                record = next(
                    (item for item in snapshot.paired if item.hash == digest), None
                )
                if record is None:
                    return
                enabled = permission not in record.permissions
                if permission == "unattended":
                    self._toggle_unattended(digest, enabled, device)
                else:
                    self._actions.set_permission(digest, permission, enabled)
            except Exception:
                LOGGER.exception("tray permission action failed")

        return run

    def _menu(self, snapshot: ServerSnapshot) -> Any:
        import pystray

        connected = list(snapshot.connected)
        items: list[Any] = [
            pystray.MenuItem("Show pairing QR", self._wrap(self._actions.show_qr)),
        ]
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
