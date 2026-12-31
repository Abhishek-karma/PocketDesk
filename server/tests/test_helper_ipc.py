"""Unit and security tests for the optional PocketDeskHelper IPC layer."""

from __future__ import annotations

import base64
import json
import logging

import pytest

from pocketdesk.desktop import DesktopKind, DesktopState
from pocketdesk.helper_capture import HelperCaptureResult
from pocketdesk.helper_client import HelperClient
from pocketdesk.helper_input import HelperInputThread, build_input_events, key_to_vk
from pocketdesk.helper_pipe import build_pipe_sddl
from pocketdesk.helper_protocol import (
    LENGTH_HEADER,
    MAX_IPC_MESSAGE_BYTES,
    ButtonReq,
    HelperResponse,
    HotkeyReq,
    IpcError,
    KeyReq,
    PingReq,
    PointerAbsReq,
    ReleaseAllReq,
    ScrollReq,
    TapAbsReq,
    TextReq,
    decode_ipc_request,
    decode_ipc_response,
    encode_ipc_frame,
)
from pocketdesk.helper_worker import handle_request
from pocketdesk.input.desktop_router import (
    DesktopAwareKeyboard,
    DesktopAwareMouse,
    DesktopAwareScreen,
)
from pocketdesk.input.mouse import PynputMouse
from pocketdesk.protocol.messages import ALLOWED_KEYS
from pocketdesk.screen.capture import RawCapture, ScreenError


def test_ipc_roundtrip_and_strict_validation() -> None:
    frame = encode_ipc_frame(PingReq(op="ping"))
    (length,) = LENGTH_HEADER.unpack(frame[:4])
    assert length == len(frame) - 4
    parsed = decode_ipc_request(frame[4:])
    assert isinstance(parsed, PingReq)

    with pytest.raises(IpcError):
        decode_ipc_request(b"not json")
    with pytest.raises(IpcError):
        decode_ipc_request(b'{"op":"ping","extra":1}')
    with pytest.raises(IpcError):
        decode_ipc_request(b'{"op":"shell","cmd":"whoami"}')
    with pytest.raises(IpcError):
        decode_ipc_request(b'{"op":"key","key":"powershell","action":"press"}')
    with pytest.raises(IpcError):
        decode_ipc_request(b'{"op":"hotkey","keys":["ctrl","ctrl"]}')
    with pytest.raises(IpcError):
        decode_ipc_request(
            json.dumps({"op": "text", "text": "a" * 257}).encode("utf-8")
        )
    with pytest.raises(IpcError):
        decode_ipc_request(b" " * (MAX_IPC_MESSAGE_BYTES + 1))
    with pytest.raises(IpcError):
        decode_ipc_response(b'{"ok":"yes"}')


def test_every_allowed_key_maps_to_vk() -> None:
    for key in ALLOWED_KEYS:
        assert key_to_vk(key) > 0


def test_pipe_sddl_is_least_privilege() -> None:
    sddl = build_pipe_sddl("S-1-5-21-111-222-333-1001")
    assert sddl.startswith("D:P")
    assert "(A;;GA;;;SY)" in sddl
    assert "(A;;GA;;;BA)" in sddl
    assert "(A;;GRGW;;;S-1-5-21-111-222-333-1001)" in sddl
    for forbidden in (";;;WD)", ";;;AU)", ";;;BU)", ";;;NU)"):
        assert forbidden not in sddl


def test_build_input_events_unicode_scroll_and_release_all() -> None:
    held_buttons: set[str] = set()
    held_vks: set[int] = set()

    scroll_events = build_input_events(
        ScrollReq(op="scroll", dx=0, dy=-2), held_buttons, held_vks
    )
    assert scroll_events[0][1][2] == ((-240) & 0xFFFFFFFF)

    build_input_events(
        PointerAbsReq(
            op="pointer_abs",
            action="down",
            x=0.5,
            y=0.5,
            button="left",
            rect=[0, 0, 1920, 1080],
        ),
        held_buttons,
        held_vks,
        norm_fn=lambda x, y, r: (32768, 32768),
    )
    build_input_events(
        KeyReq(op="key", key="ctrl", action="down"), held_buttons, held_vks
    )
    assert held_buttons == {"left"}
    assert held_vks == {0x11}

    from pocketdesk.helper_protocol import ZoomReq

    zoom_held = build_input_events(ZoomReq(op="zoom", steps=1), held_buttons, held_vks)
    assert all(kind == "mouse" for kind, _ in zoom_held)
    assert 0x11 in held_vks

    rel = build_input_events(ReleaseAllReq(op="release_all"), held_buttons, held_vks)
    assert len(rel) == 2
    assert held_buttons == set()
    assert held_vks == set()

    text_events = build_input_events(
        TextReq(op="text", text="A😀\n"), held_buttons, held_vks
    )
    assert len(text_events) == 8  # 'A' (2) + surrogate pair (4) + Enter (2)

    hk = build_input_events(
        HotkeyReq(op="hotkey", keys=["ctrl", "shift", "esc"]), held_buttons, held_vks
    )
    assert len(hk) == 6
    tap = build_input_events(
        TapAbsReq(op="tap_abs", x=0.5, y=0.5, button="right"),
        held_buttons,
        held_vks,
        norm_fn=lambda x, y, r: (100, 200),
    )
    assert len(tap) == 3


def test_helper_handle_request_does_not_log_typed_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "S3cr3tP@ssw0rd!"
    sent: list[object] = []

    class FakeCapture:
        def capture(
            self, monitor: int, scale: float, quality: int, with_cursor: bool
        ) -> HelperCaptureResult:
            return HelperCaptureResult(
                ok=True,
                desktop="locked",
                session_id=1,
                jpeg_b64=base64.b64encode(b"\xff\xd8ok\xff\xd9").decode("ascii"),
                width=100,
                height=50,
                monitor_width=200,
                monitor_height=100,
                desktop_width=200,
                desktop_height=100,
                monitors=1,
            )

    injector = HelperInputThread(send_fn=sent.extend)
    caplog.set_level(logging.DEBUG)
    try:
        raw = json.dumps({"op": "text", "text": secret}).encode("utf-8")
        resp = handle_request(
            raw,
            FakeCapture(),  # type: ignore[arg-type]
            injector,
            detector=lambda: DesktopState(DesktopKind.LOCKED, "Winlogon", 1),
        )
        assert resp.ok is True
        assert secret not in caplog.text
        assert sent
        bad = handle_request(b'{"op":"shell"}', FakeCapture(), injector)  # type: ignore[arg-type]
        assert bad.ok is False
        assert bad.code == "bad_message"
    finally:
        injector.stop()


def test_helper_client_cooldown_and_recovery() -> None:
    now = [10.0]
    opens = [0]
    fail_open = [True]

    def opener(_name: str) -> int:
        opens[0] += 1
        if fail_open[0]:
            raise OSError("missing pipe")
        return 42

    def writer(_h: int, _data: bytes) -> None:
        return None

    def reader(_h: int) -> bytes:
        return encode_ipc_frame(HelperResponse(ok=True, desktop="locked"))[4:]

    client = HelperClient(
        opener=opener,
        writer=writer,
        reader=reader,
        closer=lambda _h: None,
        clock=lambda: now[0],
    )
    assert client.request(PingReq(op="ping")) is None
    assert client.request(PingReq(op="ping")) is None
    assert opens[0] == 1  # cooldown prevented tight reconnect loop
    now[0] = 12.0
    fail_open[0] = False
    resp = client.request(PingReq(op="ping"))
    assert resp is not None and resp.ok is True
    assert opens[0] == 2


def test_desktop_routers_switch_and_release_on_unlock() -> None:
    local_calls: list[object] = []
    helper_calls: list[object] = []
    state = [DesktopState(DesktopKind.ACTIVE, "Default", 1)]

    class FakeLocalMouse:
        def move(self, dx: int, dy: int) -> None:
            local_calls.append(("move", dx, dy))

        def click(self, button: str, count: int) -> None:
            local_calls.append(("click", button, count))

    class FakeLocalKeyboard:
        def key(self, name: str, action: str) -> None:
            local_calls.append(("key", name, action))

        def type_text(self, text: str) -> None:
            local_calls.append(("text", len(text)))

    class FakeLocalScreen:
        def probe(self) -> None:
            return None

        def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
            return RawCapture(
                bgra=b"raw",
                width=10,
                height=10,
                left=0,
                top=0,
                monitor_width=10,
                monitor_height=10,
                desktop_width=10,
                desktop_height=10,
                monitors=1,
            )

        def encode(self, raw: RawCapture, scale: float, quality: int) -> object:
            return "local-encoded"

        def close(self) -> None:
            return None

    class FakeHelper:
        def request(self, req: object) -> HelperResponse:
            helper_calls.append(req)
            if (isinstance(req, ButtonReq) or hasattr(req, "op")) and getattr(
                req, "op", ""
            ) == "capture":
                return HelperResponse(
                    ok=True,
                    jpeg_b64=base64.b64encode(b"\xff\xd8test\xff\xd9").decode("ascii"),
                    width=50,
                    height=25,
                    monitor_width=100,
                    monitor_height=50,
                    desktop_width=100,
                    desktop_height=50,
                    monitors=1,
                )
            return HelperResponse(ok=True)

    mouse = DesktopAwareMouse(
        FakeLocalMouse(),
        FakeHelper(),
        detector=lambda: state[0],  # type: ignore[arg-type]
    )
    kb = DesktopAwareKeyboard(
        FakeLocalKeyboard(),
        FakeHelper(),
        detector=lambda: state[0],  # type: ignore[arg-type]
    )
    screen = DesktopAwareScreen(
        FakeLocalScreen(),
        FakeHelper(),
        detector=lambda: state[0],  # type: ignore[arg-type]
    )

    mouse.move(1, 2)
    kb.key("enter", "press")
    assert local_calls == [("move", 1, 2), ("key", "enter", "press")]
    assert helper_calls == []

    state[0] = DesktopState(DesktopKind.LOCKED, "Winlogon", 1)
    mouse.move(5, 6)
    kb.type_text("hi")
    cap = screen.grab(1)
    encoded = screen.encode(cap, 0.5, 60)
    assert encoded.jpeg == b"\xff\xd8test\xff\xd9"
    assert [
        getattr(c, "op", "") for c in helper_calls if not isinstance(c, ReleaseAllReq)
    ] == ["move", "text", "capture"]

    state[0] = DesktopState(DesktopKind.ACTIVE, "Default", 1)
    mouse.move(7, 8)
    assert any(isinstance(call, ReleaseAllReq) for call in helper_calls)
    assert local_calls[-1] == ("move", 7, 8)


def test_desktop_screen_raises_when_helper_missing() -> None:
    class NullHelper:
        def request(self, req: object) -> None:
            return None

    screen = DesktopAwareScreen(
        object(),
        NullHelper(),  # type: ignore[arg-type]
        detector=lambda: DesktopState(DesktopKind.LOCKED, "Winlogon", 1),
    )
    with pytest.raises(ScreenError, match="unavailable"):
        screen.grab(1)


def test_desktop_none_routes_to_helper_for_winlogon_and_uac() -> None:
    """Normal-user processes get DesktopKind.NONE on Winlogon/UAC."""
    helper_calls: list[object] = []

    class RecordingHelper:
        def request(self, req: object) -> HelperResponse:
            helper_calls.append(req)
            if getattr(req, "op", "") == "capture":
                return HelperResponse(
                    ok=True,
                    jpeg_b64=base64.b64encode(b"\xff\xd8uac\xff\xd9").decode("ascii"),
                    width=50,
                    height=25,
                    monitor_width=100,
                    monitor_height=50,
                    desktop_width=100,
                    desktop_height=50,
                    monitors=1,
                )
            return HelperResponse(ok=True)

    def none_state() -> DesktopState:
        return DesktopState(DesktopKind.NONE, "", 1)

    mouse = DesktopAwareMouse(object(), RecordingHelper(), detector=none_state)  # type: ignore[arg-type]
    kb = DesktopAwareKeyboard(object(), RecordingHelper(), detector=none_state)  # type: ignore[arg-type]
    screen = DesktopAwareScreen(object(), RecordingHelper(), detector=none_state)  # type: ignore[arg-type]

    mouse.move(4, 5)
    kb.type_text("1234")
    cap = screen.grab(1)
    assert cap.width == 50
    assert [
        getattr(c, "op", "") for c in helper_calls if not isinstance(c, ReleaseAllReq)
    ] == ["move", "text", "capture"]
    assert any(isinstance(c, ReleaseAllReq) for c in helper_calls)


def test_pynput_mouse_move_ignores_none_position() -> None:
    class LockedController:
        def move(self, dx: int, dy: int) -> None:
            raise TypeError("'NoneType' object is not iterable")

        def click(self, button: object, count: int = 1) -> None:
            return None

        def press(self, button: object) -> None:
            return None

        def release(self, button: object) -> None:
            return None

        def scroll(self, dx: int, dy: int) -> None:
            return None

        @property
        def position(self) -> None:
            return None

        @position.setter
        def position(self, value: object) -> None:
            return None

    mouse = PynputMouse(controller=LockedController())
    mouse.move(5, 5)  # Must not raise or spam tracebacks.


def test_pynput_mouse_uses_relative_move_callback() -> None:
    calls: list[tuple[int, int]] = []

    class ShouldNotMove:
        def move(self, dx: int, dy: int) -> None:
            raise AssertionError("controller.move must not be called")

        def click(self, button: object, count: int = 1) -> None:
            return None

        def press(self, button: object) -> None:
            return None

        def release(self, button: object) -> None:
            return None

        def scroll(self, dx: int, dy: int) -> None:
            return None

        @property
        def position(self) -> tuple[int, int]:
            return (0, 0)

        @position.setter
        def position(self, value: object) -> None:
            return None

    mouse = PynputMouse(
        controller=ShouldNotMove(),
        relative_move=lambda dx, dy: calls.append((dx, dy)),
    )
    mouse.move(7, -3)
    assert calls == [(7, -3)]


def test_verify_server_is_system_fallback_checks_pipe_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes
    import sys
    from types import SimpleNamespace

    from pocketdesk import helper_pipe

    class _FakeFn:
        def __init__(self, impl: object) -> None:
            self._impl = impl
            self.argtypes: object = None
            self.restype: object = None

        def __call__(self, *args: object) -> object:
            return self._impl(*args)  # type: ignore[operator]

    fake_kernel32 = SimpleNamespace(
        GetNamedPipeServerProcessId=_FakeFn(lambda h, pid: True),
        OpenProcess=_FakeFn(lambda access, inherit, pid: 0),
        CloseHandle=_FakeFn(lambda h: True),
        LocalFree=_FakeFn(lambda p: None),
    )
    fake_advapi32 = SimpleNamespace(
        OpenProcessToken=_FakeFn(lambda *a: False),
        GetTokenInformation=_FakeFn(lambda *a: False),
        ConvertSidToStringSidW=_FakeFn(lambda *a: False),
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        ctypes,
        "WinDLL",
        lambda name, **kw: fake_kernel32 if name == "kernel32" else fake_advapi32,
        raising=False,
    )
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(helper_pipe, "_pipe_owner_sid", lambda h: "S-1-5-32-544")
    assert helper_pipe.verify_server_is_system(1) is True

    monkeypatch.setattr(helper_pipe, "_pipe_owner_sid", lambda h: "S-1-5-18")
    assert helper_pipe.verify_server_is_system(1) is True

    monkeypatch.setattr(
        helper_pipe, "_pipe_owner_sid", lambda h: "S-1-5-21-111-222-333-1001"
    )
    assert helper_pipe.verify_server_is_system(1) is False

    monkeypatch.setattr(ctypes, "get_last_error", lambda: 87, raising=False)
    monkeypatch.setattr(helper_pipe, "_pipe_owner_sid", lambda h: "S-1-5-18")
    assert helper_pipe.verify_server_is_system(1) is False
