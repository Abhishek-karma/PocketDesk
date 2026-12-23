"""Deterministic mutation fuzz checks for the message and binary parsers (T-18)."""

from __future__ import annotations

import json
import random

from pocketdesk.protocol.codec import (
    CodecError,
    binary_type,
    decode_file_chunk,
    decode_screen_frame,
)
from pocketdesk.protocol.messages import ProtocolError, parse_client_message

_SEEDS = [
    {"t": "hello", "v": 1, "token": "x", "device": "Pixel"},
    {"t": "ping", "n": 123},
    {"t": "move", "dx": 1, "dy": -2},
    {"t": "tap_abs", "x": 0.5, "y": 0.5, "b": "middle"},
    {"t": "pointer_abs", "a": "down", "x": 0.1, "y": 0.9, "b": "left"},
    {"t": "key", "k": "enter", "a": "press"},
    {"t": "text", "s": "hello"},
    {"t": "file_begin", "id": "a1", "name": "x.txt", "size": 10},
    {"t": "screen_start", "fps": 15, "quality": 60, "scale": 0.5},
]


def test_client_message_parser_rejects_mutations_cleanly() -> None:
    rng = random.Random(0x5EED)
    values = [None, True, 0, -1, 10**30, 0.5, "", "x", [], {}, {"a": 1}]
    for _ in range(600):
        seed = rng.choice(_SEEDS)
        payload = dict(seed)
        for key in list(payload):
            action = rng.randrange(4)
            if action == 0:
                payload[key] = rng.choice(values)
            elif action == 1:
                payload.pop(key)
            elif action == 2:
                payload[key] = "x" * rng.randrange(0, 300)
            else:
                payload[key] = rng.randrange(-1000, 1000)
        payload["t"] = payload.get("t", rng.choice(["hello", "nope", 5]))
        raw = json.dumps(payload)
        try:
            parse_client_message(raw)
        except ProtocolError:
            pass
        assert isinstance(raw, str)


def test_binary_codec_rejects_random_frames_cleanly() -> None:
    rng = random.Random(0xC0DE)
    for _ in range(1000):
        size = rng.randrange(0, 80)
        data = bytes(rng.randrange(256) for _ in range(size))
        kind = binary_type(data)
        assert kind is None or 0 <= kind <= 255
        decode_screen_frame(data)
        try:
            decode_file_chunk(data)
        except CodecError:
            pass
