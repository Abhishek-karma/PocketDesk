"""Entry point: ``python -m pocketdesk``."""

from __future__ import annotations

import asyncio
import logging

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


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    LOGGER.info("PocketDesk %s starting on port %d", __version__, settings.port)
    try:
        asyncio.run(run(settings))
    except KeyboardInterrupt:
        LOGGER.info("PocketDesk stopped")


if __name__ == "__main__":
    main()
