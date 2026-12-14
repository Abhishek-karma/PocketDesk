"""Entry point: ``python -m pocketdesk``."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import sys

from pocketdesk import __version__
from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings, load_settings, setup_logging
from pocketdesk.input.hotkeys import PynputHotkeyListener
from pocketdesk.ui.tray import Tray, TrayActions

LOGGER = logging.getLogger("pocketdesk")


async def run(settings: Settings) -> None:
    """Start the server, tray and panic hotkey until the tray asks to quit."""
    server = PocketDeskServer(settings)
    await server.start()
    actions = TrayActions(
        show_qr=server.display_qr,
        disconnect=server.request_disconnect,
        revoke=server.request_revoke,
        revoke_all=server.request_revoke_all,
        set_allow_system=server.request_set_allow_system_actions,
        pause=server.request_pause,
        resume=server.request_resume,
        panic=server.request_panic,
        quit=server.request_stop,
    )
    tray = Tray(server.snapshot, actions, settings.panic_hotkey)
    server.set_notifier(tray.notify)
    server.set_file_notifier(tray.notify_file)
    tray.start()
    hotkey: PynputHotkeyListener | None = None
    try:
        hotkey = PynputHotkeyListener(settings.panic_hotkey, server.request_panic)
        hotkey.start()
    except Exception:
        LOGGER.exception("could not register the panic hotkey")
    try:
        await server.wait()
    except asyncio.CancelledError:
        pass
    finally:
        if hotkey is not None:
            hotkey.stop()
        tray.stop()
        await server.stop()


def _enable_dpi_awareness() -> None:
    """Make pynput and mss agree on physical pixels (Windows only)."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001 - best-effort on older Windows
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            LOGGER.debug("DPI awareness unavailable", exc_info=True)


def main() -> None:
    _enable_dpi_awareness()
    settings = load_settings()
    setup_logging(settings.log_level)
    LOGGER.info("PocketDesk %s starting on port %d", __version__, settings.port)
    try:
        asyncio.run(run(settings))
    except KeyboardInterrupt:
        LOGGER.info("PocketDesk stopped")


if __name__ == "__main__":
    main()
