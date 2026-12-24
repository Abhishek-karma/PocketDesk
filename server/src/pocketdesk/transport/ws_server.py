"""Single-port WSS handler: auth gate, keepalive, frame limits and routing."""

from __future__ import annotations

from pocketdesk.transport.screen_handler import screen_send_buffer_size
from pocketdesk.transport.session import ClientInfo

from .ws_server_common import *

__all__ = [
    "ClientInfo",
    "WebSocketServer",
    "is_private_ip",
    "reset_transport_profile",
    "screen_send_buffer_size",
    "set_transport_profile",
]


from .ws_server_auth import WebSocketServerAuth
from .ws_server_core import WebSocketServerCore
from .ws_server_desktop import WebSocketServerDesktop
from .ws_server_dispatch import WebSocketServerDispatch
from .ws_server_handle import WebSocketServerHandle


class WebSocketServer(
    WebSocketServerCore,
    WebSocketServerDesktop,
    WebSocketServerAuth,
    WebSocketServerHandle,
    WebSocketServerDispatch,
):
    """Handles one WSS connection at a time through :meth:`handle`."""
