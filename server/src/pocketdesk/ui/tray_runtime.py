"""Tray menu and device actions (Windows)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from pocketdesk.app import ServerSnapshot

    from .tray import TrayActions

LOGGER = logging.getLogger("pocketdesk.ui.tray")


class TrayProtocol(Protocol):
    _snapshot: Callable[[], ServerSnapshot]
    _actions: TrayActions
    _hotkey: str
    _poll_seconds: float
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

        from .tray import DEVICE_PERMISSIONS, format_last_seen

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

        pending = getattr(snapshot, "pending_pairings", ())
        allow_pairing = getattr(self._actions, "allow_pairing", None)
        deny_pairing = getattr(self._actions, "deny_pairing", None)
        if allow_pairing is not None and deny_pairing is not None:
            for request in pending:
                items.append(
                    pystray.MenuItem(
                        f"Pairing request: {request.device}",
                        pystray.Menu(
                            pystray.MenuItem(
                                "Allow", self._wrap(allow_pairing, request.request_id)
                            ),
                            pystray.MenuItem(
                                "Deny", self._wrap(deny_pairing, request.request_id)
                            ),
                        ),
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
                elif client.presenting:
                    status = "connected, presenting"
            else:
                status = "not connected"
            submenu: list[Any] = [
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
