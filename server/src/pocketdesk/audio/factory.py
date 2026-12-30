"""Pick the production audio backend when the platform supports it."""

from __future__ import annotations

import logging
import sys

from pocketdesk.audio.base import AudioBackend

LOGGER = logging.getLogger("pocketdesk.audio")


class DefaultAudioBackend:
    """Windows WASAPI loopback capture + Opus encoding."""

    def capture(self):  # type: ignore[no-untyped-def]
        from pocketdesk.audio.wasapi import WasapiLoopbackCapture

        return WasapiLoopbackCapture()

    def encoder(self):  # type: ignore[no-untyped-def]
        from pocketdesk.audio.opus import OpuslibEncoder

        return OpuslibEncoder()


def build_audio_backend() -> AudioBackend | None:
    """Return the Windows backend only when both optional libraries import."""
    if sys.platform != "win32":
        return None
    try:
        import opuslib  # noqa: F401
        import soundcard  # noqa: F401
    except Exception as exc:  # noqa: BLE001 - optional runtime dependency
        LOGGER.debug("audio streaming unavailable: %s", type(exc).__name__)
        return None
    return DefaultAudioBackend()
