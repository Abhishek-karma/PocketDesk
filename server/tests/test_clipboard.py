"""Tests for manual v1.1 clipboard text messages and security rules."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import aiohttp
import pytest
from test_ws import auth_ws, make_server, pair_token, url

from pocketdesk.input.base import FakeClipboardBackend, Injectors
from pocketdesk.input.clipboard import decode_utf16le_z, encode_utf16le_z
from pocketdesk.protocol.messages import (
    MAX_CLIPBOARD_CHARS,
    MAX_CLIPBOARD_UTF8_BYTES,
    ProtocolError,
    parse_client_message,
    sanitize_clipboard_output,
)


def test_utf16le_codec_preserves_unicode_and_stops_at_nul() -> None:
    sample = "Hello, World! ñ 😀 日本語\r\n\tline2"
    encoded = encode_utf16le_z(sample)
    assert encoded.endswith(b"\x00\x00")
    assert decode_utf16le_z(encoded) == sample
    assert decode_utf16le_z(encoded + "ignored".encode("utf-16-le")) == sample


def test_clipboard_protocol_validation_and_sanitization() -> None:
    sample = "Hello ñ 😀\r\n\tend"
    parsed = parse_client_message(json.dumps({"t": "clipboard_set", "s": sample}))
    assert parsed.model_dump() == {"t": "clipboard_set", "s": sample}

    for bad in (
        "a" * (MAX_CLIPBOARD_CHARS + 1),
        "😀" * (MAX_CLIPBOARD_UTF8_BYTES // 4 + 1),
        "bad\x00nul",
        "bad\x07bell",
        "bad\ud800surrogate",
    ):
        with pytest.raises(ProtocolError) as exc:
            parse_client_message(json.dumps({"t": "clipboard_set", "s": bad}))
        assert exc.value.code == "bad_message"
        assert "bad" not in exc.value.msg

    text, truncated = sanitize_clipboard_output("ok\x00\x07\ud800" + "x" * 20_000)
    assert truncated is True
    assert len(text) == MAX_CLIPBOARD_CHARS
    assert "\x00" not in text
    assert "\x07" not in text
    assert text.startswith("ok\ufffd")

    emoji_text, emoji_truncated = sanitize_clipboard_output("😀" * 13_000)
    assert emoji_truncated is True
    assert len(emoji_text.encode("utf-8")) <= MAX_CLIPBOARD_UTF8_BYTES


async def test_clipboard_roundtrip_unicode_and_no_log_leak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    clipboard = FakeClipboardBackend()
    server = make_server(
        tmp_path, monkeypatch, injectors=Injectors(clipboard=clipboard)
    )
    await server.start()
    caplog.set_level(logging.DEBUG)
    sentinel = "CLIPBOARD-SECRET-ñ-😀-日本語"
    try:
        async with aiohttp.ClientSession() as client:
            token = await pair_token(client, server, "Pixel 8")
            ws, hello_ok = await auth_ws(client, server, token)
            caps = hello_ok["caps"]
            assert isinstance(caps, list) and "clipboard" in caps

            await ws.send_str(json.dumps({"t": "clipboard_set", "s": sentinel}))
            assert await ws.receive_json() == {"t": "clipboard_ok"}
            assert clipboard.text == sentinel

            clipboard.text = f"PC:{sentinel}\r\n"
            await ws.send_str(json.dumps({"t": "clipboard_get"}))
            reply = await ws.receive_json()
            assert reply == {
                "t": "clipboard_data",
                "s": f"PC:{sentinel}\r\n",
                "truncated": False,
            }

            await ws.close()
    finally:
        await server.stop()

    assert sentinel not in caplog.text
    audit_path = tmp_path / "audit.log"
    if audit_path.is_file():
        assert sentinel not in audit_path.read_text(encoding="utf-8")


async def test_clipboard_permission_and_unavailable_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clipboard = FakeClipboardBackend(text="private")
    server = make_server(
        tmp_path, monkeypatch, injectors=Injectors(clipboard=clipboard)
    )
    await server.start()
    try:
        async with aiohttp.ClientSession() as client:
            token = await pair_token(client, server, "Phone")
            record = server.tokens.devices.lookup_token(token)
            assert record is not None
            server.tokens.devices.set_permissions(
                record.device_id,
                tuple(p for p in record.permissions if p != "clipboard.text"),
            )
            ws, _ = await auth_ws(client, server, token)
            await ws.send_str(json.dumps({"t": "clipboard_get"}))
            denied = await ws.receive_json()
            assert denied["t"] == "error" and denied["code"] == "forbidden"
            await ws.send_str(json.dumps({"t": "clipboard_set", "s": "x"}))
            denied_set = await ws.receive_json()
            assert denied_set["t"] == "error" and denied_set["code"] == "forbidden"
            assert clipboard.text == "private"
            await ws.close()
    finally:
        await server.stop()

    no_clip = make_server(
        tmp_path / "noclip", monkeypatch, injectors=Injectors(clipboard=None)
    )
    await no_clip.start()
    try:
        async with aiohttp.ClientSession() as client:
            token = await pair_token(client, no_clip, "Phone")
            ws, hello_ok = await auth_ws(client, no_clip, token)
            caps = hello_ok["caps"]
            assert isinstance(caps, list) and "clipboard" not in caps
            await ws.send_str(json.dumps({"t": "clipboard_get"}))
            reply = await ws.receive_json()
            assert reply["t"] == "error" and reply["code"] == "not_available"
            await ws.close()
            # Ensure url helper is exercised without unused import lint.
            assert url(no_clip, "/ws").endswith("/ws")
    finally:
        await no_clip.stop()


async def test_clipboard_backend_error_does_not_leak_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "SUPER-SECRET-CLIP-VALUE"

    class FailingClipboard:
        def get_text(self) -> str:
            raise OSError(secret)

        def set_text(self, text: str) -> None:
            raise OSError(text)

    server = make_server(
        tmp_path, monkeypatch, injectors=Injectors(clipboard=FailingClipboard())
    )
    await server.start()
    caplog.set_level(logging.DEBUG)
    try:
        async with aiohttp.ClientSession() as client:
            token = await pair_token(client, server, "Phone")
            ws, _ = await auth_ws(client, server, token)
            await ws.send_str(json.dumps({"t": "clipboard_set", "s": secret}))
            reply = await ws.receive_json()
            assert reply["t"] == "error" and reply["code"] == "not_available"
            assert secret not in reply["msg"]

            await ws.send_str(json.dumps({"t": "clipboard_get"}))
            reply2 = await ws.receive_json()
            assert reply2["t"] == "error" and reply2["code"] == "not_available"
            assert secret not in reply2["msg"]
            await ws.close()
    finally:
        await server.stop()

    assert secret not in caplog.text
