"""Agent lifecycle and desktop state policy for the server (split for size)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from pocketdesk.desktop import DesktopKind, DesktopState

if TYPE_CHECKING:
    from pocketdesk.transport.ws_server import WebSocketServer

LOGGER = logging.getLogger("pocketdesk.app")


class AgentDesktopMixin:
    """Register the interactive agent and apply its desktop state."""

    if TYPE_CHECKING:
        service_mode: bool
        agent_connected: bool
        secure_desktop_supported: bool
        desktop_state: DesktopState
        ws_server: WebSocketServer

    async def register_agent(
        self, desktop: DesktopState | None = None, secure_supported: bool = False
    ) -> None:
        """Mark an interactive agent as connected and apply its desktop state."""
        if self.agent_connected:
            return
        self.agent_connected = True
        self.secure_desktop_supported = bool(secure_supported)
        self.desktop_state = desktop or DesktopState()
        await self._publish_desktop_state()
        LOGGER.info(
            "interactive agent connected (desktop=%s secure=%s)",
            self.desktop_state.kind.value,
            self.secure_desktop_supported,
        )

    async def unregister_agent(self) -> None:
        """Handle agent loss: disable desktop caps and close sessions."""
        if not self.agent_connected and not self.service_mode:
            return
        self.agent_connected = False
        self.secure_desktop_supported = False
        self.desktop_state = DesktopState(DesktopKind.NONE, "")
        await self.ws_server.set_desktop_state(
            self.desktop_state, self.secure_desktop_supported
        )
        await self.ws_server.disconnect_all(4401)
        LOGGER.warning("interactive agent lost; closed all sessions")

    async def on_agent_desktop_state(self, payload: object) -> None:
        """Apply a desktop state reported by the agent; keep sessions alive."""
        state = DesktopState.from_payload(payload)
        if state == self.desktop_state:
            return
        await self._set_desktop_state(state)

    async def _set_desktop_state(self, state: DesktopState) -> None:
        previous = self.desktop_state
        self.desktop_state = state
        if previous.kind is not state.kind:
            LOGGER.info(
                "desktop state changed: %s -> %s",
                previous.kind.value,
                state.kind.value,
            )
            # Release held input so a key or button is not stuck across the
            # desktop switch. Authorized sessions stay connected.
            await self.ws_server.release_input_all()
        await self.ws_server.set_desktop_state(state, self.secure_desktop_supported)

    async def _publish_desktop_state(self) -> None:
        await self.ws_server.set_desktop_state(
            self.desktop_state, self.secure_desktop_supported
        )

    async def refresh_desktop_state(self) -> bool:
        """Portable mode: poll the local desktop and apply state changes."""
        if self.service_mode:
            return self.ws_server.desktop_available
        from pocketdesk.desktop import detect_desktop_state
        from pocketdesk.secure_desktop import has_secure_desktop_access

        state = detect_desktop_state()
        secure = has_secure_desktop_access()
        if state != self.desktop_state or secure != self.secure_desktop_supported:
            self.secure_desktop_supported = secure
            await self._set_desktop_state(state)
        return self.ws_server.desktop_available
