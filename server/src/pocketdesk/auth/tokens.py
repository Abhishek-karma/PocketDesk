"""Device token issuance, SHA-256-only storage, verification and revocation."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from pocketdesk.clock import Clock
from pocketdesk.fs_security import restrict_file

# Persist last_seen at most this often; first use and revocations always save.
LAST_SEEN_SAVE_INTERVAL_S = 30.0


@dataclass(frozen=True)
class TokenRecord:
    hash: str
    device: str
    created: float
    last_seen: float
    first_used: bool = False


def token_hash(token: str) -> str:
    """Hash a token for storage. Plaintext tokens are never persisted or logged."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class TokenStore:
    """Persistent store of hashed device tokens."""

    def __init__(self, path: Path, clock: Clock) -> None:
        self._path = path
        self._clock = clock
        self._records: dict[str, TokenRecord] = {}
        self._lock = threading.RLock()
        self.revoke_hook: Callable[[str], None] | None = None
        self._load()

    def _load(self) -> None:
        if not self._path.is_file():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        if not isinstance(raw, dict):
            return
        for key, value in raw.items():
            if not isinstance(key, str) or not isinstance(value, dict):
                continue
            try:
                created = float(value["created"])
                last_seen = float(value["last_seen"])
                self._records[key] = TokenRecord(
                    hash=key,
                    device=str(value["device"]),
                    created=created,
                    last_seen=last_seen,
                    first_used=bool(value.get("first_used", last_seen != created)),
                )
            except (KeyError, TypeError, ValueError):
                continue

    def _save(self) -> None:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = {key: asdict(record) for key, record in self._records.items()}
            temporary = self._path.with_name(f"{self._path.name}.tmp")
            temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            restrict_file(temporary)
            os.replace(temporary, self._path)

    def issue(self, device: str) -> str:
        """Issue a new 256-bit token; return the plaintext once."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock.now()
            self._records[token_hash(token)] = TokenRecord(
                token_hash(token), device, now, now
            )
            self._save()
        return token

    def lookup(self, token: str) -> TokenRecord | None:
        """Return a record without updating its last-seen time."""
        with self._lock:
            return self._records.get(token_hash(token))

    def verify(self, token: str) -> TokenRecord | None:
        """Return the record for a valid token, updating its last-seen time."""
        record, _ = self.authenticate(token)
        return record

    def authenticate(self, token: str) -> tuple[TokenRecord | None, bool]:
        """Verify a token in one pass; returns ``(record, first_use)``.

        ``first_use`` is true only the first time a token authenticates, so
        the PC notification is not repeated on every reconnect.
        """
        digest = token_hash(token)
        with self._lock:
            record = self._records.get(digest)
            if record is None:
                return None, False
            first_use = not record.first_used
            now = self._clock.now()
            updated = replace(record, last_seen=now, first_used=True)
            self._records[digest] = updated
            if first_use or now - record.last_seen >= LAST_SEEN_SAVE_INTERVAL_S:
                self._save()
            return updated, first_use

    def revoke(self, token: str) -> bool:
        """Revoke one token by its plaintext value."""
        return self.revoke_hash(token_hash(token))

    def revoke_hash(self, digest: str) -> bool:
        """Revoke one token by its stored SHA-256 hash."""
        with self._lock:
            existed = self._records.pop(digest, None) is not None
            if existed:
                self._save()
                if self.revoke_hook is not None:
                    self.revoke_hook(digest)
            return existed

    def revoke_all(self) -> None:
        """Revoke every device."""
        with self._lock:
            digests = tuple(self._records)
            self._records.clear()
            self._save()
            if self.revoke_hook is not None:
                for digest in digests:
                    self.revoke_hook(digest)

    def all(self) -> tuple[TokenRecord, ...]:
        """Return a snapshot of stored records (hashes only)."""
        with self._lock:
            return tuple(self._records.values())
