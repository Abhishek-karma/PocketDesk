# ruff: noqa: F401
"""Single-port WSS handler: auth gate, keepalive, frame limits and routing."""

from __future__ import annotations

import asyncio
import base64
import logging
import platform
from collections.abc import Callable
from contextvars import ContextVar, Token
from typing import TYPE_CHECKING, Literal

from aiohttp import WSMsgType, web
from pydantic import BaseModel

from pocketdesk.auth.devices import (
    LEGACY_PERMISSIONS,
    TRUST_ATTENDED_ONLY,
    TRUST_TRUSTED_ATTENDED,
    TRUST_TRUSTED_UNATTENDED,
)
from pocketdesk.auth.pairing import PairingError
from pocketdesk.auth.tokens import TokenStore
from pocketdesk.clock import Clock
from pocketdesk.desktop import active_desktop_available
from pocketdesk.files.transfer import FileTransferService
from pocketdesk.identity import ServerIdentity
from pocketdesk.input.coalesce import MoveAccumulator
from pocketdesk.network import is_lan_address
from pocketdesk.protocol.client_messages import ApproveRequest, HelloV2, PairRequest
from pocketdesk.protocol.codec import (
    FILE_CHUNK,
    MAX_BINARY_FRAME,
    MAX_CREDIT_BINARY_FRAME,
    SCREEN_FRAME,
)
from pocketdesk.protocol.messages import (
    PROTOCOL_VERSION,
    Caps,
    ControlRequest,
    FileBegin,
    FileCancel,
    FileCreditRequest,
    FileEnd,
    Hello,
    HelloOk,
    Move,
    Ping,
    ProtocolError,
    ScreenAck,
    ScreenStart,
    ScreenStop,
    ScreenUpdate,
    encode_message,
    error,
    parse_client_message,
)
from pocketdesk.protocol.server_messages import (
    Challenge,
    ControlDenied,
    ControlGranted,
    PairOk,
    Permissions,
    SessionApproved,
    TrustChanged,
)
from pocketdesk.transport.file_handler import FileHandler
from pocketdesk.transport.input_arbiter import InputArbiter
from pocketdesk.transport.input_handler import InputHandler
from pocketdesk.transport.rate_limit import RateLimiter
from pocketdesk.transport.screen_handler import (
    ScreenHandler,
    screen_send_buffer_size,
)
from pocketdesk.transport.session import (
    ClientInfo,
    FileState,
    Session,
    SessionRegistry,
)

if TYPE_CHECKING:
    from pathlib import Path

    from pocketdesk.auth.audit import AuditLog
    from pocketdesk.auth.pairing import PairingManager
    from pocketdesk.config import Settings
    from pocketdesk.input.base import Injectors
    from pocketdesk.screen.capture import ScreenSource

LOGGER = logging.getLogger("pocketdesk.transport.ws")

# Exact idle-activity list from docs/PROTOCOL-V2.md §4.1.1. Ping/pong,
# screen_ack, server pushes and rejected messages are not in this set.
_IDLE_ACTIVITY = frozenset(
    {
        "move",
        "click",
        "down",
        "up",
        "scroll",
        "zoom",
        "tap_abs",
        "pointer_abs",
        "text",
        "key",
        "hotkey",
        "media",
        "present",
        "system",
        "screen_start",
        "screen_update",
        "screen_stop",
        "file_begin",
        "file_end",
        "file_cancel",
        "control_request",
    }
)
# Idle timeout for attended v2 sessions (docs/PROTOCOL-V2.md §4.1.1).
_ATTENDED_IDLE_TIMEOUT_S = 900.0

_TRANSPORT_PROFILE: ContextVar[str | None] = ContextVar(
    "pocketdesk_transport_profile", default=None
)


def set_transport_profile(profile: str | None) -> Token[str | None]:
    """Set the transport profile for the current connection (relay listener)."""
    return _TRANSPORT_PROFILE.set(profile)


def reset_transport_profile(token: Token[str | None]) -> None:
    _TRANSPORT_PROFILE.reset(token)


# Transport guard: bounded memory per frame. The protocol limits (64 KiB text,
# header + 65,536 B file chunk, 512 KiB screen JPEG) are enforced by the
# application and close with 4409. Frames above this guard are rejected by
# aiohttp with 1009 rather than buffered forever.
WS_MAX_MESSAGE_BYTES = 1 << 20


def is_private_ip(value: str | None) -> bool:
    """Allow only LAN/loopback source addresses (SECURITY.md §6)."""
    return is_lan_address(value)


def current_os() -> Literal["windows", "macos", "linux"]:
    name = platform.system()
    if name == "Windows":
        return "windows"
    if name == "Darwin":
        return "macos"
    return "linux"


__all__ = [
    "FILE_CHUNK",
    "LEGACY_PERMISSIONS",
    "LOGGER",
    "MAX_BINARY_FRAME",
    "MAX_CREDIT_BINARY_FRAME",
    "PROTOCOL_VERSION",
    "SCREEN_FRAME",
    "TRUST_ATTENDED_ONLY",
    "TRUST_TRUSTED_ATTENDED",
    "TRUST_TRUSTED_UNATTENDED",
    "TYPE_CHECKING",
    "WS_MAX_MESSAGE_BYTES",
    "_ATTENDED_IDLE_TIMEOUT_S",
    "_IDLE_ACTIVITY",
    "ApproveRequest",
    "BaseModel",
    "Callable",
    "Caps",
    "Challenge",
    "ClientInfo",
    "Clock",
    "ContextVar",
    "ControlDenied",
    "ControlGranted",
    "ControlRequest",
    "FileBegin",
    "FileCancel",
    "FileCreditRequest",
    "FileEnd",
    "FileHandler",
    "FileState",
    "FileTransferService",
    "Hello",
    "HelloOk",
    "HelloV2",
    "InputArbiter",
    "InputHandler",
    "Literal",
    "Move",
    "MoveAccumulator",
    "PairOk",
    "PairRequest",
    "PairingError",
    "Permissions",
    "Ping",
    "ProtocolError",
    "RateLimiter",
    "ScreenAck",
    "ScreenHandler",
    "ScreenStart",
    "ScreenStop",
    "ScreenUpdate",
    "ServerIdentity",
    "Session",
    "SessionApproved",
    "SessionRegistry",
    "Token",
    "TokenStore",
    "TrustChanged",
    "WSMsgType",
    "active_desktop_available",
    "annotations",
    "asyncio",
    "base64",
    "current_os",
    "encode_message",
    "error",
    "is_lan_address",
    "is_private_ip",
    "logging",
    "parse_client_message",
    "platform",
    "reset_transport_profile",
    "screen_send_buffer_size",
    "set_transport_profile",
    "web",
]
