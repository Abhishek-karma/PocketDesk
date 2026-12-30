"""Unit tests for message validation and the binary codec."""

from __future__ import annotations

import json

import pytest

from pocketdesk.protocol.codec import (
    FILE_CHUNK,
    MAX_CHUNK_BYTES,
    SCREEN_FRAME,
    CodecError,
    binary_type,
    decode_file_chunk,
    decode_screen_frame,
    encode_file_chunk,
    encode_screen_frame,
)
from pocketdesk.protocol.messages import (
    ALLOWED_KEYS,
    AudioStart,
    AudioStop,
    Hello,
    KeyBatch,
    Ping,
    PointerAbs,
    Pong,
    ProtocolError,
    TapAbs,
    encode_message,
    parse_client_message,
)


def test_parse_hello() -> None:
    message = parse_client_message(
        json.dumps({"t": "hello", "v": 1, "token": "abc", "device": "Pixel 8"})
    )
    assert isinstance(message, Hello)
    assert message.device == "Pixel 8"


def test_parse_ping() -> None:
    message = parse_client_message(json.dumps({"t": "ping", "n": 123}))
    assert isinstance(message, Ping)
    assert message.n == 123


@pytest.mark.parametrize(
    ("frame", "code"),
    [
        ('{"t": "nope"}', "unknown_type"),
        ('{"t": "key", "k": "powershell", "a": "press"}', "bad_key"),
        ('{"t": "key_batch", "keys": ["backspace", "powershell"]}', "bad_key"),
        ('{"t": "key_batch", "keys": []}', "bad_message"),
        (
            '{"t": "key_batch", "keys": ' + json.dumps(["a"] * 65) + "}",
            "bad_message",
        ),
        ('{"t": "hotkey", "keys": ["ctrl", "powershell"]}', "bad_key"),
        ('{"t": "hotkey", "keys": ["a", "b"]}', "bad_message"),
        ('{"t": "hotkey", "keys": ["a", "b", "c"]}', "bad_message"),
        ('{"t": "hotkey", "keys": ["ctrl", "alt", "delete"]}', "forbidden"),
        ('{"t": "move", "dx": 99999, "dy": 0}', "bad_message"),
        ('{"t": "text", "s": "ok\\u0001bad"}', "bad_message"),
        ('{"t": "text", "s": "ok\\u007fbad"}', "bad_message"),
        ('{"t": "text", "s": ""}', "bad_message"),
        ('{"t": "tap_abs", "x": 0.5, "y": 0.5, "b": "side"}', "bad_message"),
        ('{"t": "tap_abs", "x": 1.5, "y": 0.5}', "bad_message"),
        ('{"t": "tap_abs", "x": 0.5}', "bad_message"),
        ('{"t": "pointer_abs", "a": "tap", "x": 0.5, "y": 0.5}', "bad_message"),
        (
            '{"t": "pointer_abs", "a": "down", "x": -0.1, "y": 0.5, "b": "left"}',
            "bad_message",
        ),
        (
            '{"t": "pointer_abs", "a": "down", "x": 0.5, "y": 0.5, "b": "side"}',
            "bad_message",
        ),
        ("not json", "bad_message"),
        ('["ping"]', "bad_message"),
    ],
)
def test_invalid_messages(frame: str, code: str) -> None:
    with pytest.raises(ProtocolError) as exc:
        parse_client_message(frame)
    assert exc.value.code == code


def test_tap_abs_and_pointer_abs_parse() -> None:
    tap = parse_client_message('{"t": "tap_abs", "x": 0.25, "y": 0.75, "b": "middle"}')
    assert isinstance(tap, TapAbs)
    assert (tap.x, tap.y, tap.b) == (0.25, 0.75, "middle")
    default_tap = parse_client_message('{"t": "tap_abs", "x": 0.0, "y": 1.0}')
    assert isinstance(default_tap, TapAbs)
    assert default_tap.b == "left"

    down = parse_client_message(
        '{"t": "pointer_abs", "a": "down", "x": 0.5, "y": 0.5, "b": "right"}'
    )
    assert isinstance(down, PointerAbs)
    assert (down.a, down.x, down.y, down.b) == ("down", 0.5, 0.5, "right")
    move = parse_client_message('{"t": "pointer_abs", "a": "move", "x": 0.5, "y": 0.5}')
    assert isinstance(move, PointerAbs)
    assert move.b is None


def test_key_batch_parses_in_order() -> None:
    message = parse_client_message(
        '{"t": "key_batch", "keys": ["backspace", "left", "a"]}'
    )
    assert isinstance(message, KeyBatch)
    assert message.keys == ["backspace", "left", "a"]


def test_audio_start_stop_parse() -> None:
    assert isinstance(parse_client_message('{"t": "audio_start"}'), AudioStart)
    assert isinstance(parse_client_message('{"t": "audio_stop"}'), AudioStop)


def test_hotkey_and_multiline_text_are_valid() -> None:
    hotkey = parse_client_message('{"t": "hotkey", "keys": ["ctrl", "c"]}')
    assert hotkey.keys == ["ctrl", "c"]  # type: ignore[attr-defined]
    text = parse_client_message('{"t": "text", "s": "hello\\nworld\\t!"}')
    assert text.s == "hello\nworld\t!"  # type: ignore[attr-defined]


def test_hello_device_is_trimmed() -> None:
    message = parse_client_message(
        json.dumps({"t": "hello", "v": 1, "token": "abc", "device": "  Pixel 8  "})
    )
    assert isinstance(message, Hello)
    assert message.device == "Pixel 8"

    with pytest.raises(ProtocolError):
        parse_client_message(
            json.dumps({"t": "hello", "v": 1, "token": "abc", "device": "x\ny"})
        )


def test_allowed_keys() -> None:
    assert {"a", "z", "0", "f1", "f24", "enter", "esc", "ctrl", "cmd"} <= ALLOWED_KEYS
    assert "powershell" not in ALLOWED_KEYS


def test_server_message_encoding_omits_none() -> None:
    encoded = encode_message(Pong(n=7))
    assert json.loads(encoded) == {"t": "pong", "n": 7}


def test_screen_frame_roundtrip() -> None:
    frame = encode_screen_frame(42, 960, 540, b"\xff\xd8jpeg")
    assert binary_type(frame) == SCREEN_FRAME
    assert decode_screen_frame(frame) == (42, 960, 540, b"\xff\xd8jpeg")


def test_file_credit_request_roundtrip() -> None:
    message = parse_client_message('{"t":"file_credit_request","id":"u1"}')
    assert message.t == "file_credit_request"
    assert message.id == "u1"


def test_file_chunk_roundtrip() -> None:
    frame = encode_file_chunk("u1", b"hello")
    assert binary_type(frame) == FILE_CHUNK
    decoded = decode_file_chunk(frame)
    assert decoded.id == "u1"
    assert decoded.data == b"hello"


def test_oversized_chunk_rejected() -> None:
    with pytest.raises(CodecError):
        encode_file_chunk("u1", b"x" * (MAX_CHUNK_BYTES + 1))


def test_malformed_binary_frames_rejected() -> None:
    assert binary_type(b"") is None
    with pytest.raises(CodecError):
        decode_file_chunk(bytes([SCREEN_FRAME]) + b"\x00" * 16)
