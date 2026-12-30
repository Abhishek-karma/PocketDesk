"""Opus encoder wrapper (lazy import so tests run without libopus)."""

from __future__ import annotations

import logging

from pocketdesk.audio.base import CHANNELS, FRAME_SAMPLES, OPUS_BITRATE, SAMPLE_RATE

LOGGER = logging.getLogger("pocketdesk.audio.opus")


class OpuslibEncoder:
    """Encode 20 ms 48 kHz stereo s16le PCM frames to raw Opus packets."""

    def __init__(self) -> None:
        import opuslib

        self._lib = opuslib
        self._encoder = opuslib.Encoder(
            SAMPLE_RATE, CHANNELS, opuslib.APPLICATION_AUDIO
        )
        try:
            self._encoder.bitrate = OPUS_BITRATE
        except Exception:
            LOGGER.debug("opus bitrate tuning unavailable", exc_info=True)

    def encode(self, pcm: bytes) -> bytes:
        return bytes(self._encoder.encode(pcm, FRAME_SAMPLES))
