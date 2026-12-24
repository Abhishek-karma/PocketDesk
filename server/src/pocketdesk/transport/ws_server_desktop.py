"""Desktop state transitions for WebSocketServer (split for size)."""

from __future__ import annotations

from pocketdesk.desktop import (
    DesktopState,
    desktop_capabilities_available,
)

from .ws_server_common import LOGGER
from .ws_server_core import WebSocketServerProtocol


class WebSocketServerDesktop(WebSocketServerProtocol):
    """Apply desktop state without terminating authorized sessions."""

    _desktop_available: bool
    _capabilities: list[str]

    async def set_desktop_state(
        self, state: DesktopState, secure_supported: bool
    ) -> None:
        """Apply a desktop state; update capabilities but keep sessions alive."""
        self._desktop_state = state
        self._secure_supported = bool(secure_supported)
        available = desktop_capabilities_available(
            self._desktop_state, self._secure_supported
        )
        if available == self._desktop_available:
            return
        self._desktop_available = available
        new_caps: list[str] = []
        if available:
            new_caps.extend(["mouse", "keyboard", "media"])
            if self.screen_source is not None:
                new_caps.append("screen")
            if self.settings.allow_system_actions:
                new_caps.append("system")
        new_caps.append("files")
        seen: set[str] = set()
        deduped: list[str] = []
        for cap in new_caps:
            if cap not in seen:
                seen.add(cap)
                deduped.append(cap)
        if deduped != self._capabilities:
            self._capabilities = deduped
            await self.broadcast_caps()

    async def release_input_all(self) -> None:
        """Release held input on every session (desktop transition or pause)."""
        for session in self._registry.sessions():
            try:
                await self._screen.release_pointer(session)
                await self._input.cleanup(session)
            except Exception:  # noqa: BLE001 - keep releasing other sessions
                LOGGER.debug("input release failed", exc_info=True)

    async def refresh_desktop(self) -> bool:
        """Recompute desktop state and broadcast caps if availability changed."""
        from pocketdesk.desktop import detect_desktop_state
        from pocketdesk.secure_desktop import has_secure_desktop_access

        await self.set_desktop_state(
            detect_desktop_state(), has_secure_desktop_access()
        )
        return self._desktop_available
