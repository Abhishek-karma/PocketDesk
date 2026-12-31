"""Windows WASAPI loopback capture of the default playback device.

Only render (speaker) loopback is exposed here; no microphone device is ever
opened. Imports are lazy so the server still starts when the optional audio
packages or Windows audio APIs are unavailable.
"""

from __future__ import annotations

import logging
from typing import Any

from pocketdesk.audio.base import CHANNELS, FRAME_SAMPLES, SAMPLE_RATE

LOGGER = logging.getLogger("pocketdesk.audio.wasapi")


class WasapiLoopbackCapture:
    """Capture the default speaker's WASAPI loopback stream as s16le PCM."""

    def __init__(self) -> None:
        self._recorder: Any = None
        self._closed = False

    def open(self) -> None:
        import soundcard as sc

        try:
            speaker = sc.default_speaker()
        except RuntimeError as exc:
            if "0x80070490" in str(exc):
                raise RuntimeError(
                    "no active playback device (connect speakers or headphones)"
                ) from exc
            raise
        if speaker is None:
            raise RuntimeError(
                "no active playback device (connect speakers or headphones)"
            )
        loopback: Any = None
        try:
            loopback = sc.get_microphone(id=str(speaker.id), include_loopback=True)
        except Exception:  # noqa: BLE001 - fall back to scanning loopbacks
            loopback = None
        if loopback is None or not getattr(loopback, "isloopback", False):
            candidates = sc.all_microphones(include_loopback=True)
            loopback = next(
                (
                    item
                    for item in candidates
                    if getattr(item, "isloopback", False)
                    and getattr(item, "name", "") == getattr(speaker, "name", "")
                ),
                None,
            )
            if loopback is None:
                loopback = next(
                    (item for item in candidates if getattr(item, "isloopback", False)),
                    None,
                )
        if loopback is None:
            raise RuntimeError("no loopback playback device")
        self._recorder = loopback.recorder(samplerate=SAMPLE_RATE, channels=CHANNELS)
        self._recorder.__enter__()
        self._closed = False

    def read_pcm(self) -> bytes:
        if self._recorder is None:
            raise RuntimeError("audio capture is not open")
        import numpy as np

        data = self._recorder.record(numframes=FRAME_SAMPLES)
        samples = np.asarray(data, dtype=np.float32)
        if samples.ndim == 1:
            samples = np.repeat(samples[:, None], CHANNELS, axis=1)
        elif samples.shape[1] == 1:
            samples = np.repeat(samples, CHANNELS, axis=1)
        elif samples.shape[1] > CHANNELS:
            samples = samples[:, :CHANNELS]
        if samples.shape[0] < FRAME_SAMPLES:
            pad = np.zeros(
                (FRAME_SAMPLES - samples.shape[0], CHANNELS), dtype=np.float32
            )
            samples = np.concatenate((samples, pad), axis=0)
        elif samples.shape[0] > FRAME_SAMPLES:
            samples = samples[:FRAME_SAMPLES]
        pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        return bytes(pcm)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        recorder = self._recorder
        self._recorder = None
        if recorder is not None:
            try:
                recorder.__exit__(None, None, None)
            except Exception:
                LOGGER.debug("wasapi close failed", exc_info=True)
