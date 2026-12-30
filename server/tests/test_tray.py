"""Tray indicator state and panic hotkey formatting tests."""

from __future__ import annotations

import pytest

from pocketdesk.app import ServerSnapshot
from pocketdesk.auth.tokens import TokenRecord
from pocketdesk.input.hotkeys import to_pynput_hotkey
from pocketdesk.transport.ws_server import ClientInfo
from pocketdesk.ui.status import StatusKind, ui_state
from pocketdesk.ui.tray import (
    CONNECTED_COLOR,
    IDLE_COLOR,
    PAIRED_COLOR,
    STREAMING_COLOR,
    tray_state,
)


def snapshot(
    paired: bool = False,
    connected: tuple[ClientInfo, ...] = (),
    paused: bool = False,
) -> ServerSnapshot:
    records = (TokenRecord("hash", "Pixel 8", 1.0, 2.0),) if paired else ()
    return ServerSnapshot(
        paused=paused,
        allow_system_actions=False,
        paired=records,
        connected=connected,
    )


def client(device: str = "Pixel 8", streaming: bool = False) -> ClientInfo:
    return ClientInfo(
        device=device,
        digest="hash",
        streaming=streaming,
        last_activity=2.0,
    )


def test_tray_state_colors() -> None:
    idle = tray_state(snapshot())
    assert idle.color == IDLE_COLOR
    assert idle.label == "PocketDesk running (no device)"

    paired = tray_state(snapshot(paired=True))
    assert paired.color == PAIRED_COLOR
    assert paired.label == "Waiting for device"

    controlled = tray_state(snapshot(paired=True, connected=(client(),)))
    assert controlled.color == CONNECTED_COLOR
    assert controlled.label == "Controlled by Pixel 8"

    streaming = tray_state(snapshot(paired=True, connected=(client(streaming=True),)))
    assert streaming.color == STREAMING_COLOR
    assert streaming.label == "Screen shared with Pixel 8"

    presenting = ClientInfo(
        device="Pixel 8",
        digest="hash",
        streaming=False,
        last_activity=2.0,
        presenting=True,
    )
    presenting_state = tray_state(snapshot(paired=True, connected=(presenting,)))
    assert presenting_state.label == "Presenting: Pixel 8"

    paused = tray_state(snapshot(paired=True, paused=True))
    assert paused.color == IDLE_COLOR
    assert paused.label == "PocketDesk paused"


def test_tray_state_kinds_are_explicit() -> None:
    assert tray_state(snapshot()).kind is StatusKind.IDLE
    assert tray_state(snapshot(paired=True)).kind is StatusKind.PAIRED
    connected = tray_state(snapshot(paired=True, connected=(client(),)))
    assert connected.kind is StatusKind.CONNECTED
    streaming = tray_state(snapshot(paired=True, connected=(client(streaming=True),)))
    assert streaming.kind is StatusKind.STREAMING
    presenting = ClientInfo(
        device="Pixel 8",
        digest="hash",
        streaming=False,
        last_activity=2.0,
        presenting=True,
    )
    presenting_state = tray_state(snapshot(paired=True, connected=(presenting,)))
    assert presenting_state.kind is StatusKind.PRESENTING
    assert tray_state(snapshot(paired=True, paused=True)).kind is StatusKind.PAUSED


def test_tray_state_uses_most_recent_device_regardless_of_order() -> None:
    older = ClientInfo(device="Old", digest="a", streaming=False, last_activity=1.0)
    newer = ClientInfo(device="New", digest="b", streaming=False, last_activity=9.0)
    state = tray_state(snapshot(paired=True, connected=(older, newer)))
    assert state.label == "Controlled by New (+1)"


def test_ui_lifecycle_states_are_explicit() -> None:
    for kind in (StatusKind.STARTING, StatusKind.UNAVAILABLE):
        state = ui_state(kind)
        assert state.kind is kind
        assert state.label.startswith("PocketDesk ")
    with pytest.raises(ValueError):
        ui_state(StatusKind.IDLE)


def test_panic_hotkey_format() -> None:
    assert to_pynput_hotkey("ctrl+alt+shift+p") == "<ctrl>+<alt>+<shift>+p"
    assert to_pynput_hotkey("ctrl+f12") == "<ctrl>+<f12>"
