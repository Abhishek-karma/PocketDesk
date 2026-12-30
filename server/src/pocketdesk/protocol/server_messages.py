"""Pydantic models for server-to-client v1 messages."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from pocketdesk.protocol.base import _Model


class Challenge(_Model):
    t: Literal["challenge"] = "challenge"
    v: int = 2
    nonce: str
    server: str
    identity: str | None = None
    methods: list[str] = Field(default_factory=lambda: ["device_key", "legacy_token"])


class PairOk(_Model):
    t: Literal["pair_ok"] = "pair_ok"
    device_id: str
    server_identity: str
    trust: str
    permissions: list[str]


class HelloOk(_Model):
    t: Literal["hello_ok"] = "hello_ok"
    v: int
    server: str
    os: Literal["windows", "macos", "linux"]
    caps: list[str]
    server_key: str | None = None
    fingerprint: str | None = None
    # v2 only; omitted for v1 (keeps v1 golden output unchanged).
    permissions: list[str] | None = None


class Permissions(_Model):
    t: Literal["permissions"] = "permissions"
    permissions: list[str]
    session: str


class Pong(_Model):
    t: Literal["pong"] = "pong"
    n: int


class ControlGranted(_Model):
    t: Literal["control_granted"] = "control_granted"
    session: str


class ControlDenied(_Model):
    t: Literal["control_denied"] = "control_denied"
    code: str = "controller_busy"
    holder: str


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


class FileCredit(_Model):
    t: Literal["file_credit"] = "file_credit"
    id: str
    bytes: int = Field(gt=0)


class ClipboardOk(_Model):
    t: Literal["clipboard_ok"] = "clipboard_ok"


class ClipboardData(_Model):
    t: Literal["clipboard_data"] = "clipboard_data"
    s: str
    truncated: bool = False


class ClipboardChanged(_Model):
    t: Literal["clipboard_changed"] = "clipboard_changed"
    s: str
    truncated: bool = False


class AudioStarted(_Model):
    t: Literal["audio_started"] = "audio_started"
    codec: Literal["opus"] = "opus"
    sample_rate: int = 48_000
    channels: int = 2
    frame_ms: int = 20


class AudioStopped(_Model):
    t: Literal["audio_stopped"] = "audio_stopped"
    reason: str = "stopped"


def error(code: str, msg: str, transfer_id: str | None = None) -> Error:
    return Error(code=code, msg=msg, id=transfer_id)
