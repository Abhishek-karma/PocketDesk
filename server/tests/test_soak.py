"""Opt-in R11 stream soak: input mixed into a continuous screen stream.

Run with an explicit duration (default skips in normal test runs):

    POCKETDESK_SOAK_SECONDS=1800 .venv/bin/python -m pytest tests/test_soak.py -s

The test fails on server ERROR logs, a stuck held button/key, a stalled
stream, or RSS growth above 10% after the warm-up window.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import decode_screen_frame
from pocketdesk.screen.capture import CapturedFrame, RawCapture
from pocketdesk.transport.discovery import Discovery

JPEG = b"\xff\xd8" + b"x" * 40_000 + b"\xff\xd9"
WARMUP_S = 60.0


class SoakScreen:
    """Changing one-monitor capture source with a realistic JPEG size."""

    def __init__(self) -> None:
        self._tick = 0
        self.grabs = 0

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        self._tick += 1
        self.grabs += 1
        width, height = 320, 180
        value = (self._tick * 97) % 256
        return RawCapture(
            bgra=bytes([value, value, value, 255]) * (width * height),
            width=width,
            height=height,
            left=0,
            top=0,
            monitor_width=width,
            monitor_height=height,
            desktop_width=width,
            desktop_height=height,
            monitors=1,
        )

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        return CapturedFrame(
            jpeg=JPEG,
            width=max(1, round(raw.width * scale)),
            height=max(1, round(raw.height * scale)),
            left=raw.left,
            top=raw.top,
            monitor_width=raw.monitor_width,
            monitor_height=raw.monitor_height,
            desktop_width=raw.desktop_width,
            desktop_height=raw.desktop_height,
            monitors=raw.monitors,
        )

    def close(self) -> None:
        return None


def _windows_rss_bytes() -> int:
    import ctypes

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    try:
        kernel32 = ctypes.WinDLL("kernel32")
        psapi = ctypes.WinDLL("psapi")
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_ProcessMemoryCounters),
            ctypes.c_ulong,
        ]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if psapi.GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            return int(counters.WorkingSetSize)
    except (AttributeError, OSError):
        return 0
    return 0


def _rss_bytes() -> int:
    try:
        with open("/proc/self/statm", encoding="ascii") as handle:
            pages = int(handle.read().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, AttributeError, ValueError):
        pass
    if sys.platform == "win32":
        return _windows_rss_bytes()
    return 0


def _cpu_seconds() -> float:
    return time.process_time()


def _server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, screen: SoakScreen
) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="SOAK-PC",
        pairing_global_rate_per_min=1000,
    )
    return PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=screen,
        web_dir=Path(__file__).parents[1] / "web",
    )


async def _auth(
    client: ClientSession, server: PocketDeskServer
) -> aiohttp.ClientWebSocketResponse:
    base = f"https://127.0.0.1:{server.port}"
    response = await client.post(
        f"{base}/pair",
        json={"code": server.pairing.current_code(), "device": "Soak Phone"},
        ssl=False,
    )
    assert response.status == 200, await response.text()
    token = str((await response.json())["token"])
    ws = await client.ws_connect(f"{base}/ws", ssl=False)
    await ws.receive_json()  # challenge
    await ws.send_str(
        json.dumps({"t": "hello", "v": 1, "token": token, "device": "Soak Phone"})
    )
    reply = await ws.receive_json()
    assert reply["t"] == "hello_ok"
    return ws


@pytest.mark.asyncio
async def test_stream_soak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    duration = float(os.environ.get("POCKETDESK_SOAK_SECONDS", "0"))
    if duration <= 0:
        pytest.skip("set POCKETDESK_SOAK_SECONDS to run the soak")
    caplog.set_level(logging.ERROR, logger="pocketdesk")

    screen = SoakScreen()
    server = _server(tmp_path, monkeypatch, screen)
    await server.start()
    errors: list[object] = []
    frames = 0
    last_frame_at = 0.0
    try:
        async with aiohttp.ClientSession() as client:
            ws = await _auth(client, server)
            await ws.send_str(
                json.dumps(
                    {
                        "t": "screen_start",
                        "fps": 15,
                        "quality": 60,
                        "scale": 0.5,
                        "monitor": 1,
                    }
                )
            )

            async def receive() -> None:
                nonlocal frames, last_frame_at
                while True:
                    message = await ws.receive()
                    if message.type is WSMsgType.BINARY:
                        decoded = decode_screen_frame(message.data)
                        assert decoded is not None
                        frames += 1
                        last_frame_at = time.monotonic()
                        await ws.send_str(
                            json.dumps({"t": "screen_ack", "seq": decoded[0]})
                        )
                    elif message.type is WSMsgType.TEXT:
                        payload = json.loads(message.data)
                        if payload.get("t") == "error":
                            errors.append(payload)
                    elif message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                        return

            receiver = asyncio.create_task(receive())
            start = time.monotonic()
            cpu_start = _cpu_seconds()
            warmup = min(WARMUP_S, max(1.0, duration / 10))
            baseline = 0
            peak = 0
            step = 0
            while time.monotonic() - start < duration:
                step += 1
                x = (step % 100) / 100.0
                if step % 4 == 0:
                    pointer = [
                        {
                            "t": "pointer_abs",
                            "a": "down",
                            "x": x,
                            "y": 0.5,
                            "b": "left",
                        },
                        {
                            "t": "pointer_abs",
                            "a": "move",
                            "x": x,
                            "y": 0.6,
                            "b": "left",
                        },
                        {"t": "pointer_abs", "a": "up", "x": x, "y": 0.6, "b": "left"},
                        {"t": "key", "k": "a", "a": "down"},
                        {"t": "key", "k": "a", "a": "up"},
                        {"t": "tap_abs", "x": x, "y": 0.5},
                    ]
                else:
                    pointer = [
                        {"t": "move", "dx": 3, "dy": 2},
                        {"t": "click", "b": "left", "n": 1},
                    ]
                for item in pointer:
                    await ws.send_str(json.dumps(item))
                if step % 20 == 0:
                    await ws.send_str(json.dumps({"t": "ping", "n": step}))
                await asyncio.sleep(0.25)

                elapsed = time.monotonic() - start
                rss = _rss_bytes()
                if elapsed >= warmup and baseline == 0:
                    baseline = rss
                if elapsed >= warmup:
                    peak = max(peak, rss)
                if last_frame_at and time.monotonic() - last_frame_at > 10.0:
                    raise AssertionError("screen stream stalled for more than 10 s")

            elapsed = time.monotonic() - start
            cpu = _cpu_seconds() - cpu_start
            final_rss = _rss_bytes()

            await ws.send_str(json.dumps({"t": "screen_stop"}))
            await asyncio.sleep(0.5)
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)
            await ws.close()

        sessions = server.ws_server._registry.sessions()
        assert all(
            not session.held_buttons
            and not session.held_keys
            and session.screen.held_pointer is None
            for session in sessions
        )
        # The stopped session releases the drag; no input stayed held.
        assert server.injectors.mouse.calls  # type: ignore[attr-defined]
        downs = [
            call
            for call in server.injectors.mouse.calls  # type: ignore[attr-defined]
            if call[0] == "pointer_abs" and call[1] == "down"
        ]
        ups = [
            call
            for call in server.injectors.mouse.calls  # type: ignore[attr-defined]
            if call[0] == "pointer_abs" and call[1] == "up"
        ]
        assert len(downs) == len(ups)

        growth = (final_rss - baseline) / baseline if baseline else 0.0
        peak_growth = (peak - baseline) / baseline if baseline else 0.0
        print(
            f"\nSOAK duration={elapsed:.1f}s frames={frames} fps={frames / elapsed:.1f} "
            f"rss_start={baseline / 1048576:.1f}MiB rss_end={final_rss / 1048576:.1f}MiB "
            f"rss_peak={peak / 1048576:.1f}MiB growth={growth:.1%} "
            f"peak_growth={peak_growth:.1%} cpu={cpu:.1f}s "
            f"({cpu / elapsed:.1%} of one core) errors={len(errors)} "
            f"server_error_logs={len(caplog.records)}"
        )
        assert not errors, errors
        assert not caplog.records, [record.getMessage() for record in caplog.records]
        assert frames > elapsed * 2, f"too few frames: {frames} in {elapsed:.1f}s"
        assert growth < 0.10, f"RSS grew {growth:.1%} after warm-up"
    finally:
        await server.stop()
