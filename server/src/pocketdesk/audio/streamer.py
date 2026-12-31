"""Bounded-buffer system audio streamer for one active session."""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pocketdesk.audio.base import (
    CHANNELS,
    FRAME_MS,
    MAX_QUEUED_FRAMES,
    SAMPLE_RATE,
    AudioBackend,
    AudioCapture,
    AudioEncoder,
)
from pocketdesk.protocol.codec import encode_audio_frame
from pocketdesk.protocol.messages import AudioStart, encode_message, error
from pocketdesk.protocol.server_messages import AudioStarted, AudioStopped

if TYPE_CHECKING:
    from pocketdesk.config import Settings
    from pocketdesk.transport.session import Session

LOGGER = logging.getLogger("pocketdesk.audio.streamer")


@dataclass(frozen=True)
class _AudioFrame:
    sequence: int
    data: bytes


@dataclass
class _StreamState:
    session: Session
    queue: asyncio.Queue[_AudioFrame | None]
    stop: threading.Event
    thread: threading.Thread | None = None
    sender: asyncio.Task[None] | None = None
    capture: AudioCapture | None = None
    encoder: AudioEncoder | None = None


class AudioStreamHandler:
    """Capture/encode system audio once and stream it to the requesting phone.

    The capture/encode loop runs in a daemon thread so it never blocks input,
    screen or file handling. Frames go through a small bounded asyncio queue;
    overflow drops the oldest audio to keep latency bounded (under 200 ms).
    """

    def __init__(self, settings: Settings, backend: AudioBackend | None) -> None:
        self.settings = settings
        self._backend = backend
        self._active: _StreamState | None = None

    @property
    def active(self) -> bool:
        return self._active is not None

    async def start(self, session: Session, _message: AudioStart | None = None) -> None:
        ws = session.ws
        if self._backend is None:
            await ws.send_str(
                encode_message(error("not_available", "audio streaming is unavailable"))
            )
            return
        if self._active is not None:
            if self._active.session is session:
                await self.stop(session, notify=False)
            else:
                await ws.send_str(
                    encode_message(
                        error("not_available", "audio stream already in use")
                    )
                )
                return
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[_AudioFrame | None] = asyncio.Queue(
            maxsize=MAX_QUEUED_FRAMES
        )
        state = _StreamState(session=session, queue=queue, stop=threading.Event())
        self._active = state
        opened: asyncio.Future[BaseException | None] = loop.create_future()
        thread = threading.Thread(
            target=self._worker,
            args=(state, opened, loop),
            daemon=True,
            name="pocketdesk-audio-capture",
        )
        state.thread = thread
        thread.start()
        try:
            failure = await asyncio.wait_for(opened, timeout=5.0)
        except TimeoutError:
            failure = TimeoutError("audio capture start timed out")
        if failure is not None:
            LOGGER.warning(
                "audio start failed: %s: %s", type(failure).__name__, failure
            )
            await self._shutdown(state)
            if self._active is state:
                self._active = None
            if not ws.closed:
                msg = (
                    "No active playback device on PC. Connect speakers or headphones and try again."
                    if "playback device" in str(failure).lower()
                    else "audio capture failed"
                )
                await ws.send_str(encode_message(error("not_available", msg)))
            return
        state.sender = loop.create_task(self._send_loop(state))
        await ws.send_str(
            encode_message(
                AudioStarted(
                    codec="opus",
                    sample_rate=SAMPLE_RATE,
                    channels=CHANNELS,
                    frame_ms=FRAME_MS,
                )
            )
        )

    async def stop(
        self,
        session: Session,
        *,
        notify: bool = False,
        reason: str = "stopped",
    ) -> bool:
        state = self._active
        if state is None or state.session is not session:
            return False
        self._active = None
        await self._shutdown(state)
        if notify and not session.ws.closed:
            try:
                await session.ws.send_str(encode_message(AudioStopped(reason=reason)))
            except Exception:
                LOGGER.debug("audio stopped push failed", exc_info=True)
        return True

    async def stop_all(self, *, notify: bool = False, reason: str = "stopped") -> None:
        state = self._active
        if state is not None:
            await self.stop(state.session, notify=notify, reason=reason)

    async def cleanup(self, session: Session) -> None:
        await self.stop(session, notify=False)

    async def _shutdown(self, state: _StreamState) -> None:
        state.stop.set()
        sender = state.sender
        state.sender = None
        if sender is not None and not sender.done():
            sender.cancel()
            try:
                await sender
            except asyncio.CancelledError:
                pass
            except Exception:
                LOGGER.debug("audio sender stop failed", exc_info=True)
        thread = state.thread
        state.thread = None
        if thread is not None and thread.is_alive():
            await asyncio.to_thread(thread.join, 0.5)
            if thread.is_alive():
                capture = state.capture
                if capture is not None:
                    try:
                        capture.close()
                    except Exception:
                        LOGGER.debug("audio capture close failed", exc_info=True)
                await asyncio.to_thread(thread.join, 0.5)
        if thread is not None and thread.is_alive():
            LOGGER.warning("audio capture thread did not stop in time")

    def _worker(
        self,
        state: _StreamState,
        opened: asyncio.Future[BaseException | None],
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        capture: AudioCapture | None = None
        try:
            assert self._backend is not None
            capture = self._backend.capture()
            encoder = self._backend.encoder()
            state.capture = capture
            state.encoder = encoder
            capture.open()
            self._resolve_opened(loop, opened, None)
            sequence = 0
            while not state.stop.is_set():
                pcm = capture.read_pcm()
                if state.stop.is_set():
                    break
                packet = encoder.encode(pcm)
                if not packet:
                    continue
                sequence += 1
                self._schedule_frame(
                    loop, state, _AudioFrame(sequence=sequence, data=bytes(packet))
                )
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            if not opened.done():
                self._resolve_opened(loop, opened, exc)
            else:
                self._schedule_failure(loop, state, exc)
        finally:
            if capture is not None:
                try:
                    capture.close()
                except Exception:
                    LOGGER.debug("audio capture close failed", exc_info=True)

    @staticmethod
    def _resolve_opened(
        loop: asyncio.AbstractEventLoop,
        opened: asyncio.Future[BaseException | None],
        failure: BaseException | None,
    ) -> None:
        def resolve() -> None:
            if not opened.done():
                opened.set_result(failure)

        try:
            loop.call_soon_threadsafe(resolve)
        except RuntimeError:
            pass

    def _schedule_frame(
        self,
        loop: asyncio.AbstractEventLoop,
        state: _StreamState,
        frame: _AudioFrame,
    ) -> None:
        try:
            loop.call_soon_threadsafe(self._enqueue, state, frame)
        except RuntimeError:
            pass

    def _enqueue(self, state: _StreamState, frame: _AudioFrame) -> None:
        if self._active is not state or state.stop.is_set():
            return
        try:
            state.queue.put_nowait(frame)
        except asyncio.QueueFull:
            # Drop the oldest queued audio so latency stays bounded.
            try:
                state.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                state.queue.put_nowait(frame)
            except asyncio.QueueFull:
                pass

    def _schedule_failure(
        self,
        loop: asyncio.AbstractEventLoop,
        state: _StreamState,
        exc: BaseException,
    ) -> None:
        def fail() -> None:
            if self._active is not state:
                return
            LOGGER.warning("audio capture stopped: %s", type(exc).__name__)
            loop.create_task(self.stop(state.session, notify=True, reason="error"))

        try:
            loop.call_soon_threadsafe(fail)
        except RuntimeError:
            pass

    async def _send_loop(self, state: _StreamState) -> None:
        ws = state.session.ws
        try:
            while not state.stop.is_set():
                frame = await state.queue.get()
                if frame is None or state.stop.is_set():
                    break
                if ws.closed:
                    break
                await ws.send_bytes(encode_audio_frame(frame.sequence, frame.data))
        except asyncio.CancelledError:
            raise
        except Exception:
            LOGGER.debug("audio send failed", exc_info=True)
        finally:
            if self._active is state and not state.stop.is_set():
                try:
                    asyncio.get_running_loop().create_task(
                        self.stop(state.session, notify=False)
                    )
                except RuntimeError:
                    pass
