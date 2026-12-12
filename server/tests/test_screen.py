"""Tests for screen streaming, tap_abs and the screen rate bucket."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import decode_screen_frame
from pocketdesk.screen.capture import CapturedFrame, ScreenError
from pocketdesk.screen.streamer import ScreenSettings, ScreenStreamer
from pocketdesk.transport.discovery import Discovery


class FakeScreen:
    def __init__(self, monitors: int = 1, jpeg: bytes = b"\xff\xd8fake") -> None:
        self.monitors = monitors
        self.jpeg = jpeg
        self.calls: list[tuple[int, float, int]] = []
        self.closed = False

    def capture(self, monitor: int, scale: float, quality: int) -> CapturedFrame:
        self.calls.append((monitor, scale, quality))
        if monitor < 1 or monitor > self.monitors:
            raise ScreenError("monitor out of range")
        width = 320
        height = 180
        left = (monitor - 1) * width
        return CapturedFrame(
            jpeg=self.jpeg,
            width=max(1, round(width * scale)),
            height=max(1, round(height * scale)),
            left=left,
            top=0,
            monitor_width=width,
            monitor_height=height,
            desktop_width=width * self.monitors,
            desktop_height=height,
            monitors=self.monitors,
        )

    def close(self) -> None:
        self.closed = True


def make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    screen_source: FakeScreen | None,
    **kwargs: object,
) -> PocketDeskServer:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    return PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=screen_source,
        web_dir=Path(__file__).parents[1] / "web",
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.fixture
async def client() -> AsyncIterator[ClientSession]:
    async with aiohttp.ClientSession() as session:
        yield session


def url(server: PocketDeskServer, path: str = "") -> str:
    return f"https://127.0.0.1:{server.port}{path}"


async def pair_token(client: ClientSession, server: PocketDeskServer) -> str:
    response = await client.post(
        url(server, "/pair"),
        json={"code": server.pairing.current_code(), "device": "Pixel 8"},
        ssl=False,
    )
    assert response.status == 200, await response.text()
    return str((await response.json())["token"])


async def auth_ws(
    client: ClientSession, server: PocketDeskServer, token: str
) -> tuple[aiohttp.ClientWebSocketResponse, dict[str, object]]:
    ws = await client.ws_connect(url(server, "/ws"), ssl=False)
    await ws.send_str(
        json.dumps({"t": "hello", "v": 1, "token": token, "device": "Pixel 8"})
    )
    reply = await ws.receive_json()
    assert isinstance(reply, dict)
    return ws, reply


async def receive_text(
    ws: aiohttp.ClientWebSocketResponse, message_type: str
) -> dict[str, object]:
    while True:
        message = await asyncio.wait_for(ws.receive(), timeout=2.0)
        if message.type is WSMsgType.TEXT:
            payload = json.loads(message.data)
            if payload.get("t") == message_type:
                return payload
        if message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
            raise AssertionError(f"closed before {message_type}")


@pytest.mark.asyncio
async def test_streamer_sends_info_and_frames() -> None:
    source = FakeScreen()
    infos: list[object] = []
    frames: list[bytes] = []
    errors: list[tuple[str, str]] = []
    geometry: list[tuple[int, int, int, int]] = []

    async def send_info(info: object) -> None:
        infos.append(info)

    async def send_frame(frame: bytes) -> None:
        frames.append(frame)

    async def send_error(code: str, text: str) -> None:
        errors.append((code, text))

    streamer = ScreenStreamer(
        source,
        ScreenSettings(fps=30, quality=60, scale=0.5, monitor=1),
        send_info,
        send_frame,
        send_error,
        geometry.append,
    )
    await streamer.start()
    for _ in range(50):
        if len(frames) >= 2:
            break
        await asyncio.sleep(0.01)
    streamer.ack(0)
    await streamer.stop()

    assert infos
    info = infos[0]
    assert info.w == 320  # type: ignore[attr-defined]
    assert info.h == 180  # type: ignore[attr-defined]
    assert info.sw == 160  # type: ignore[attr-defined]
    assert info.sh == 90  # type: ignore[attr-defined]
    assert info.monitors == 1  # type: ignore[attr-defined]
    assert geometry == [(0, 0, 320, 180)]
    assert len(frames) >= 2
    decoded = decode_screen_frame(frames[0])
    assert decoded is not None
    sequence, width, height, jpeg = decoded
    assert sequence == 0
    assert (width, height) == (160, 90)
    assert jpeg == source.jpeg
    assert errors == []
    assert source.closed is True


@pytest.mark.asyncio
async def test_streamer_rejects_bad_monitor() -> None:
    source = FakeScreen(monitors=1)

    async def noop_info(info: object) -> None:
        return None

    async def noop_frame(frame: bytes) -> None:
        return None

    async def noop_error(code: str, text: str) -> None:
        return None

    streamer = ScreenStreamer(
        source,
        ScreenSettings(monitor=2),
        noop_info,
        noop_frame,
        noop_error,
        lambda rect: None,
    )
    with pytest.raises(ScreenError):
        await streamer.start()
    await streamer.stop()


def test_adaptive_quality_drops_and_recovers() -> None:
    async def noop_info(info: object) -> None:
        return None

    async def noop_frame(frame: bytes) -> None:
        return None

    async def noop_error(code: str, text: str) -> None:
        return None

    streamer = ScreenStreamer(
        FakeScreen(),
        ScreenSettings(fps=15, quality=60, scale=0.5, monitor=1),
        noop_info,
        noop_frame,
        noop_error,
        lambda rect: None,
    )
    streamer._last_sent = 10
    streamer._last_acked = 0
    streamer._adapt(1.0)
    assert streamer._quality == 50
    assert streamer._fps == 10

    streamer._last_acked = 10
    streamer._good_since = None
    streamer._adapt(2.0)
    streamer._adapt(5.1)
    assert streamer._quality == 55
    assert streamer._fps == 15


async def test_streamer_rejects_oversized_jpeg() -> None:
    source = FakeScreen(jpeg=b"x" * 65_537)

    async def noop_info(info: object) -> None:
        return None

    async def noop_frame(frame: bytes) -> None:
        return None

    async def noop_error(code: str, text: str) -> None:
        return None

    streamer = ScreenStreamer(
        source,
        ScreenSettings(quality=60, scale=0.5),
        noop_info,
        noop_frame,
        noop_error,
        lambda rect: None,
    )
    with pytest.raises(ScreenError):
        await streamer.start()
    await streamer.stop()


async def test_screen_start_stream_info_and_tap_abs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    source = FakeScreen()
    instance = make_server(tmp_path, monkeypatch, source)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, reply = await auth_ws(client, instance, token)
        assert "screen" in reply["caps"]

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
        info = await receive_text(ws, "screen_info")
        assert info["sw"] == 160
        assert info["sh"] == 90
        assert info["monitors"] == 1

        frame = await asyncio.wait_for(ws.receive(), timeout=2.0)
        assert frame.type is WSMsgType.BINARY
        decoded = decode_screen_frame(frame.data)
        assert decoded is not None
        sequence, width, height, _ = decoded
        assert (width, height) == (160, 90)

        await ws.send_str(json.dumps({"t": "screen_ack", "seq": sequence}))
        await ws.send_str(json.dumps({"t": "tap_abs", "x": 0.5, "y": 0.5}))
        await asyncio.sleep(0.05)

        calls = instance.injectors.mouse.calls
        assert ("set_screen_rect", 0, 0, 320, 180) in calls
        assert ("tap_abs", 0.5, 0.5, "left") in calls

        await ws.send_str(json.dumps({"t": "screen_stop"}))
        await ws.close()
    finally:
        await instance.stop()


async def test_screen_update_reemits_info(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    source = FakeScreen(monitors=2)
    instance = make_server(tmp_path, monkeypatch, source)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        await ws.send_str(json.dumps({"t": "screen_start"}))
        await receive_text(ws, "screen_info")

        await ws.send_str(
            json.dumps({"t": "screen_update", "monitor": 2, "scale": 1.0})
        )
        info = await receive_text(ws, "screen_info")
        assert info["mx"] == 320
        assert info["mw"] == 320
        assert info["sw"] == 320
        assert info["sh"] == 180
        await ws.close()
    finally:
        await instance.stop()


async def test_screen_start_without_source_is_not_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch, None)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, reply = await auth_ws(client, instance, token)
        assert "screen" not in reply["caps"]
        await ws.send_str(json.dumps({"t": "screen_start"}))
        assert (await ws.receive_json())["code"] == "not_available"
        await ws.close()
    finally:
        await instance.stop()


async def test_screen_rate_limit_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch, FakeScreen())
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        for _ in range(61):
            await ws.send_str(json.dumps({"t": "screen_ack", "seq": 0}))
        assert (await ws.receive_json())["code"] == "rate_limited"
        await ws.close()
    finally:
        await instance.stop()
