"""Pydantic models and parser for client-to-server v1 messages."""

from __future__ import annotations

import json
import unicodedata
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    Field,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    field_validator,
)

from pocketdesk.protocol.base import (
    _BUTTON,
    ALLOWED_KEYS,
    MAX_CLIPBOARD_CHARS,
    MODIFIER_KEYS,
    ProtocolError,
    _Model,
    clean_device_name,
    validate_clipboard_text,
)


class Hello(_Model):
    t: Literal["hello"]
    v: int
    token: str
    device: str = Field(min_length=1, max_length=64)

    @field_validator("device", mode="before")
    @classmethod
    def _clean_device(cls, value: object) -> str:
        return clean_device_name(value)


class PairRequest(_Model):
    t: Literal["pair_request"]
    code: str = Field(min_length=6, max_length=6)
    device: str = Field(min_length=1, max_length=64)
    device_key: str = Field(min_length=1, max_length=512)
    alg: str = "ed25519"

    @field_validator("device", mode="before")
    @classmethod
    def _clean_device(cls, value: object) -> str:
        return clean_device_name(value)


class HelloV2(_Model):
    t: Literal["hello_v2"]
    v: int
    device_id: str = Field(min_length=0, max_length=64)
    nonce: str = Field(min_length=1, max_length=128)
    signature: str = Field(min_length=0, max_length=256)
    token: str | None = None
    timestamp: int | None = None
    resume_session: str | None = None


class ControlRequest(_Model):
    t: Literal["control_request"]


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


class KeyBatch(_Model):
    """Ordered batch of key-press actions in one text message (additive)."""

    t: Literal["key_batch"]
    keys: list[str] = Field(min_length=1, max_length=64)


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


class AudioStart(_Model):
    t: Literal["audio_start"]


class AudioStop(_Model):
    t: Literal["audio_stop"]


class FileBegin(_Model):
    t: Literal["file_begin"]
    id: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=0)
    credit: bool | None = Field(default=None)


class FileCreditRequest(_Model):
    t: Literal["file_credit_request"]
    id: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")


class FileEnd(_Model):
    t: Literal["file_end"]
    id: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FileCancel(_Model):
    t: Literal["file_cancel"]
    id: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")


class ClipboardSet(_Model):
    t: Literal["clipboard_set"]
    s: str = Field(max_length=MAX_CLIPBOARD_CHARS)

    @field_validator("s")
    @classmethod
    def _valid_clipboard_text(cls, value: str) -> str:
        return validate_clipboard_text(value)


class ClipboardGet(_Model):
    t: Literal["clipboard_get"]


class ClipboardWatch(_Model):
    t: Literal["clipboard_watch"]
    enabled: bool


CLIENT_MODELS = (
    Hello,
    PairRequest,
    HelloV2,
    ControlRequest,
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
    KeyBatch,
    Hotkey,
    Media,
    Present,
    System,
    ScreenStart,
    ScreenUpdate,
    ScreenStop,
    ScreenAck,
    AudioStart,
    AudioStop,
    FileBegin,
    FileCreditRequest,
    FileEnd,
    FileCancel,
    ClipboardSet,
    ClipboardGet,
    ClipboardWatch,
)
MESSAGE_TYPES: frozenset[str] = frozenset(
    {
        "hello",
        "pair_request",
        "hello_v2",
        "control_request",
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
        "key_batch",
        "hotkey",
        "media",
        "present",
        "system",
        "screen_start",
        "screen_update",
        "screen_stop",
        "screen_ack",
        "audio_start",
        "audio_stop",
        "file_begin",
        "file_credit_request",
        "file_end",
        "file_cancel",
        "clipboard_set",
        "clipboard_get",
        "clipboard_watch",
    }
)

ClientMessage = Annotated[
    Hello
    | PairRequest
    | HelloV2
    | ControlRequest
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
    | KeyBatch
    | Hotkey
    | Media
    | Present
    | System
    | ScreenStart
    | ScreenUpdate
    | ScreenStop
    | ScreenAck
    | AudioStart
    | AudioStop
    | FileBegin
    | FileCreditRequest
    | FileEnd
    | FileCancel
    | ClipboardSet
    | ClipboardGet
    | ClipboardWatch,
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
    if msg_type == "key_batch":
        keys = payload.get("keys")
        if isinstance(keys, list) and any(key not in ALLOWED_KEYS for key in keys):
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
