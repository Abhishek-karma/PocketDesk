"""Interfaces and constants for the system-audio streamer."""

from __future__ import annotations

from typing import Protocol

SAMPLE_RATE = 48_000
CHANNELS = 2
FRAME_MS = 20
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 960 samples per channel
PCM_BYTES_PER_FRAME = FRAME_SAMPLES * CHANNELS * 2  # s16le stereo
OPUS_BITRATE = 64_000
MAX_QUEUED_FRAMES = 3  # ~60 ms bounded jitter/drop queue per session


class AudioCapture(Protocol):
    """Render-device loopback source; never microphone capture."""

    def open(self) -> None: ...

    def read_pcm(self) -> bytes: ...

    def close(self) -> None: ...


class AudioEncoder(Protocol):
    def encode(self, pcm: bytes) -> bytes: ...


class AudioBackend(Protocol):
    def capture(self) -> AudioCapture: ...

    def encoder(self) -> AudioEncoder: ...
