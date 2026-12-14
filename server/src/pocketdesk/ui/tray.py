"""Tray icon, status colours and device actions (Windows)."""

from __future__ import annotations

import logging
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


@dataclass(frozen=True)
class TrayState:
    color: str
    label: str


@dataclass(frozen=True)
class TrayActions:
    show_qr: Callable[[], None]
    disconnect: Callable[[str], None]
    revoke: Callable[[str], None]
    revoke_all: Callable[[], None]
    set_allow_system: Callable[[bool], None]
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
    ) -> None:
        self._snapshot = snapshot
        self._actions = actions
        self._hotkey = hotkey
        self._poll_seconds = poll_seconds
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

    def _menu(self, snapshot: ServerSnapshot) -> Any:
        import pystray

        pairs = {record.hash: record.device for record in snapshot.paired}
        connected = list(snapshot.connected)
        items: list[Any] = [
            pystray.MenuItem("Show pairing QR", self._wrap(self._actions.show_qr)),
        ]

        device_items: list[Any] = []
        for client in connected:
            if client.streaming:
                suffix = " (sharing)"
            else:
                suffix = " (connected)"
            device_items.append(
                pystray.MenuItem(
                    f"Disconnect {client.device}{suffix}",
                    self._wrap(self._actions.disconnect, client.digest),
                )
            )
            device_items.append(
                pystray.MenuItem(
                    f"Revoke {client.device}",
                    self._wrap(self._actions.revoke, client.digest),
                )
            )
        for digest, device in pairs.items():
            if any(client.digest == digest for client in connected):
                continue
            device_items.append(
                pystray.MenuItem(
                    f"Revoke {device}",
                    self._wrap(self._actions.revoke, digest),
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
    def _wrap(action: Callable[..., None], *args: object) -> Callable[..., None]:
        def run(_icon: Any = None, _item: Any = None) -> None:
            try:
                action(*args)
            except Exception:
                LOGGER.exception("tray action failed")

        return run
