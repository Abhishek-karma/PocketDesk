"""Pick the production audio backend when the platform supports it."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from pocketdesk.audio.base import AudioBackend

LOGGER = logging.getLogger("pocketdesk.audio")


def _prepare_opus_search_path() -> None:
    """Expose bundled ``opus.dll`` to ``ctypes.util.find_library('opus')``."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if isinstance(meipass, str) and meipass:
        candidates.append(Path(meipass))
    candidates.append(Path(sys.executable).resolve().parent)
    existing = os.environ.get("PATH", "")
    parts = existing.split(os.pathsep) if existing else []
    additions: list[str] = []
    for folder in candidates:
        if folder.is_dir():
            text = str(folder)
            if text not in parts and text not in additions:
                additions.append(text)
    if additions:
        os.environ["PATH"] = os.pathsep.join([*additions, *parts])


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
    _prepare_opus_search_path()
    try:
        import opuslib  # noqa: F401
        import soundcard  # noqa: F401
    except Exception as exc:  # noqa: BLE001 - optional runtime dependency
        LOGGER.warning("audio streaming unavailable: %s: %s", type(exc).__name__, exc)
        return None
    return DefaultAudioBackend()
