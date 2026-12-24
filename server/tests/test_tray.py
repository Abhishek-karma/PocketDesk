"""Tray indicator state and panic hotkey formatting tests."""

from __future__ import annotations

from pocketdesk.app import ServerSnapshot
from pocketdesk.auth.tokens import TokenRecord
from pocketdesk.input.hotkeys import to_pynput_hotkey
from pocketdesk.transport.ws_server import ClientInfo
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


def test_panic_hotkey_format() -> None:
    assert to_pynput_hotkey("ctrl+alt+shift+p") == "<ctrl>+<alt>+<shift>+p"
    assert to_pynput_hotkey("ctrl+f12") == "<ctrl>+<f12>"
