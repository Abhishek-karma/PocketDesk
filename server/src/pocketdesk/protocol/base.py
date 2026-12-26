"""Shared v1 protocol constants, model base and validation helpers."""

from __future__ import annotations

import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict

PROTOCOL_VERSION = 1
MAX_TEXT_BYTES = 64 * 1024
MAX_CLIPBOARD_CHARS = 16_384
MAX_CLIPBOARD_UTF8_BYTES = 49_152

_BUTTON = Literal["left", "right", "middle"]
_ALLOWED_KEYS = (
    frozenset(chr(code) for code in range(ord("a"), ord("z") + 1))
    | frozenset(str(digit) for digit in range(10))
    | frozenset(f"f{number}" for number in range(1, 25))
    | frozenset(
        {
            "enter",
            "esc",
            "tab",
            "space",
            "backspace",
            "delete",
            "home",
            "end",
            "pageup",
            "pagedown",
            "up",
            "down",
            "left",
            "right",
            "shift",
            "ctrl",
            "alt",
            "win",
            "cmd",
            "capslock",
            "insert",
            "printscreen",
        }
    )
)
ALLOWED_KEYS: frozenset[str] = _ALLOWED_KEYS
MODIFIER_KEYS: frozenset[str] = frozenset({"shift", "ctrl", "alt", "win", "cmd"})


class ProtocolError(Exception):
    """A validation failure that maps to a protocol ``error`` code."""

    def __init__(self, code: str, msg: str) -> None:
        super().__init__(msg)
        self.code = code
        self.msg = msg


def clean_device_name(value: object) -> str:
    """Trim and validate a display name (``/pair`` and ``hello``)."""
    if not isinstance(value, str):
        # ValueError (not TypeError) so pydantic turns it into a ProtocolError.
        raise ValueError("device name must be a string")  # noqa: TRY004
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= 64:
        raise ValueError("device name must be 1-64 characters")
    if any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in cleaned):
        raise ValueError("device name contains control characters")
    return cleaned


def validate_clipboard_text(value: str) -> str:
    """Validate client-supplied clipboard text without echoing it in errors."""
    if len(value) > MAX_CLIPBOARD_CHARS:
        raise ValueError("clipboard text exceeds character limit")
    for char in value:
        codepoint = ord(char)
        if 0xD800 <= codepoint <= 0xDFFF:
            raise ValueError("lone surrogates are not allowed")
        if char not in "\r\n\t" and unicodedata.category(char) == "Cc":
            raise ValueError("control characters are not allowed")
    if len(value.encode("utf-8")) > MAX_CLIPBOARD_UTF8_BYTES:
        raise ValueError("clipboard text exceeds byte limit")
    return value


def sanitize_clipboard_output(value: str) -> tuple[str, bool]:
    """Sanitize and truncate PC clipboard text for ``clipboard_data``."""
    truncated = False
    chars: list[str] = []
    byte_count = 0
    for char in value:
        codepoint = ord(char)
        if 0xD800 <= codepoint <= 0xDFFF:
            char = "\ufffd"
        elif char not in "\r\n\t" and unicodedata.category(char) == "Cc":
            continue
        if len(chars) >= MAX_CLIPBOARD_CHARS:
            truncated = True
            break
        encoded_len = len(char.encode("utf-8"))
        if byte_count + encoded_len > MAX_CLIPBOARD_UTF8_BYTES:
            truncated = True
            break
        chars.append(char)
        byte_count += encoded_len
    return "".join(chars), truncated


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)


def encode_message(message: BaseModel) -> str:
    """Serialize a server message to a JSON text frame."""
    return message.model_dump_json(exclude_none=True)
