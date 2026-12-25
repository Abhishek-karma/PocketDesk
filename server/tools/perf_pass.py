"""M8 performance pass: idle/static desktop and synthetic 1080p encoding.

Run from server/ with the venv Python:

    .venv/Scripts/python.exe tools/perf_pass.py

Uses the real mss capture for static-desktop idle measurements and a synthetic
changing 1920x1080 source to measure the JPEG encode cost at Balanced and
Sharp presets. No input is injected.
"""

from __future__ import annotations

import asyncio
import io
import time

from PIL import Image

from pocketdesk.screen.capture import (
    CapturedFrame,
    RawCapture,
    build_screen_source,
)
from pocketdesk.screen.streamer import ScreenSettings, ScreenStreamer


class Changing1080:
    """Synthetic 1920x1080 BGRA frames that change every grab."""

    def __init__(self) -> None:
        self.tick = 0

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        self.tick += 1
        width, height = 1920, 1080
        value = (self.tick * 37) % 256
        row = bytes([value, (value * 3) % 256, (value * 7) % 256, 255]) * width
        return RawCapture(
            bgra=row * height,
            width=width,
            height=height,
            left=0,
            top=0,
            monitor_width=width,
            monitor_height=height,
            desktop_width=width,
            desktop_height=height,
            monitors=1,
            cursor=(100, 100),
        )

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        image = Image.frombuffer(
            "RGB", (raw.width, raw.height), raw.bgra, "raw", "BGRX", 0, 1
        )
        width = max(1, round(raw.width * scale))
        height = max(1, round(raw.height * scale))
        resampling = Image.Resampling.BOX if scale <= 0.5 else Image.Resampling.BILINEAR
        image = image.resize((width, height), resampling)
        buffer = io.BytesIO()
        image.save(
            buffer, format="JPEG", quality=int(quality), optimize=False, subsampling=2
        )
        return CapturedFrame(
            jpeg=buffer.getvalue(),
            width=width,
            height=height,
            left=raw.left,
            top=raw.top,
            monitor_width=raw.monitor_width,
            monitor_height=raw.monitor_height,
            desktop_width=raw.desktop_width,
            desktop_height=raw.desktop_height,
            monitors=raw.monitors,
        )

    def close(self) -> None:
        pass


async def measure_streamer(
    source: object,
    settings: ScreenSettings,
    seconds: float,
    settle: float = 0.0,
) -> dict[str, float]:
    frames = 0
    total_bytes = 0
    measuring = False
    streamer: ScreenStreamer

    async def noop_info(_info: object) -> None:
        return None

    async def send_frame(frame: bytes) -> None:
        nonlocal frames, total_bytes
        sequence = int.from_bytes(frame[1:5], "big")
        streamer.ack(sequence)
        if measuring:
            frames += 1
            total_bytes += len(frame)

    async def noop_error(code: str, text: str) -> None:
        return None

    streamer = ScreenStreamer(
        source,  # type: ignore[arg-type]
        settings,
        noop_info,
        send_frame,
        noop_error,
        lambda rect: None,
        capture_cursor=True,
    )
    await streamer.start()
    if settle > 0:
        await asyncio.sleep(settle)
    measuring = True
    start_cpu = time.process_time()
    start = time.perf_counter()
    await asyncio.sleep(seconds)
    wall = time.perf_counter() - start
    cpu = time.process_time() - start_cpu
    measuring = False
    await streamer.stop()
    fps = frames / wall
    return {
        "fps": round(fps, 1),
        "frames": float(frames),
        "avg_kb": round(total_bytes / max(frames, 1) / 1000, 1),
        "cpu_one_core": round((cpu / wall) * 100.0, 1),
        "seconds": round(wall, 1),
    }


async def idle_cpu(seconds: float) -> float:
    start_cpu = time.process_time()
    start = time.perf_counter()
    await asyncio.sleep(seconds)
    return round(
        ((time.process_time() - start_cpu) / (time.perf_counter() - start)) * 100.0, 2
    )


async def main() -> None:
    idle = await idle_cpu(8.0)
    print(f"idle_cpu_one_core_percent={idle}")

    source = build_screen_source()
    if source is not None:
        static = source
        balanced = await measure_streamer(
            static,
            ScreenSettings(fps=15, quality=60, scale=0.5, monitor=1),
            8.0,
            settle=12.0,
        )
        print("static_desktop_balanced=", balanced)
        sharp = await measure_streamer(
            static,
            ScreenSettings(fps=20, quality=80, scale=0.75, monitor=1),
            8.0,
            settle=12.0,
        )
        print("static_desktop_sharp=", sharp)
        source.close()
    else:
        print("real screen capture unavailable; skipping static desktop")

    synthetic = Changing1080()
    synthetic_balanced = await measure_streamer(
        synthetic, ScreenSettings(fps=15, quality=60, scale=0.5, monitor=1), 8.0
    )
    print("synthetic_changing_balanced=", synthetic_balanced)
    synthetic_sharp = await measure_streamer(
        synthetic, ScreenSettings(fps=20, quality=80, scale=0.75, monitor=1), 8.0
    )
    print("synthetic_changing_sharp=", synthetic_sharp)


if __name__ == "__main__":
    asyncio.run(main())
