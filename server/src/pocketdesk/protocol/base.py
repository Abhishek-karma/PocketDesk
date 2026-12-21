"""Shared v1 protocol constants, model base and validation helpers."""

from __future__ import annotations

import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict

PROTOCOL_VERSION = 1
MAX_TEXT_BYTES = 64 * 1024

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


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)


def encode_message(message: BaseModel) -> str:
    """Serialize a server message to a JSON text frame."""
    return message.model_dump_json(exclude_none=True)
