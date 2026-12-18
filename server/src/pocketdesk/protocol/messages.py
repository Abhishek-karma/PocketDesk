"""Pydantic models for every v1 message. Mirrors docs/PROTOCOL.md."""

from __future__ import annotations

import json
import unicodedata
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    field_validator,
)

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


class Hello(_Model):
    t: Literal["hello"]
    v: int
    token: str
    device: str = Field(min_length=1, max_length=64)

    @field_validator("device", mode="before")
    @classmethod
    def _clean_device(cls, value: object) -> str:
        return clean_device_name(value)


class Ping(_Model):
    t: Literal["ping"]
    n: int


class Move(_Model):
    t: Literal["move"]
    dx: int = Field(ge=-32768, le=32767)
    dy: int = Field(ge=-32768, le=32767)


class Click(_Model):
    t: Literal["click"]
    b: _BUTTON
    n: Literal[1, 2] = 1


class Down(_Model):
    t: Literal["down"]
    b: _BUTTON


class Up(_Model):
    t: Literal["up"]
    b: _BUTTON


class Scroll(_Model):
    t: Literal["scroll"]
    dx: int = Field(ge=-32768, le=32767)
    dy: int = Field(ge=-32768, le=32767)


class Zoom(_Model):
    t: Literal["zoom"]
    d: int = Field(ge=-10, le=10)

    @field_validator("d")
    @classmethod
    def _nonzero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("d must not be zero")
        return value


class TapAbs(_Model):
    t: Literal["tap_abs"]
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    b: _BUTTON = "left"

    @field_validator("b", mode="before")
    @classmethod
    def _tap_abs_button(cls, value: object) -> _BUTTON:
        if value is None:
            return "left"
        if value not in {"left", "right", "middle"}:
            raise ValueError("tap_abs button must be left, right, or middle")
        return value


class PointerAbs(_Model):
    t: Literal["pointer_abs"]
    a: Literal["down", "move", "up"]
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    b: _BUTTON | None = Field(
        default=None, description="Required on down, optional on move/up"
    )

    @field_validator("b", mode="before")
    @classmethod
    def _pointer_abs_button(cls, value: object, info: ValidationInfo) -> _BUTTON | None:
        """Validate that button is provided on 'down' action."""
        if info.data.get("a") == "down" and value is None:
            raise ValueError("button 'b' is required on pointer_abs down action")
        if value is not None and value not in {"left", "right", "middle"}:
            raise ValueError("pointer_abs button must be left, right, or middle")
        return value


class Text(_Model):
    t: Literal["text"]
    s: str = Field(min_length=1, max_length=256)

    @field_validator("s")
    @classmethod
    def _printable(cls, value: str) -> str:
        for char in value:
            codepoint = ord(char)
            if 0xD800 <= codepoint <= 0xDFFF:
                raise ValueError("lone surrogates are not allowed")
            if char not in "\t\n" and unicodedata.category(char) == "Cc":
                raise ValueError("control characters are not allowed")
        return value


class Key(_Model):
    t: Literal["key"]
    k: str
    a: Literal["press", "down", "up"]


class Hotkey(_Model):
    t: Literal["hotkey"]
    keys: list[str] = Field(min_length=2, max_length=4)


class Media(_Model):
    t: Literal["media"]
    a: Literal["playpause", "next", "prev", "volup", "voldown", "mute"]


class Present(_Model):
    t: Literal["present"]
    a: Literal["next", "prev", "start", "end", "blank"]


class System(_Model):
    t: Literal["system"]
    a: Literal["lock", "sleep"]


class ScreenStart(_Model):
    t: Literal["screen_start"]
    fps: int = Field(default=15, ge=1, le=30)
    quality: int = Field(default=60, ge=10, le=100)
    scale: float = Field(default=0.5, ge=0.1, le=1.0)
    monitor: int = Field(default=1, ge=1)


class ScreenUpdate(_Model):
    t: Literal["screen_update"]
    fps: int | None = Field(default=None, ge=1, le=30)
    quality: int | None = Field(default=None, ge=10, le=100)
    scale: float | None = Field(default=None, ge=0.1, le=1.0)
    monitor: int | None = Field(default=None, ge=1)


class ScreenStop(_Model):
    t: Literal["screen_stop"]


class ScreenAck(_Model):
    t: Literal["screen_ack"]
    seq: int = Field(ge=0, le=2**32 - 1)


class FileBegin(_Model):
    t: Literal["file_begin"]
    id: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=0)


class FileEnd(_Model):
    t: Literal["file_end"]
    id: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FileCancel(_Model):
    t: Literal["file_cancel"]
    id: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")


class HelloOk(_Model):
    t: Literal["hello_ok"] = "hello_ok"
    v: int
    server: str
    os: Literal["windows", "macos", "linux"]
    caps: list[str]


class Pong(_Model):
    t: Literal["pong"] = "pong"
    n: int


class Caps(_Model):
    t: Literal["caps"] = "caps"
    caps: list[str]


class Error(_Model):
    t: Literal["error"] = "error"
    code: str
    msg: str
    id: str | None = None


class ScreenInfo(_Model):
    t: Literal["screen_info"] = "screen_info"
    w: int
    h: int
    sw: int
    sh: int
    mx: int
    my: int
    mw: int
    mh: int
    monitors: int


class FileOk(_Model):
    t: Literal["file_ok"] = "file_ok"
    id: str
    size: int


class FileProgress(_Model):
    t: Literal["file_progress"] = "file_progress"
    id: str
    bytes: int


CLIENT_MODELS = (
    Hello,
    Ping,
    Move,
    Click,
    Down,
    Up,
    Scroll,
    Zoom,
    TapAbs,
    PointerAbs,
    Text,
    Key,
    Hotkey,
    Media,
    Present,
    System,
    ScreenStart,
    ScreenUpdate,
    ScreenStop,
    ScreenAck,
    FileBegin,
    FileEnd,
    FileCancel,
)
MESSAGE_TYPES: frozenset[str] = frozenset(
    {
        "hello",
        "ping",
        "move",
        "click",
        "down",
        "up",
        "scroll",
        "zoom",
        "tap_abs",
        "pointer_abs",
        "text",
        "key",
        "hotkey",
        "media",
        "present",
        "system",
        "screen_start",
        "screen_update",
        "screen_stop",
        "screen_ack",
        "file_begin",
        "file_end",
        "file_cancel",
    }
)

ClientMessage = Annotated[
    Hello
    | Ping
    | Move
    | Click
    | Down
    | Up
    | Scroll
    | Zoom
    | TapAbs
    | PointerAbs
    | Text
    | Key
    | Hotkey
    | Media
    | Present
    | System
    | ScreenStart
    | ScreenUpdate
    | ScreenStop
    | ScreenAck
    | FileBegin
    | FileEnd
    | FileCancel,
    Field(discriminator="t"),
]
_ADAPTER: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


def parse_client_message(raw: str | bytes) -> BaseModel:
    """Parse and validate one text frame, or raise :class:`ProtocolError`."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("bad_message", "frame is not valid UTF-8") from exc
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ProtocolError("bad_message", "frame is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ProtocolError("bad_message", "message must be a JSON object")

    msg_type = payload.get("t")
    if not isinstance(msg_type, str):
        raise ProtocolError("bad_message", "message is missing a valid 't'")
    if msg_type not in MESSAGE_TYPES:
        raise ProtocolError("unknown_type", "unknown message type")

    if msg_type == "key" and payload.get("k") not in ALLOWED_KEYS:
        raise ProtocolError("bad_key", "key is not on the allowlist")
    if msg_type == "hotkey":
        keys = payload.get("keys")
        if not isinstance(keys, list) or any(key not in ALLOWED_KEYS for key in keys):
            raise ProtocolError("bad_key", "key is not on the allowlist")
        modifiers = sum(1 for key in keys if key in MODIFIER_KEYS)
        if modifiers == 0 or len(keys) - modifiers > 1:
            raise ProtocolError(
                "bad_message", "hotkey needs a modifier and at most one key"
            )
        if set(keys) == {"ctrl", "alt", "delete"}:
            raise ProtocolError("forbidden", "Ctrl+Alt+Del is OS-restricted")

    try:
        return _ADAPTER.validate_python(payload)
    except ValidationError as exc:
        # Never echo the payload: it can contain typed text or tokens.
        raise ProtocolError("bad_message", "message fields are invalid") from exc


def encode_message(message: BaseModel) -> str:
    """Serialize a server message to a JSON text frame."""
    return message.model_dump_json(exclude_none=True)


def error(code: str, msg: str, transfer_id: str | None = None) -> Error:
    return Error(code=code, msg=msg, id=transfer_id)
