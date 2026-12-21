"""Golden v1 protocol snapshots, kept unchanged across module splits."""

from __future__ import annotations

import pytest

from pocketdesk.protocol.messages import (
    Caps,
    Error,
    FileOk,
    FileProgress,
    HelloOk,
    Pong,
    ProtocolError,
    ScreenInfo,
    encode_message,
    error,
    parse_client_message,
)

_VALID_FRAMES = [
    ('{"t":"hello","v":1,"token":"abc","device":"Pixel 8"}', "hello"),
    ('{"t":"ping","n":7}', "ping"),
    ('{"t":"move","dx":-5,"dy":9}', "move"),
    ('{"t":"click","b":"left","n":2}', "click"),
    ('{"t":"down","b":"right"}', "down"),
    ('{"t":"up","b":"middle"}', "up"),
    ('{"t":"scroll","dx":1,"dy":-2}', "scroll"),
    ('{"t":"zoom","d":3}', "zoom"),
    ('{"t":"tap_abs","x":0.25,"y":0.75,"b":"left"}', "tap_abs"),
    ('{"t":"pointer_abs","a":"down","x":0.5,"y":0.5,"b":"right"}', "pointer_abs"),
    ('{"t":"text","s":"hello\\nworld"}', "text"),
    ('{"t":"key","k":"ctrl","a":"down"}', "key"),
    ('{"t":"hotkey","keys":["ctrl","c"]}', "hotkey"),
    ('{"t":"media","a":"mute"}', "media"),
    ('{"t":"present","a":"start"}', "present"),
    ('{"t":"system","a":"lock"}', "system"),
    (
        '{"t":"screen_start","fps":15,"quality":60,"scale":0.5,"monitor":1}',
        "screen_start",
    ),
    ('{"t":"screen_update","quality":80}', "screen_update"),
    ('{"t":"screen_stop"}', "screen_stop"),
    ('{"t":"screen_ack","seq":42}', "screen_ack"),
    ('{"t":"file_begin","id":"t1","name":"a.txt","size":3}', "file_begin"),
    (
        '{"t":"file_end","id":"t1","sha256":"' + "0" * 64 + '"}',
        "file_end",
    ),
    ('{"t":"file_cancel","id":"t1"}', "file_cancel"),
]


@pytest.mark.parametrize(("frame", "expected_type"), _VALID_FRAMES)
def test_valid_frame_round_trip_is_stable(frame: str, expected_type: str) -> None:
    message = parse_client_message(frame)
    assert message.model_dump()["t"] == expected_type
    assert encode_message(message) == frame


def test_pointer_abs_move_omits_null_button() -> None:
    message = parse_client_message('{"t":"pointer_abs","a":"move","x":0.5,"y":0.5}')
    assert encode_message(message) == ('{"t":"pointer_abs","a":"move","x":0.5,"y":0.5}')


@pytest.mark.parametrize(
    ("frame", "code", "msg"),
    [
        ("not json", "bad_message", "frame is not valid JSON"),
        ('{"t":"unknown"}', "unknown_type", "unknown message type"),
        (
            '{"t":"key","k":"powershell","a":"press"}',
            "bad_key",
            "key is not on the allowlist",
        ),
        (
            '{"t":"hotkey","keys":["ctrl","alt","delete"]}',
            "forbidden",
            "Ctrl+Alt+Del is OS-restricted",
        ),
        (
            '{"t":"text","s":""}',
            "bad_message",
            "message fields are invalid",
        ),
    ],
)
def test_error_mapping_is_stable(frame: str, code: str, msg: str) -> None:
    with pytest.raises(ProtocolError) as exc:
        parse_client_message(frame)
    assert (exc.value.code, exc.value.msg) == (code, msg)


def test_server_message_golden_outputs() -> None:
    assert encode_message(HelloOk(v=1, server="PC", os="windows", caps=["mouse"])) == (
        '{"t":"hello_ok","v":1,"server":"PC","os":"windows","caps":["mouse"]}'
    )
    assert encode_message(Pong(n=9)) == '{"t":"pong","n":9}'
    assert encode_message(Caps(caps=["mouse", "screen"])) == (
        '{"t":"caps","caps":["mouse","screen"]}'
    )
    assert encode_message(
        ScreenInfo(w=2, h=3, sw=4, sh=5, mx=6, my=7, mw=8, mh=9, monitors=10)
    ) == (
        '{"t":"screen_info","w":2,"h":3,"sw":4,"sh":5,"mx":6,"my":7,'
        '"mw":8,"mh":9,"monitors":10}'
    )
    assert (
        encode_message(FileOk(id="t1", size=12))
        == '{"t":"file_ok","id":"t1","size":12}'
    )
    assert encode_message(FileProgress(id="t1", bytes=5)) == (
        '{"t":"file_progress","id":"t1","bytes":5}'
    )
    assert encode_message(error("bad_message", "oops", "t1")) == (
        '{"t":"error","code":"bad_message","msg":"oops","id":"t1"}'
    )
    assert (
        encode_message(Error(code="x", msg="y")) == '{"t":"error","code":"x","msg":"y"}'
    )
