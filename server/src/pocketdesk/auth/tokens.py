"""v1 token authentication view over the device record store."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pocketdesk.auth.devices import DeviceRecord, DeviceStore, token_hash
from pocketdesk.clock import Clock

__all__ = ["TokenRecord", "TokenStore", "token_hash"]


@dataclass(frozen=True)
class TokenRecord:
    hash: str
    device: str
    created: float
    last_seen: float
    first_used: bool = False
    device_id: str = ""
    permissions: tuple[str, ...] = ()
    trust: str = "trusted_attended"


def _view(record: DeviceRecord) -> TokenRecord:
    return TokenRecord(
        # Key-only v2 devices use the device id as their live-session digest.
        hash=record.token_hash or record.device_id,
        device=record.name,
        created=record.created,
        last_seen=record.last_seen,
        first_used=record.first_used,
        device_id=record.device_id,
        permissions=record.permissions,
        trust=record.trust,
    )


class TokenStore:
    """Keep the v1 token API while records live in :class:`DeviceStore`.

    A ``tokens.json`` path keeps existing callers working: the active store is
    the sibling ``devices.json`` and ``tokens.json`` is migrated and left in
    place for rollback.
    """

    def __init__(self, path: Path, clock: Clock) -> None:
        legacy_path = path if path.name == "tokens.json" else None
        device_path = (
            path.with_name("devices.json") if path.name == "tokens.json" else path
        )
        self._store = DeviceStore(device_path, clock, legacy_path=legacy_path)
        self._path = self._store.path

    @property
    def revoke_hook(self) -> Callable[[str], None] | None:
        return self._store.revoke_hook

    @revoke_hook.setter
    def revoke_hook(self, callback: Callable[[str], None] | None) -> None:
        self._store.revoke_hook = callback

    @property
    def devices(self) -> DeviceStore:
        """The underlying device record store."""
        return self._store

    def issue(self, device: str, public_key: str | None = None) -> str:
        """Issue a new 256-bit token; return the plaintext once."""
        return self._store.issue_token(device, public_key=public_key)

    def lookup(self, token: str) -> TokenRecord | None:
        """Return a record without updating its last-seen time."""
        record = self._store.lookup_token(token)
        return _view(record) if record is not None else None

    def verify(self, token: str) -> TokenRecord | None:
        """Return the record for a valid token, updating its last-seen time."""
        record, _ = self.authenticate(token)
        return record

    def authenticate(self, token: str) -> tuple[TokenRecord | None, bool]:
        """Verify a token in one pass; returns ``(record, first_use)``."""
        record, first_use = self._store.authenticate_token(token)
        return (_view(record), first_use) if record is not None else (None, False)

    def revoke(self, token: str) -> bool:
        """Revoke one token by its plaintext value."""
        return self._store.revoke_hash(token_hash(token))

    def revoke_hash(self, digest: str) -> bool:
        """Revoke one token by its stored SHA-256 hash."""
        return self._store.revoke_hash(digest)

    def revoke_all(self) -> None:
        """Revoke every device."""
        self._store.revoke_all()

    def all(self) -> tuple[TokenRecord, ...]:
        """Return a snapshot of stored records (hashes only)."""
        return tuple(_view(record) for record in self._store.all())
