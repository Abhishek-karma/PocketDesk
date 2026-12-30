"""Explicit UI status states shared by the tray icon and the status window.

Every UI state has a kind, a colour and a label.  Lifecycle states that do
not come from the server snapshot (starting, unavailable) are explicit values
instead of being implied by a missing snapshot or an exception.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pocketdesk.app import ServerSnapshot

IDLE_COLOR = "#6b7280"
PAIRED_COLOR = "#22c55e"
CONNECTED_COLOR = "#f59e0b"
STREAMING_COLOR = "#3b82f6"


class StatusKind(str, Enum):
    STARTING = "starting"
    IDLE = "idle"
    PAIRED = "paired"
    CONNECTED = "connected"
    STREAMING = "streaming"
    PRESENTING = "presenting"
    PAUSED = "paused"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class TrayState:
    kind: StatusKind
    color: str
    label: str


_UI_STATES = {
    StatusKind.STARTING: TrayState(
        StatusKind.STARTING, IDLE_COLOR, "PocketDesk starting"
    ),
    StatusKind.UNAVAILABLE: TrayState(
        StatusKind.UNAVAILABLE, IDLE_COLOR, "PocketDesk status unavailable"
    ),
}


def ui_state(kind: StatusKind) -> TrayState:
    """Return the explicit state for a UI lifecycle phase."""
    try:
        return _UI_STATES[kind]
    except KeyError as exc:
        raise ValueError(f"not a UI lifecycle state: {kind}") from exc


def tray_state(snapshot: ServerSnapshot) -> TrayState:
    """Map the server snapshot to the SECURITY.md §5 indicator states."""
    if snapshot.paused:
        return TrayState(StatusKind.PAUSED, IDLE_COLOR, "PocketDesk paused")
    connected = snapshot.connected
    extra = f" (+{len(connected) - 1})" if len(connected) > 1 else ""
    streaming = [client for client in connected if client.streaming]
    if streaming:
        active = max(streaming, key=lambda client: client.last_activity)
        return TrayState(
            StatusKind.STREAMING,
            STREAMING_COLOR,
            f"Screen shared with {active.device}{extra}",
        )
    presenting = [client for client in connected if client.presenting]
    if presenting:
        active = max(presenting, key=lambda client: client.last_activity)
        return TrayState(
            StatusKind.PRESENTING,
            CONNECTED_COLOR,
            f"Presenting: {active.device}{extra}",
        )
    if connected:
        active = max(connected, key=lambda client: client.last_activity)
        return TrayState(
            StatusKind.CONNECTED,
            CONNECTED_COLOR,
            f"Controlled by {active.device}{extra}",
        )
    if snapshot.paired:
        return TrayState(StatusKind.PAIRED, PAIRED_COLOR, "Waiting for device")
    return TrayState(StatusKind.IDLE, IDLE_COLOR, "PocketDesk running (no device)")
