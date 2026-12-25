"""File upload storage, hashing, credit metadata and disk quotas."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil  # noqa: F401
import stat
import threading
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

from pocketdesk.auth.devices import DeviceStore
from pocketdesk.config import Settings

RECEIVED_DIR_NAME = "Received"
EXECUTABLE_EXTENSIONS = {
    ".exe",
    ".bat",
    ".cmd",
    ".ps1",
    ".msi",
    ".scr",
    ".vbs",
    ".js",
    ".hta",
    ".lnk",
    ".jar",
    ".reg",
    ".com",
}
INVALID_FILENAME_CHARS = '<>:"|?*'
RESERVED_NAMES = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{number}" for number in range(1, 10)),
    *(f"lpt{number}" for number in range(1, 10)),
}


class TransferError(Exception):
    """A file-transfer failure with a protocol error code."""

    def __init__(self, code: str, msg: str) -> None:
        super().__init__(msg)
        self.code = code
        self.msg = msg


@dataclass
class TransferSession:
    id: str
    owner: str
    name: str
    size: int
    path: Path
    handle: BinaryIO
    credit: bool
    granted: int = 0
    hasher: Any = field(default_factory=hashlib.sha256)
    received: int = 0
    last_activity: float = 0.0


def default_received_dir() -> Path:
    """The user-facing Received folder required by SECURITY.md §8."""
    return Path.home() / "PocketDesk" / RECEIVED_DIR_NAME


def _truncate_utf8(value: str, limit: int) -> str:
    encoded = value.encode("utf-8")
    if len(encoded) <= limit:
        return value
    for end in range(min(limit, len(encoded)), 0, -1):
        try:
            return encoded[:end].decode("utf-8")
        except UnicodeDecodeError:
            continue
    return ""


def _split_extension(name: str) -> tuple[str, str]:
    return os.path.splitext(name)


def _fit_name(stem: str, extension: str, suffix: str) -> str:
    """Build ``stem + suffix + extension`` within 255 UTF-8 bytes."""
    reserved = suffix.encode("utf-8") + extension.encode("utf-8")
    if len(reserved) > 255:
        extension = _truncate_utf8(extension, max(0, 255 - len(suffix.encode())))
        reserved = suffix.encode("utf-8") + extension.encode("utf-8")
    stem = _truncate_utf8(stem, max(0, 255 - len(reserved)))
    return f"{stem}{suffix}{extension}"


def sanitize_filename(name: str) -> str:
    """Sanitise a filename per SECURITY.md §8."""
    if not name:
        raise ValueError("empty filename")
    for char in name:
        if unicodedata.category(char) in {"Cc", "Cf", "Cs"}:
            raise ValueError("filename contains control characters")

    name = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    parts: list[str] = []
    for segment in name.replace("\\", "/").split("/"):
        if segment == "..":
            parts = parts[:-1] if parts else []
        elif segment not in {"", "."}:
            parts.append(segment)
    name = "_".join(parts)
    name = "".join("_" if char in INVALID_FILENAME_CHARS else char for char in name)
    name = name.strip(". ")
    name = re.sub(r"_+", "_", name)
    if not name:
        raise ValueError("empty filename")

    stem, extension = _split_extension(name)
    base = name.split(".", 1)[0].rstrip(" .").lower()
    if base in RESERVED_NAMES:
        raise ValueError(f"reserved Windows filename: {name}")
    if len(name.encode("utf-8")) > 255:
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:6]
        name = _fit_name(stem, extension, f"_{digest}")
    if len(name.encode("utf-8")) > 255:
        name = _truncate_utf8(name, 255)
    return name


def executable_allowed(name: str, allow_executables: bool) -> bool:
    """Return False when an executable should be rejected by this PC."""
    extension = Path(name).suffix.lower()
    return allow_executables or extension not in EXECUTABLE_EXTENSIONS


from .transfer_runtime import FileTransferServiceMixin


class FileTransferService(FileTransferServiceMixin):
    """Shared PC upload state with connection-scoped transfer ids."""

    def __init__(
        self,
        settings: Settings,
        received_dir: Path | None = None,
        *,
        device_saved: DeviceStore | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._directory = received_dir or default_received_dir()
        self._sessions: dict[tuple[object, str], TransferSession] = {}
        self._lock = threading.RLock()
        self._device_saved = device_saved
        self._clock = clock

    @property
    def directory(self) -> Path:
        return self._directory

    @property
    def credit_window(self) -> int:
        return self._settings.file_credit_window_bytes

    def _key(self, session_key: object | None) -> object:
        return self if session_key is None else session_key

    def _stored_bytes(self) -> int:
        active_paths = {session.path for session in self._sessions.values()}
        total = 0
        try:
            for entry in self._directory.iterdir():
                if entry in active_paths:
                    continue
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    total += info.st_size
        except OSError as exc:
            raise TransferError("internal", "could not check storage usage") from exc
        return total

    def active_ids(self, session_key: object | None = None) -> tuple[str, ...]:
        with self._lock:
            key = self._key(session_key)
            return tuple(
                transfer_id
                for owner, transfer_id in self._sessions
                if session_key is None or owner is key
            )

    def received(
        self, transfer_id: str, session_key: object | None = None
    ) -> int | None:
        with self._lock:
            session = self._sessions.get((self._key(session_key), transfer_id))
            return session.received if session is not None else None

    def begin(
        self,
        transfer_id: str,
        name: str,
        size: int,
        *,
        session_key: object | None = None,
        owner: str = "",
        credit: bool = False,
    ) -> None:
        with self._lock:
            now = self._clock()
            self._reap_expired_locked(now)
            key = (self._key(session_key), transfer_id)
            if key in self._sessions:
                raise TransferError("duplicate_id", "transfer id is already active")
            if size < 0 or size > self._settings.max_file_size_bytes:
                raise TransferError("too_large", "file exceeds the size limit")
            if len(self._sessions) >= self._settings.max_concurrent_transfers:
                raise TransferError("forbidden", "too many concurrent transfers")
            try:
                clean_name = sanitize_filename(name)
            except ValueError as exc:
                raise TransferError("forbidden", str(exc)) from exc
            if not executable_allowed(clean_name, self._settings.allow_executables):
                raise TransferError("forbidden", "executable files are not allowed")
            try:
                directory = self._directory
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise TransferError("internal", "could not create the file") from exc
            self._check_quota(owner, size, directory)
            try:
                path = directory / f".{secrets.token_hex(12)}.part"
                handle = path.open("xb")
            except OSError as exc:
                raise TransferError("internal", "could not create the file") from exc
            self._sessions[key] = TransferSession(
                id=transfer_id,
                owner=owner,
                name=clean_name,
                size=size,
                path=path,
                handle=handle,
                credit=credit,
                granted=min(size, self.credit_window) if credit else 0,
                last_activity=now,
            )
