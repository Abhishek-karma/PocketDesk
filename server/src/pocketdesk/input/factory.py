"""Build the production injector set (v1: Windows only)."""

from __future__ import annotations

import logging
import platform

from pocketdesk.input.base import Injectors

LOGGER = logging.getLogger("pocketdesk.input.factory")


def build_injectors() -> Injectors:
    """Return real Windows injectors; raise on unsupported platforms."""
    if platform.system() != "Windows":
        raise RuntimeError("PocketDesk v1 input injection is Windows-only")
    from pocketdesk.screen.cursor import enable_dpi_awareness

    enable_dpi_awareness()
    from pocketdesk.input.clipboard import WindowsClipboard
    from pocketdesk.input.desktop_router import (
        DesktopAwareKeyboard,
        DesktopAwareMouse,
        shared_helper_client,
    )
    from pocketdesk.input.keyboard import SendInputKeyboard
    from pocketdesk.input.media import MediaKeys
    from pocketdesk.input.mouse import PynputMouse

    try:
        helper = shared_helper_client()
        injectors = Injectors(
            mouse=DesktopAwareMouse(PynputMouse(), helper),
            keyboard=DesktopAwareKeyboard(SendInputKeyboard(), helper),
            media=MediaKeys(),
            clipboard=WindowsClipboard(),
        )
    except Exception as exc:  # pragma: no cover - depends on the desktop session
        raise RuntimeError("failed to initialize Windows input injectors") from exc
    LOGGER.info("using Windows input injectors")
    return injectors
