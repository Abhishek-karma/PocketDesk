"""Media/system injector tests, dynamic caps, pause/panic and notifications."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import aiohttp
import pytest
from aiohttp import ClientSession, WSMsgType

from pocketdesk.app import PocketDeskServer
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.input.media import MediaKeys
from pocketdesk.transport.discovery import Discovery


class FakeController:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    def press(self, key: object) -> None:
        self.calls.append(("press", key))

    def release(self, key: object) -> None:
        self.calls.append(("release", key))


class FakeKey:
    media_play_pause = "PLAY"
    media_next = "NEXT"
    media_previous = "PREV"
    media_volume_up = "VOLUP"
    media_volume_down = "VOLDOWN"
    media_volume_mute = "MUTE"
    page_down = "PAGEDOWN"
    page_up = "PAGEUP"
    f5 = "F5"
    esc = "ESC"


class FakeKeyCode:
    @staticmethod
    def from_char(char: str) -> str:
        return f"CHAR:{char}"


def test_media_present_and_system_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "pocketdesk.input.media._keyboard_keys",
        lambda: (FakeKey, FakeKeyCode),
    )
    controller = FakeController()
    locks: list[str] = []
    media = MediaKeys(
        controller=controller,
        lock=lambda: locks.append("lock"),
        suspend=lambda: locks.append("sleep"),
    )

    media.media("playpause")
    media.present("next")
    media.present("start")
    media.present("blank")
    media.system("lock")
    media.system("sleep")

    assert ("press", "PLAY") in controller.calls
    assert ("release", "PLAY") in controller.calls
    assert ("press", "PAGEDOWN") in controller.calls
    assert ("press", "F5") in controller.calls
    assert ("press", "CHAR:b") in controller.calls
    assert locks == ["lock", "sleep"]


def make_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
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
    kwargs.setdefault("injectors", Injectors())
    kwargs.setdefault("screen_source", None)
    return PocketDeskServer(
        settings,
        web_dir=Path(__file__).parents[1] / "web",
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.fixture
async def client() -> AsyncIterator[ClientSession]:
    async with aiohttp.ClientSession() as session:
        yield session


def url(server: PocketDeskServer, path: str = "") -> str:
    return f"https://127.0.0.1:{server.port}{path}"


async def pair_token(
    client: ClientSession, server: PocketDeskServer, device: str = "Pixel 8"
) -> str:
    response = await client.post(
        url(server, "/pair"),
        json={"code": server.pairing.current_code(), "device": device},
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


async def test_system_is_gated_then_cap_pushed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, reply = await auth_ws(client, instance, token)
        assert "system" not in reply["caps"]

        await ws.send_str(json.dumps({"t": "system", "a": "lock"}))
        assert (await ws.receive_json())["code"] == "forbidden"

        await instance.set_allow_system_actions(True)
        pushed = await ws.receive_json()
        assert pushed["t"] == "caps"
        assert "system" in pushed["caps"]

        await ws.send_str(json.dumps({"t": "system", "a": "lock"}))
        await ws.send_str(json.dumps({"t": "ping", "n": 21}))
        assert await ws.receive_json() == {"t": "pong", "n": 21}
        assert ("system", "lock") in instance.injectors.media.calls

        await instance.set_allow_system_actions(False)
        pushed = await ws.receive_json()
        assert "system" not in pushed["caps"]
        await ws.close()
    finally:
        await instance.stop()


async def test_panic_pauses_and_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        ws, _ = await auth_ws(client, instance, token)
        await instance.panic()

        close = await asyncio.wait_for(ws.receive(), timeout=1.0)
        assert close.type is WSMsgType.CLOSE
        assert close.data == 1001

        paused_pair = await client.post(
            url(instance, "/pair"),
            json={"code": instance.pairing.current_code(), "device": "Pixel 8"},
            ssl=False,
        )
        assert paused_pair.status == 503

        with pytest.raises(aiohttp.WSServerHandshakeError) as exc:
            await client.ws_connect(url(instance, "/ws"), ssl=False)
        assert exc.value.status == 503

        await instance.resume()
        resumed = await client.post(
            url(instance, "/pair"),
            json={"code": instance.pairing.current_code(), "device": "Pixel 8"},
            ssl=False,
        )
        assert resumed.status == 200
    finally:
        await instance.stop()


async def test_tray_disconnect_and_revoke_actions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    instance = make_server(tmp_path, monkeypatch)
    await instance.start()
    try:
        token = await pair_token(client, instance)
        record = instance.tokens.lookup(token)
        assert record is not None
        first, _ = await auth_ws(client, instance, token)
        instance.request_disconnect(record.hash)
        close = await asyncio.wait_for(first.receive(), timeout=1.0)
        assert close.type is WSMsgType.CLOSE
        assert close.data == 1001

        second, _ = await auth_ws(client, instance, token)
        instance.request_revoke(record.hash)
        close = await asyncio.wait_for(second.receive(), timeout=1.0)
        assert close.type is WSMsgType.CLOSE
        assert close.data == 4401
    finally:
        await instance.stop()


async def test_first_connection_notification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: ClientSession
) -> None:
    clock = FakeClock()
    instance = make_server(tmp_path, monkeypatch, clock=clock)
    await instance.start()
    notified: list[str] = []
    instance.set_notifier(notified.append)
    try:
        token = await pair_token(client, instance, device="Pixel 8")
        clock.advance(1)
        first, _ = await auth_ws(client, instance, token)
        await first.close()
        assert notified == ["Pixel 8"]

        clock.advance(1)
        second, _ = await auth_ws(client, instance, token)
        await second.close()
        assert notified == ["Pixel 8"]
    finally:
        await instance.stop()
