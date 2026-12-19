"""File transfer (phone → PC) with sanitization, hashing and size limits."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

from pocketdesk.config import Settings

RECEIVED_DIR_NAME = "Received"
EXECUTABLE_EXTENSIONS = {".exe", ".bat", ".cmd", ".ps1", ".msi", ".scr"}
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
    name: str
    size: int
    path: Path
    handle: BinaryIO
    hasher: Any = field(default_factory=hashlib.sha256)
    received: int = 0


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
    stem, extension = os.path.splitext(name)
    return stem, extension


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
    # Windows reserves CON, PRN, … with or without extensions, including
    # multi-dot names such as CON.tar.gz where the base before the first dot
    # is the device name.
    base = name.split(".", 1)[0].rstrip(" .").lower()
    if base in RESERVED_NAMES:
        raise ValueError(f"reserved Windows filename: {name}")

    if len(name.encode("utf-8")) > 255:
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:6]
        name = _fit_name(stem, extension, f"_{digest}")
    if len(name.encode("utf-8")) > 255:  # pathological extension
        name = _truncate_utf8(name, 255)
    return name


def executable_allowed(name: str, allow_executables: bool) -> bool:
    """Return False when an executable should be rejected by this PC."""
    extension = Path(name).suffix.lower()
    return allow_executables or extension not in EXECUTABLE_EXTENSIONS


class FileTransferService:
    """Per-connection upload state; all writes stay inside one directory."""

    def __init__(self, settings: Settings, received_dir: Path | None = None) -> None:
        self._settings = settings
        self._directory = received_dir or default_received_dir()
        self._sessions: dict[str, TransferSession] = {}

    @property
    def directory(self) -> Path:
        return self._directory

    def _ensure_directory(self) -> Path:
        self._directory.mkdir(parents=True, exist_ok=True)
        return self._directory

    def active_ids(self) -> tuple[str, ...]:
        return tuple(self._sessions)

    def received(self, transfer_id: str) -> int | None:
        session = self._sessions.get(transfer_id)
        return session.received if session is not None else None

    def begin(self, transfer_id: str, name: str, size: int) -> None:
        if transfer_id in self._sessions:
            raise TransferError("duplicate_id", "transfer id is already active")
        if size > self._settings.max_file_size_bytes:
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
            directory = self._ensure_directory()
            path = directory / f".{secrets.token_hex(12)}.part"
            handle = path.open("xb")
        except OSError as exc:
            raise TransferError("internal", "could not create the file") from exc
        self._sessions[transfer_id] = TransferSession(
            id=transfer_id,
            name=clean_name,
            size=size,
            path=path,
            handle=handle,
        )

    def chunk(self, transfer_id: str, data: bytes) -> int:
        session = self._sessions.get(transfer_id)
        if session is None:
            raise TransferError("bad_message", "unknown transfer id")
        if session.received + len(data) > session.size:
            self._discard(transfer_id)
            raise TransferError("bad_message", "chunk exceeds the declared size")
        try:
            session.handle.write(data)
        except OSError as exc:
            self._discard(transfer_id)
            raise TransferError("internal", "could not write the file") from exc
        session.hasher.update(data)
        session.received += len(data)
        return session.received

    def end(self, transfer_id: str, expected_sha256: str) -> tuple[str, int]:
        session = self._sessions.get(transfer_id)
        if session is None:
            raise TransferError("bad_message", "unknown transfer id")
        if session.received != session.size:
            self._discard(transfer_id)
            raise TransferError("bad_message", "received size does not match")
        actual = session.hasher.hexdigest()
        if not secrets.compare_digest(actual, expected_sha256):
            self._discard(transfer_id)
            raise TransferError("checksum_mismatch", "file checksum mismatch")
        try:
            session.handle.close()
        except OSError as exc:
            self._discard(transfer_id)
            raise TransferError("internal", "could not finalize the file") from exc
        path: Path | None = None
        try:
            for _ in range(10_000):
                candidate = self._final_path(session.name)
                try:
                    os.link(session.path, candidate)
                    path = candidate
                    break
                except FileExistsError:
                    continue
            if path is None:
                raise TransferError("internal", "could not choose a filename")
        except TransferError:
            self._discard(transfer_id)
            raise
        except OSError as exc:
            self._discard(transfer_id)
            raise TransferError("internal", "could not save the file") from exc
        try:
            session.path.unlink(missing_ok=True)
        except OSError:
            pass
        self._sessions.pop(transfer_id, None)
        return path.name, session.size

    def cancel(self, transfer_id: str) -> None:
        if transfer_id not in self._sessions:
            raise TransferError("bad_message", "unknown transfer id")
        self._discard(transfer_id)
        raise TransferError("cancelled", "transfer cancelled")

    def cleanup(self, transfer_id: str) -> None:
        self._discard(transfer_id)

    def cleanup_all(self) -> None:
        for transfer_id in tuple(self._sessions):
            self._discard(transfer_id)

    def _discard(self, transfer_id: str) -> None:
        session = self._sessions.pop(transfer_id, None)
        if session is None:
            return
        try:
            session.handle.close()
        except OSError:
            pass
        try:
            session.path.unlink(missing_ok=True)
        except OSError:
            pass

    def _final_path(self, name: str) -> Path:
        directory = self._directory.resolve()
        stem, extension = _split_extension(name)
        for counter in range(10_000):
            if counter == 0:
                candidate = name
            else:
                candidate = _fit_name(stem, extension, f" ({counter})")
            path = (directory / candidate).resolve()
            if directory not in path.parents:
                raise TransferError("forbidden", "invalid destination")
            if not path.exists():
                return path
        raise TransferError("forbidden", "no available filename")
