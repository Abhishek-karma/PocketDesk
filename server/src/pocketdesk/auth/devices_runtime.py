"""Device record store with atomic, idempotent migration from legacy tokens."""

from __future__ import annotations

import hashlib
import stat
import threading
from dataclasses import replace
from pathlib import Path

# Persist last_seen at most this often; first use and revocations always save.
LAST_SEEN_SAVE_INTERVAL_S = 30.0
DEVICE_ID_BYTES = 16
STORE_VERSION = 1
TRUST_ATTENDED_ONLY = "attended_only"
TRUST_TRUSTED_ATTENDED = "trusted_attended"
TRUST_TRUSTED_UNATTENDED = "trusted_unattended"
VALID_TRUST_STATES = frozenset(
    {TRUST_ATTENDED_ONLY, TRUST_TRUSTED_ATTENDED, TRUST_TRUSTED_UNATTENDED}
)
# Least-privilege v2 set for legacy bearer tokens (docs/PROTOCOL-V2.md §4.2).
LEGACY_PERMISSIONS: tuple[str, ...] = (
    "input.pointer",
    "input.keyboard",
    "input.media",
    "screen.view",
    "files.upload",
)


def token_hash(token: str) -> str:
    """Hash a token for storage. Plaintext tokens are never persisted or logged."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _as_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("expected a number")
    return float(value)


from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pocketdesk.clock import Clock

    from .devices import DeviceRecord


class DeviceStoreProtocol(Protocol):
    path: Path
    _clock: Clock
    _legacy_path: Path | None
    _devices: dict[str, DeviceRecord]
    _by_token_hash: dict[str, str]
    _lock: threading.RLock
    revoke_hook: Callable[[str], None] | None
    unattended_off_hook: Callable[[str], None] | None
    policy_hook: Callable[[str], None] | None

    def _save(self) -> None: ...
    def _sync_unattended(
        self, trust: str, permissions: tuple[str, ...]
    ) -> tuple[str, ...]: ...
    def _notify_policy(self, device_id: str) -> None: ...
    def _notify_revoke(self, record: DeviceRecord) -> None: ...


class DeviceStoreMixin(DeviceStoreProtocol):
    def lookup_token(self, token: str) -> DeviceRecord | None:
        """Return the device for a legacy token without touching last_seen."""
        digest = token_hash(token)
        with self._lock:
            device_id = self._by_token_hash.get(digest)
            return self._devices.get(device_id) if device_id is not None else None

    def authenticate_token(self, token: str) -> tuple[DeviceRecord | None, bool]:
        """Verify a legacy token; returns the device and its first-use flag."""
        digest = token_hash(token)
        with self._lock:
            device_id = self._by_token_hash.get(digest)
            if device_id is None:
                return None, False
            record = self._devices.get(device_id)
            if record is None or record.token_hash != digest:
                return None, False
            first_use = not record.first_used
            now = self._clock.now()
            updated = replace(record, last_seen=now, first_used=True)
            self._devices[device_id] = updated
            if first_use or now - record.last_seen >= LAST_SEEN_SAVE_INTERVAL_S:
                self._save()
            return updated, first_use

    def get(self, device_id: str) -> DeviceRecord | None:
        with self._lock:
            return self._devices.get(device_id)

    def get_by_token_hash(self, digest: str) -> DeviceRecord | None:
        with self._lock:
            device_id = self._by_token_hash.get(digest)
            return self._devices.get(device_id) if device_id is not None else None

    def set_permissions(
        self, device_id: str, permissions: tuple[str, ...] | list[str]
    ) -> bool:
        changed = False
        with self._lock:
            record = self._devices.get(device_id)
            if record is None:
                return False
            updated = replace(record, permissions=tuple(permissions))
            changed = updated.permissions != record.permissions
            self._devices[device_id] = updated
            self._save()
        if changed:
            self._notify_policy(device_id)
        return True

    update_permissions = set_permissions
    set_device_permissions = set_permissions

    def set_trust(self, device_id: str, trust: str) -> bool:
        """Change one device's trust state and sync the `unattended` permission.

        Turning unattended off calls ``unattended_off_hook`` so live sessions
        close at once.
        """
        if trust not in VALID_TRUST_STATES:
            raise ValueError("bad trust state")
        turned_off = False
        with self._lock:
            record = self._devices.get(device_id)
            if record is None:
                return False
            permissions = self._sync_unattended(trust, record.permissions)
            if record.trust == trust and permissions == record.permissions:
                return True
            turned_off = (
                record.trust == TRUST_TRUSTED_UNATTENDED
                and trust != TRUST_TRUSTED_UNATTENDED
            )
            self._devices[device_id] = replace(
                record, trust=trust, permissions=permissions
            )
            self._save()
        self._notify_policy(device_id)
        if turned_off and self.unattended_off_hook is not None:
            self.unattended_off_hook(device_id)
        return True

    def _notify_policy(self, device_id: str) -> None:
        if self.policy_hook is not None:
            self.policy_hook(device_id)

    def revoke(self, device_id: str) -> bool:
        """Revoke one device by id, remove its token and notify the revoke hook."""
        with self._lock:
            record = self._devices.pop(device_id, None)
            if record is None:
                return False
            if record.token_hash is not None:
                self._by_token_hash.pop(record.token_hash, None)
            self._save()
            self._notify_revoke(record)
            return True

    def find(self, digest: str) -> DeviceRecord | None:
        """Find a device by device id (key-only digest) or token hash."""
        with self._lock:
            record = self._devices.get(digest)
            if record is not None:
                return record
            device_id = self._by_token_hash.get(digest)
            return self._devices.get(device_id) if device_id is not None else None

    def revoke_hash(self, digest: str) -> bool:
        """Revoke the device that owns this token hash or device id digest."""
        with self._lock:
            device_id = self._by_token_hash.get(digest)
            if device_id is None:
                device_id = digest if digest in self._devices else None
            if device_id is None:
                return False
            return self.revoke(device_id)

    def revoke_all(self) -> None:
        """Revoke every device."""
        with self._lock:
            records = tuple(self._devices.values())
            self._devices.clear()
            self._by_token_hash.clear()
            self._save()
            for record in records:
                self._notify_revoke(record)

    def all(self) -> tuple[DeviceRecord, ...]:
        """Return a snapshot of stored device records."""
        with self._lock:
            return tuple(self._devices.values())

    def add_upload(self, device_id: str, name: str, size: int) -> None:
        """Record a completed file for current per-device storage quotas."""
        if size < 0:
            raise ValueError("upload size must be non-negative")
        with self._lock:
            record = self._devices.get(device_id)
            if record is None:
                raise KeyError(device_id)
            upload_files = dict(record.upload_files)
            upload_files[name] = size
            self._devices[device_id] = replace(record, upload_files=upload_files)
            try:
                self._save()
            except OSError:
                self._devices[device_id] = record
                raise

    def reconcile_uploads(self, device_id: str, directory: Path) -> int:
        """Count only owned files that still exist with their saved size."""
        with self._lock:
            record = self._devices.get(device_id)
            if record is None:
                return 0
            root = directory.resolve()
            kept: dict[str, int] = {}
            for name, size in record.upload_files.items():
                raw_path = root / name
                if raw_path.is_symlink():
                    continue
                path = raw_path.resolve()
                if path.parent != root:
                    continue
                try:
                    info = path.stat()
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode) and info.st_size == size:
                    kept[name] = size
            if kept != record.upload_files:
                self._devices[device_id] = replace(record, upload_files=kept)
                try:
                    self._save()
                except OSError:
                    self._devices[device_id] = record
                    raise
            return sum(kept.values())

    def _notify_revoke(self, record: DeviceRecord) -> None:
        if self.revoke_hook is None:
            return
        # Live v1 sessions are keyed by token hash; future key-only devices use id.
        self.revoke_hook(record.token_hash or record.device_id)
