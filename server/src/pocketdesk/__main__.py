"""Entry point: ``python -m pocketdesk``."""

from __future__ import annotations

import logging

from pocketdesk import __version__
from pocketdesk.config import load_settings, setup_logging


def main() -> None:
    """Load settings and start the (currently minimal) server shell."""
    settings = load_settings()
    setup_logging(settings.log_level)
    LOGGER = logging.getLogger("pocketdesk")
    LOGGER.info(
        "PocketDesk %s skeleton ready on %s:%d (config: %s)",
        __version__,
        settings.bind_address,
        settings.port,
        settings.config_dir,
    )


if __name__ == "__main__":
    main()
