"""Strict length-prefixed JSON IPC contract for ``PocketDeskHelper``.

Security invariants (docs/adr/0009-secure-desktop-helper.md):
- Hard 1 MiB message limit in both directions.
- Strict Pydantic models with ``extra="forbid"``.
- Key names are restricted to ``ALLOWED_KEYS``; text is capped at 256 chars.
- No shell, file, clipboard, pairing, or TLS operations exist on this pipe.
"""

from __future__ import annotations

import json
import struct
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from pocketdesk.protocol.messages import ALLOWED_KEYS

PIPE_NAME = r"\\.\pipe\PocketDeskHelper"
MAX_IPC_MESSAGE_BYTES = 1 << 20  # 1 MiB
LENGTH_HEADER = struct.Struct(">I")
MAX_TEXT_CHARS = 256
MAX_HOTKEY_KEYS = 4


class IpcError(ValueError):
    """Raised when an IPC frame is malformed or violates limits."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PingReq(_StrictModel):
    op: Literal["ping"]


class CaptureReq(_StrictModel):
    op: Literal["capture"]
    monitor: int = Field(default=1, ge=1, le=16)
    scale: float = Field(default=0.5, gt=0.05, le=1.0)
    quality: int = Field(default=60, ge=10, le=95)
    with_cursor: bool = True


class MoveReq(_StrictModel):
    op: Literal["move"]
    dx: int = Field(ge=-10000, le=10000)
    dy: int = Field(ge=-10000, le=10000)


class ClickReq(_StrictModel):
    op: Literal["click"]
    button: Literal["left", "right", "middle"] = "left"
    count: int = Field(default=1, ge=1, le=3)


class ButtonReq(_StrictModel):
    op: Literal["down", "up"]
    button: Literal["left", "right", "middle"] = "left"


class ScrollReq(_StrictModel):
    op: Literal["scroll"]
    dx: int = Field(ge=-500, le=500)
    dy: int = Field(ge=-500, le=500)


class ZoomReq(_StrictModel):
    op: Literal["zoom"]
    steps: int = Field(ge=-50, le=50)


def _validate_rect_bounds(value: list[int]) -> list[int]:
    if len(value) != 4 or value[2] <= 0 or value[3] <= 0:
        raise ValueError("rect must be [left, top, width, height] with w,h > 0")
    if (
        abs(value[0]) > 65536
        or abs(value[1]) > 65536
        or value[2] > 32768
        or value[3] > 32768
    ):
        raise ValueError("rect out of bounds")
    return value


class TapAbsReq(_StrictModel):
    op: Literal["tap_abs"]
    x: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    y: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    button: Literal["left", "right", "middle"] = "left"
    rect: list[int] | None = None

    @field_validator("rect")
    @classmethod
    def _validate_rect(cls, value: list[int] | None) -> list[int] | None:
        return _validate_rect_bounds(value) if value is not None else None


class PointerAbsReq(_StrictModel):
    op: Literal["pointer_abs"]
    action: Literal["down", "move", "up"]
    x: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    y: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    button: Literal["left", "right", "middle"] = "left"
    rect: list[int]

    @field_validator("rect")
    @classmethod
    def _validate_rect(cls, value: list[int]) -> list[int]:
        return _validate_rect_bounds(value)


class KeyReq(_StrictModel):
    op: Literal["key"]
    key: str
    action: Literal["press", "down", "up"] = "press"

    @field_validator("key")
    @classmethod
    def _validate_key(cls, value: str) -> str:
        lower = value.lower()
        if lower not in ALLOWED_KEYS:
            raise ValueError("unsupported key")
        return lower


class HotkeyReq(_StrictModel):
    op: Literal["hotkey"]
    keys: list[str] = Field(min_length=2, max_length=MAX_HOTKEY_KEYS)

    @field_validator("keys")
    @classmethod
    def _validate_keys(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for item in value:
            lower = item.lower()
            if lower not in ALLOWED_KEYS:
                raise ValueError("unsupported key")
            canonical = "win" if lower == "cmd" else lower
            if canonical in seen:
                raise ValueError("duplicate key in hotkey")
            seen.add(canonical)
            result.append(lower)
        return result


class TextReq(_StrictModel):
    op: Literal["text"]
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)

    @field_validator("text")
    @classmethod
    def _reject_surrogates(cls, value: str) -> str:
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
            raise ValueError("lone surrogate in text")
        return value


class ReleaseAllReq(_StrictModel):
    op: Literal["release_all"]


HelperRequest = Annotated[
    PingReq
    | CaptureReq
    | MoveReq
    | ClickReq
    | ButtonReq
    | ScrollReq
    | ZoomReq
    | TapAbsReq
    | PointerAbsReq
    | KeyReq
    | HotkeyReq
    | TextReq
    | ReleaseAllReq,
    Field(discriminator="op"),
]

_REQUEST_ADAPTER: TypeAdapter[HelperRequest] = TypeAdapter(HelperRequest)


class HelperResponse(_StrictModel):
    ok: bool
    error: str = ""
    code: str = ""
    desktop: str = ""
    session_id: int | None = None
    jpeg_b64: str = ""
    width: int = 0
    height: int = 0
    left: int = 0
    top: int = 0
    monitor_width: int = 0
    monitor_height: int = 0
    desktop_width: int = 0
    desktop_height: int = 0
    monitors: int = 0


def _reject_json_constant(value: str) -> None:
    raise IpcError(f"invalid JSON constant: {value}")


def encode_ipc_frame(payload: BaseModel | dict[str, object]) -> bytes:
    """Serialize a message with a 4-byte big-endian length prefix."""
    data = (
        payload.model_dump(exclude_none=True)
        if isinstance(payload, BaseModel)
        else payload
    )
    try:
        raw = json.dumps(
            data, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise IpcError("invalid IPC payload") from exc
    if len(raw) > MAX_IPC_MESSAGE_BYTES:
        raise IpcError(f"IPC frame exceeds {MAX_IPC_MESSAGE_BYTES} bytes")
    return LENGTH_HEADER.pack(len(raw)) + raw


def decode_ipc_request(raw: bytes) -> HelperRequest:
    """Parse and validate a raw UTF-8 JSON request body."""
    if len(raw) > MAX_IPC_MESSAGE_BYTES:
        raise IpcError("IPC request exceeds limit")
    try:
        parsed = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise IpcError("invalid IPC JSON") from exc
    try:
        return _REQUEST_ADAPTER.validate_python(parsed)
    except Exception as exc:
        raise IpcError("invalid IPC request") from exc


def decode_ipc_response(raw: bytes) -> HelperResponse:
    """Parse and validate a raw UTF-8 JSON response body."""
    if len(raw) > MAX_IPC_MESSAGE_BYTES:
        raise IpcError("IPC response exceeds limit")
    try:
        parsed = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise IpcError("invalid IPC JSON") from exc
    try:
        return HelperResponse.model_validate(parsed)
    except Exception as exc:
        raise IpcError("invalid IPC response") from exc
