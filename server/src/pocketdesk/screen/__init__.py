"""Screen capture, encoding and streaming."""

from pocketdesk.screen.capture import (
    CapturedFrame,
    MssScreen,
    RawCapture,
    ScreenError,
    ScreenSource,
    build_screen_source,
)
from pocketdesk.screen.cursor import CursorImage, CursorSnapshot, composite_cursor
from pocketdesk.screen.idle import IdleTracker, frame_signature
from pocketdesk.screen.streamer import ScreenSettings, ScreenStreamer

__all__ = [
    "CapturedFrame",
    "CursorImage",
    "CursorSnapshot",
    "IdleTracker",
    "MssScreen",
    "RawCapture",
    "ScreenError",
    "ScreenSettings",
    "ScreenSource",
    "ScreenStreamer",
    "build_screen_source",
    "composite_cursor",
    "frame_signature",
]
