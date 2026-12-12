"""Entry point: ``python -m pocketdesk``."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import sys

from pocketdesk import __version__
from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings, load_settings, setup_logging

LOGGER = logging.getLogger("pocketdesk")


async def run(settings: Settings) -> None:
    """Start the server and run until interrupted."""
    server = PocketDeskServer(settings)
    await server.start()
    try:
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        pass
    finally:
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
