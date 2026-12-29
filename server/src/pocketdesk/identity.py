"""Server identity key used for v2 host verification."""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)


class ServerIdentity:
    def __init__(self, private_key: Ed25519PrivateKey) -> None:
        self.private_key = private_key
        self.public_key = private_key.public_key()

    @property
    def public_bytes(self) -> bytes:
        return self.public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.public_bytes).hexdigest()

    def sign(self, data: bytes) -> bytes:
        return self.private_key.sign(data)

    @staticmethod
    def load_or_create(path: Path) -> ServerIdentity:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raw = path.read_bytes()
            private_key = Ed25519PrivateKey.from_private_bytes(raw)
            return ServerIdentity(private_key)
        private_key = Ed25519PrivateKey.generate()
        raw = private_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        from pocketdesk.fs_security import restrict_file

        if os.name == "posix":
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, raw)
            finally:
                os.close(fd)
        else:
            path.write_bytes(raw)
        restrict_file(path)
        return ServerIdentity(private_key)

    @staticmethod
    def public_from_b64(value: str) -> Ed25519PublicKey:
        raw = base64.b64decode(value, validate=True)
        return Ed25519PublicKey.from_public_bytes(raw)


def verify_signature(public_key_b64: str, data: bytes, signature_b64: str) -> bool:
    try:
        public_key = ServerIdentity.public_from_b64(public_key_b64)
        signature = base64.b64decode(signature_b64, validate=True)
        public_key.verify(signature, data)
        return True
    except Exception:  # noqa: BLE001
        return False
