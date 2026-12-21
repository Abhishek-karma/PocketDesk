"""Tests for screen streaming, tap_abs, pointer_abs and the screen buckets."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.protocol.codec import MAX_SCREEN_JPEG_BYTES, decode_screen_frame
from pocketdesk.screen.capture import (
    CapturedFrame,
    MonitorError,
    RawCapture,
    ScreenError,
)
from pocketdesk.screen.streamer import ScreenSettings, ScreenStreamer
from pocketdesk.transport.discovery import Discovery
from pocketdesk.transport.ws_server import screen_send_buffer_size


class FakeScreen:
    def __init__(
        self,
        monitors: int = 1,
        jpeg: bytes = b"\xff\xd8fake",
        changing: bool = False,
    ) -> None:
        self.monitors = monitors
        self.jpeg = jpeg
        self.changing = changing
        self.calls: list[tuple[int, float, int]] = []
        self.grab_calls: list[tuple[int, bool]] = []
        self.encode_calls: list[tuple[float, int]] = []
        self.closed = False
        self._tick = 0
        self.cursor: tuple[int, int] | None = None
        self.bgra_override: bytes | None = None

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        self.grab_calls.append((monitor, with_cursor))
        if monitor < 1 or monitor > self.monitors:
            raise MonitorError("monitor out of range")
        self._tick += 1
        width = 320
        height = 180
        left = (monitor - 1) * width
        if self.bgra_override is not None:
            bgra = self.bgra_override
        else:
            value = (self._tick * 97) % 256 if self.changing else 32
            bgra = bytes([value, value, value, 255]) * (width * height)
        return RawCapture(
            bgra=bgra,
            width=width,
            height=height,
            left=left,
            top=0,
            monitor_width=width,
            monitor_height=height,
            desktop_width=width * self.monitors,
            desktop_height=height,
            monitors=self.monitors,
            cursor=self.cursor,
        )

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        self.encode_calls.append((scale, quality))
        self.calls.append((0, scale, quality))
        return CapturedFrame(
            jpeg=self.jpeg,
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
        **kwargs,  # type: ignore[arg-type]
    )
    return PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=screen_source,
        web_dir=Path(__file__).parents[1] / "web",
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
    await ws.receive_json()  # challenge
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


async def receive_reply(ws: aiohttp.ClientWebSocketResponse) -> dict[str, object]:
    """Read the next text reply, skipping binary screen frames."""
    while True:
        message = await asyncio.wait_for(ws.receive(), timeout=2.0)
        if message.type is WSMsgType.TEXT:
            return json.loads(message.data)
        if message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
            raise AssertionError("closed before text reply")


async def wait_for_call(
    calls: list[tuple[object, ...]],
    predicate: Callable[[tuple[object, ...]], bool],
    timeout: float = 2.0,
) -> tuple[object, ...]:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        for call in list(calls):
            if predicate(call):
                return call
        await asyncio.sleep(0.01)
    raise AssertionError(f"call not observed: {calls!r}")


async def start_stream(ws: aiohttp.ClientWebSocketResponse, monitor: int = 1) -> None:
    await ws.send_str(
        json.dumps(
            {
                "t": "screen_start",
                "fps": 15,
                "quality": 60,
                "scale": 0.5,
                "monitor": monitor,
            }
        )
    )
    await receive_text(ws, "screen_info")
    frame = await asyncio.wait_for(ws.receive(), timeout=2.0)
    assert frame.type is WSMsgType.BINARY
    decoded = decode_screen_frame(frame.data)
    assert decoded is not None


@pytest.mark.asyncio
async def test_streamer_sends_info_and_frames() -> None:
    source = FakeScreen(changing=True)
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
    assert source.grab_calls[0] == (1, True)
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


@pytest.mark.asyncio
async def test_streamer_skips_static_frames_and_sends_on_change() -> None:
    source = FakeScreen(changing=False)
    frames: list[bytes] = []

    async def noop_info(info: object) -> None:
        return None

    async def send_frame(frame: bytes) -> None:
        frames.append(frame)

    async def noop_error(code: str, text: str) -> None:
        return None

    streamer = ScreenStreamer(
        source,
        ScreenSettings(fps=30, quality=60, scale=0.5, monitor=1),
        noop_info,
        send_frame,
        noop_error,
        lambda rect: None,
    )
    await streamer.start()
    await asyncio.sleep(0.15)
    assert len(frames) == 1
    source.changing = True
    for _ in range(100):
        if len(frames) >= 2:
            break
        await asyncio.sleep(0.01)
    assert len(frames) >= 2
    await streamer.stop()


@pytest.mark.asyncio
async def test_streamer_cursor_capture_flag() -> None:
    source = FakeScreen()

    async def noop_info(info: object) -> None:
        return None

    async def noop_frame(frame: bytes) -> None:
        return None

    async def noop_error(code: str, text: str) -> None:
        return None

    streamer = ScreenStreamer(
        source,
        ScreenSettings(fps=15, quality=60, scale=0.5, monitor=1),
        noop_info,
        noop_frame,
        noop_error,
        lambda rect: None,
        capture_cursor=False,
    )
    await streamer.start()
    await streamer.stop()
    assert source.grab_calls[0] == (1, False)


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
    source = FakeScreen(jpeg=b"x" * (MAX_SCREEN_JPEG_BYTES + 1))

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


async def test_streamer_accepts_sharp_sized_jpeg() -> None:
    # Larger than the old 65,536 B chunk cap; must fit the 512 KiB screen cap.
    jpeg = b"\xff\xd8" + b"x" * 100_000
    source = FakeScreen(jpeg=jpeg)
    frames: list[bytes] = []

    async def noop_info(info: object) -> None:
        return None

    async def send_frame(frame: bytes) -> None:
        frames.append(frame)

    async def noop_error(code: str, text: str) -> None:
        return None

    streamer = ScreenStreamer(
        source,
        ScreenSettings(quality=80, scale=0.75),
        noop_info,
        send_frame,
        noop_error,
        lambda rect: None,
    )
    try:
        await streamer.start()
        assert len(frames) == 1
        decoded = decode_screen_frame(frames[0])
        assert decoded is not None
        assert decoded[3] == jpeg
    finally:
        await streamer.stop()


async def test_streamer_update_rejects_bad_monitor() -> None:
    source = FakeScreen(monitors=1)
    errors: list[tuple[str, str]] = []

    async def noop_info(info: object) -> None:
        return None

    async def noop_frame(frame: bytes) -> None:
        return None

    async def send_error(code: str, text: str) -> None:
        errors.append((code, text))

    streamer = ScreenStreamer(
        source,
        ScreenSettings(),
        noop_info,
        noop_frame,
        send_error,
        lambda rect: None,
    )
    try:
        await streamer.start()
        applied = await streamer.update(monitor=2)
        assert applied is False
        assert errors == [("bad_message", "monitor out of range")]
        assert streamer.settings_monitor == 1
    finally:
        await streamer.stop()


def test_screen_send_buffer_size_reads_transport() -> None:
    class FakeTransport:
        def get_write_buffer_size(self) -> int:
            return 1234

    writer = SimpleNamespace(transport=FakeTransport())
    ws = SimpleNamespace(_writer=writer)
    assert screen_send_buffer_size(ws) == 1234  # type: ignore[arg-type]
    assert screen_send_buffer_size(SimpleNamespace(_writer=None)) == 0  # type: ignore[arg-type]
    assert screen_send_buffer_size(SimpleNamespace()) == 0  # type: ignore[arg-type]


async def test_screen_start_out_of_range_monitor_is_bad_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch, FakeScreen(monitors=1))
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        await ws.send_str(json.dumps({"t": "screen_start", "monitor": 2}))
        assert (await receive_reply(ws))["code"] == "bad_message"
        await ws.close()
    finally:
        await instance.stop()


async def test_screen_update_bad_monitor_keeps_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    source = FakeScreen(monitors=2)
    instance = make_server(tmp_path, monkeypatch, source)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        await start_stream(ws, monitor=1)
        await ws.send_str(json.dumps({"t": "screen_update", "monitor": 3}))
        assert (await receive_reply(ws))["code"] == "bad_message"
        await ws.send_str(json.dumps({"t": "tap_abs", "x": 0.5, "y": 0.5}))
        call = await wait_for_call(
            instance.injectors.mouse.calls,
            lambda item: item[0] == "tap_abs",
        )
        assert call == ("tap_abs", 0.5, 0.5, "left", (0, 0, 320, 180))
        await ws.close()
    finally:
        await instance.stop()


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
        await start_stream(ws)
        await ws.send_str(json.dumps({"t": "screen_ack", "seq": 0}))
        await ws.send_str(json.dumps({"t": "tap_abs", "x": 0.5, "y": 0.5}))
        call = await wait_for_call(
            instance.injectors.mouse.calls,
            lambda item: item[0] == "tap_abs",
        )
        assert call == ("tap_abs", 0.5, 0.5, "left", (0, 0, 320, 180))
        await ws.send_str(
            json.dumps({"t": "tap_abs", "x": 0.25, "y": 0.75, "b": "middle"})
        )
        await wait_for_call(
            instance.injectors.mouse.calls,
            lambda item: item[0] == "tap_abs" and len(item) > 3 and item[3] == "middle",
        )
        assert not any(
            c[0] == "set_screen_rect" for c in instance.injectors.mouse.calls
        )
        await ws.send_str(json.dumps({"t": "screen_stop"}))
        await ws.close()
    finally:
        await instance.stop()


async def test_pointer_abs_requires_active_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch, FakeScreen())
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        await ws.send_str(
            json.dumps(
                {
                    "t": "pointer_abs",
                    "a": "down",
                    "x": 0.5,
                    "y": 0.5,
                    "b": "left",
                }
            )
        )
        assert (await receive_reply(ws))["code"] == "forbidden"
        assert not any(
            call[0] == "pointer_abs" for call in instance.injectors.mouse.calls
        )
        await ws.close()
    finally:
        await instance.stop()


async def test_pointer_abs_pairs_and_releases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    source = FakeScreen(monitors=2)
    instance = make_server(tmp_path, monkeypatch, source)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        await start_stream(ws, monitor=2)
        await ws.send_str(
            json.dumps({"t": "pointer_abs", "a": "move", "x": 0.5, "y": 0.5})
        )
        assert (await receive_reply(ws))["code"] == "bad_message"
        await ws.send_str(
            json.dumps({"t": "pointer_abs", "a": "up", "x": 0.5, "y": 0.5})
        )
        assert (await receive_reply(ws))["code"] == "bad_message"
        await ws.send_str(
            json.dumps({"t": "pointer_abs", "a": "down", "x": 0.5, "y": 0.5})
        )
        assert (await receive_reply(ws))["code"] == "bad_message"

        rect = (320, 0, 320, 180)
        await ws.send_str(
            json.dumps(
                {
                    "t": "pointer_abs",
                    "a": "down",
                    "x": 0.25,
                    "y": 0.25,
                    "b": "left",
                }
            )
        )
        await ws.send_str(
            json.dumps({"t": "pointer_abs", "a": "move", "x": 0.75, "y": 0.75})
        )
        await ws.send_str(
            json.dumps(
                {"t": "pointer_abs", "a": "down", "x": 0.5, "y": 0.5, "b": "right"}
            )
        )
        assert (await receive_reply(ws))["code"] == "bad_message"
        await ws.send_str(
            json.dumps({"t": "pointer_abs", "a": "up", "x": 0.75, "y": 0.75})
        )
        calls = instance.injectors.mouse.calls
        await wait_for_call(calls, lambda item: item[:2] == ("pointer_abs", "up"))
        pointer_calls = [call for call in calls if call[0] == "pointer_abs"]
        assert pointer_calls == [
            ("pointer_abs", "down", 0.25, 0.25, "left", rect),
            ("pointer_abs", "move", 0.75, 0.75, "left", rect),
            ("pointer_abs", "up", 0.75, 0.75, "left", rect),
        ]
        await ws.send_str(
            json.dumps({"t": "pointer_abs", "a": "move", "x": 0.1, "y": 0.1})
        )
        assert (await receive_reply(ws))["code"] == "bad_message"
        await ws.close()
    finally:
        await instance.stop()


@pytest.mark.parametrize("ending", ["screen_stop", "monitor", "disconnect"])
async def test_pointer_abs_releases_on_exit_paths(
    ending: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    client: ClientSession,
) -> None:
    source = FakeScreen(monitors=2)
    instance = make_server(tmp_path, monkeypatch, source)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        await start_stream(ws)
        await ws.send_str(
            json.dumps(
                {
                    "t": "pointer_abs",
                    "a": "down",
                    "x": 0.5,
                    "y": 0.5,
                    "b": "right",
                }
            )
        )
        await wait_for_call(
            instance.injectors.mouse.calls,
            lambda item: item[:2] == ("pointer_abs", "down"),
        )
        if ending == "screen_stop":
            await ws.send_str(json.dumps({"t": "screen_stop"}))
        elif ending == "monitor":
            await ws.send_str(json.dumps({"t": "screen_update", "monitor": 2}))
        else:
            await ws.close()
        up = await wait_for_call(
            instance.injectors.mouse.calls,
            lambda item: item == ("up", "right"),
        )
        assert up == ("up", "right")
        if ending == "monitor":
            await receive_text(ws, "screen_info")
            await ws.send_str(
                json.dumps({"t": "pointer_abs", "a": "up", "x": 0.5, "y": 0.5})
            )
            assert (await receive_reply(ws))["code"] == "bad_message"
            await ws.close()
    finally:
        await instance.stop()


async def test_tap_abs_uses_each_clients_monitor_rect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    source = FakeScreen(monitors=2)
    instance = make_server(tmp_path, monkeypatch, source)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws_a, _ = await auth_ws(client, instance, token)
        ws_b, _ = await auth_ws(client, instance, token)
        await start_stream(ws_a, monitor=1)
        await start_stream(ws_b, monitor=2)
        calls = instance.injectors.mouse.calls

        await ws_a.send_str(json.dumps({"t": "tap_abs", "x": 0.5, "y": 0.5}))
        call = await wait_for_call(calls, lambda item: item[0] == "tap_abs")
        assert call == ("tap_abs", 0.5, 0.5, "left", (0, 0, 320, 180))

        await ws_b.send_str(
            json.dumps(
                {
                    "t": "pointer_abs",
                    "a": "down",
                    "x": 0.5,
                    "y": 0.5,
                    "b": "left",
                }
            )
        )
        await wait_for_call(calls, lambda item: item[:2] == ("pointer_abs", "down"))
        assert calls[-1] == (
            "pointer_abs",
            "down",
            0.5,
            0.5,
            "left",
            (320, 0, 320, 180),
        )
        await ws_b.send_str(json.dumps({"t": "screen_stop"}))
        await wait_for_call(calls, lambda item: item == ("up", "left"))
        await wait_for_call(calls, lambda item: item[:2] == ("pointer_abs", "down"))

        await ws_a.send_str(json.dumps({"t": "tap_abs", "x": 0.5, "y": 0.5}))
        deadline = asyncio.get_running_loop().time() + 2.0
        while asyncio.get_running_loop().time() < deadline:
            taps = [item for item in calls if item[0] == "tap_abs"]
            if len(taps) >= 2:
                break
            await asyncio.sleep(0.01)
        taps = [item for item in calls if item[0] == "tap_abs"]
        assert taps[-1] == ("tap_abs", 0.5, 0.5, "left", (0, 0, 320, 180))
        await ws_a.close()
        await ws_b.close()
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
        assert (await receive_reply(ws))["code"] == "not_available"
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
        assert (await receive_reply(ws))["code"] == "rate_limited"
        await ws.close()
    finally:
        await instance.stop()
