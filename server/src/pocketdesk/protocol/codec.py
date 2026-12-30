"""Binary frame codec for the two v1 frame types."""

from __future__ import annotations

import struct
from dataclasses import dataclass

SCREEN_FRAME = 0x01
FILE_CHUNK = 0x02
AUDIO_FRAME = 0x03
SCREEN_HEADER_SIZE = 9
FILE_HEADER_SIZE = 17
AUDIO_HEADER_SIZE = 5
MAX_AUDIO_PACKET_BYTES = 4096
MAX_AUDIO_FRAME = AUDIO_HEADER_SIZE + MAX_AUDIO_PACKET_BYTES
MAX_CHUNK_BYTES = 65_536
# R10 credit mode permits larger writes; legacy chunks keep the v1 limit.
MAX_CREDIT_CHUNK_BYTES = 256 * 1024
MAX_CREDIT_BINARY_FRAME = FILE_HEADER_SIZE + MAX_CREDIT_CHUNK_BYTES
# Screen frames are single WebSocket messages (not chunked); 512 KiB lets the
# Sharp preset fit at 1080p without silently killing the stream.
MAX_SCREEN_JPEG_BYTES = 512 * 1024
# Largest frame a client may send: a 0x02 file chunk.
MAX_BINARY_FRAME = FILE_HEADER_SIZE + MAX_CHUNK_BYTES


class CodecError(ValueError):
    """Raised when a binary frame header is malformed."""


@dataclass(frozen=True)
class FileChunkFrame:
    id: str
    data: bytes


def binary_type(frame: bytes) -> int | None:
    """Return the type byte of a non-empty frame, else ``None``."""
    return frame[0] if frame else None


def encode_screen_frame(seq: int, width: int, height: int, jpeg: bytes) -> bytes:
    """Build a ``0x01`` screen frame."""
    if not 0 <= seq <= 2**32 - 1:
        raise CodecError("sequence out of range")
    if not 0 <= width <= 65535 or not 0 <= height <= 65535:
        raise CodecError("dimensions out of range")
    return struct.pack(">BIHH", SCREEN_FRAME, seq, width, height) + jpeg


def decode_screen_frame(frame: bytes) -> tuple[int, int, int, bytes] | None:
    """Decode a ``0x01`` frame; return ``(seq, width, height, jpeg)``."""
    if len(frame) < SCREEN_HEADER_SIZE or frame[0] != SCREEN_FRAME:
        return None
    _marker, seq, width, height = struct.unpack(">BIHH", frame[:SCREEN_HEADER_SIZE])
    return seq, width, height, frame[SCREEN_HEADER_SIZE:]


def encode_file_chunk(
    transfer_id: str, chunk: bytes, *, max_bytes: int = MAX_CHUNK_BYTES
) -> bytes:
    """Build a ``0x02`` file chunk frame with an explicit payload limit."""
    if not 1 <= len(transfer_id) <= 16 or not transfer_id.isascii():
        raise CodecError("transfer id must be 1-16 ASCII characters")
    if len(chunk) > max_bytes:
        raise CodecError(f"chunk exceeds {max_bytes} bytes")
    return bytes([FILE_CHUNK]) + transfer_id.encode("ascii").ljust(16, b"\x00") + chunk


def decode_file_chunk(frame: bytes) -> FileChunkFrame:
    """Decode and validate a ``0x02`` frame."""
    if len(frame) < FILE_HEADER_SIZE or frame[0] != FILE_CHUNK:
        raise CodecError("invalid file chunk frame")
    try:
        transfer_id = frame[1:FILE_HEADER_SIZE].rstrip(b"\x00").decode("ascii")
    except UnicodeDecodeError as exc:
        raise CodecError("transfer id is not ASCII") from exc
    if not 1 <= len(transfer_id) <= 16:
        raise CodecError("invalid transfer id")
    return FileChunkFrame(transfer_id, frame[FILE_HEADER_SIZE:])


def encode_audio_frame(seq: int, packet: bytes) -> bytes:
    """Build a ``0x03`` server-to-client Opus audio frame."""
    if not 0 <= seq <= 2**32 - 1:
        raise CodecError("audio sequence out of range")
    if len(packet) > MAX_AUDIO_PACKET_BYTES:
        raise CodecError("audio packet too large")
    return struct.pack(">BI", AUDIO_FRAME, seq) + packet


def decode_audio_frame(frame: bytes) -> tuple[int, bytes] | None:
    """Decode a ``0x03`` frame; return ``(seq, opus_packet)`` or ``None``."""
    if len(frame) < AUDIO_HEADER_SIZE or frame[0] != AUDIO_FRAME:
        return None
    _marker, seq = struct.unpack(">BI", frame[:AUDIO_HEADER_SIZE])
    return seq, frame[AUDIO_HEADER_SIZE:]
