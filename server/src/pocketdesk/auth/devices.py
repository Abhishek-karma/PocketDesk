"""Device record store with atomic, idempotent migration from legacy tokens."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pocketdesk.clock import Clock
from pocketdesk.fs_security import restrict_file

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


@dataclass(frozen=True)
class DeviceRecord:
    """One paired device. ``token_hash`` is the legacy bearer-token marker."""

    device_id: str
    name: str
    token_hash: str | None
    public_key: str | None
    permissions: tuple[str, ...]
    trust: str
    created: float
    last_seen: float
    first_used: bool = False
    upload_files: dict[str, int] = field(default_factory=dict)

    @property
    def upload_bytes(self) -> int:
        return sum(self.upload_files.values())


from .devices_runtime import DeviceStoreMixin


class DeviceStore(DeviceStoreMixin):
    """Persistent device records with legacy ``tokens.json`` migration."""

    def __init__(
        self, path: Path, clock: Clock, legacy_path: Path | None = None
    ) -> None:
        self.path = path
        self._clock = clock
        if legacy_path is None and path.name == "devices.json":
            legacy_path = path.with_name("tokens.json")
        self._legacy_path = legacy_path
        self._devices: dict[str, DeviceRecord] = {}
        self._by_token_hash: dict[str, str] = {}
        self._lock = threading.RLock()
        self.revoke_hook: Callable[[str], None] | None = None
        # Called with a device id when unattended access is turned off.
        self.unattended_off_hook: Callable[[str], None] | None = None
        # Called with a device id when trust or permissions change.
        self.policy_hook: Callable[[str], None] | None = None
        self._load()

    def _load(self) -> None:
        if self.path.is_file():
            self._load_devices()
            return
        if self._legacy_path is not None and self._legacy_path.is_file():
            self._migrate_legacy()

    def _load_devices(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        if not isinstance(raw, dict):
            return
        entries = raw.get("devices")
        if not isinstance(entries, dict):
            return
        for key, value in entries.items():
            if not isinstance(key, str) or not isinstance(value, dict):
                continue
            try:
                record = self._parse_record(value)
            except (KeyError, TypeError, ValueError):
                continue
            if record.device_id != key or record.device_id in self._devices:
                continue
            if (
                record.token_hash is not None
                and record.token_hash in self._by_token_hash
            ):
                continue
            self._index(record)

    @staticmethod
    def _parse_record(value: dict[str, object]) -> DeviceRecord:
        device_id = value["device_id"]
        name = value["name"]
        if not isinstance(device_id, str) or not device_id:
            raise ValueError("bad device_id")
        if not isinstance(name, str):
            raise TypeError("bad name")
        raw_hash = value.get("token_hash")
        if raw_hash is not None and not isinstance(raw_hash, str):
            raise TypeError("bad token_hash")
        public_key = value.get("public_key")
        if public_key is not None and not isinstance(public_key, str):
            raise TypeError("bad public_key")
        raw_permissions = value.get("permissions", list(LEGACY_PERMISSIONS))
        if not isinstance(raw_permissions, list):
            raise TypeError("bad permissions")
        if not all(isinstance(item, str) for item in raw_permissions):
            raise TypeError("bad permissions")
        trust = value.get("trust", TRUST_TRUSTED_ATTENDED)
        if trust not in VALID_TRUST_STATES:
            raise ValueError("bad trust state")
        created = _as_float(value["created"])
        last_seen = _as_float(value["last_seen"])
        raw_upload_files = value.get("upload_files", {})
        upload_files: dict[str, int] = {}
        if isinstance(raw_upload_files, dict):
            upload_files = {
                name: size
                for name, size in raw_upload_files.items()
                if isinstance(name, str)
                and isinstance(size, int)
                and not isinstance(size, bool)
                and size >= 0
            }
        return DeviceRecord(
            device_id=device_id,
            name=name,
            token_hash=raw_hash,
            public_key=public_key,
            permissions=tuple(raw_permissions),
            trust=str(trust),
            created=created,
            last_seen=last_seen,
            first_used=bool(value.get("first_used", last_seen != created)),
            upload_files=upload_files,
        )

    def _migrate_legacy(self) -> None:
        assert self._legacy_path is not None
        try:
            raw = json.loads(self._legacy_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        if not isinstance(raw, dict):
            return
        migrated: dict[str, DeviceRecord] = {}
        by_hash: dict[str, str] = {}
        for digest, value in raw.items():
            if not isinstance(digest, str) or not isinstance(value, dict):
                continue
            try:
                created = float(value["created"])
                last_seen = float(value["last_seen"])
                name = str(value["device"])
            except (KeyError, TypeError, ValueError):
                continue
            device_id = secrets.token_hex(DEVICE_ID_BYTES)
            while device_id in migrated:
                device_id = secrets.token_hex(DEVICE_ID_BYTES)
            migrated[device_id] = DeviceRecord(
                device_id=device_id,
                name=name,
                token_hash=digest,
                public_key=None,
                permissions=LEGACY_PERMISSIONS,
                trust=TRUST_TRUSTED_ATTENDED,
                created=created,
                last_seen=last_seen,
                first_used=bool(value.get("first_used", last_seen != created)),
            )
            by_hash[digest] = device_id
        if not migrated:
            return
        self._devices = migrated
        self._by_token_hash = by_hash
        try:
            # Leave tokens.json untouched so an older build can still read it
            # (rollback) and a failed write can retry the migration.
            self._save()
        except OSError:
            return

    def _save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": STORE_VERSION,
                "devices": {
                    device_id: asdict(record)
                    for device_id, record in self._devices.items()
                },
            }
            temporary = self.path.with_name(f"{self.path.name}.tmp")
            temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            restrict_file(temporary)
            os.replace(temporary, self.path)

    def _index(self, record: DeviceRecord) -> None:
        self._devices[record.device_id] = record
        if record.token_hash is not None:
            self._by_token_hash[record.token_hash] = record.device_id

    def _new_device_id(self) -> str:
        device_id = secrets.token_hex(DEVICE_ID_BYTES)
        while device_id in self._devices:
            device_id = secrets.token_hex(DEVICE_ID_BYTES)
        return device_id

    def issue_token(self, name: str, public_key: str | None = None) -> str:
        """Create a legacy-token device record and return the plaintext once."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock.now()
            record = DeviceRecord(
                device_id=self._new_device_id(),
                name=name,
                token_hash=token_hash(token),
                public_key=public_key,
                permissions=LEGACY_PERMISSIONS,
                trust=TRUST_TRUSTED_ATTENDED,
                created=now,
                last_seen=now,
            )
            self._index(record)
            self._save()
        return token

    @staticmethod
    def _sync_unattended(trust: str, permissions: tuple[str, ...]) -> tuple[str, ...]:
        """Keep the `unattended` permission in line with the trust state."""
        kept = tuple(item for item in permissions if item != "unattended")
        if trust == TRUST_TRUSTED_UNATTENDED:
            return (*kept, "unattended")
        return kept

    def issue_device(
        self,
        name: str,
        public_key: str,
        *,
        trust: str = TRUST_TRUSTED_ATTENDED,
        permissions: tuple[str, ...] = LEGACY_PERMISSIONS,
    ) -> DeviceRecord:
        """Create a key-only v2 device record and return it."""
        if trust not in VALID_TRUST_STATES:
            raise ValueError("bad trust state")
        permissions = self._sync_unattended(trust, tuple(permissions))
        with self._lock:
            now = self._clock.now()
            record = DeviceRecord(
                device_id=self._new_device_id(),
                name=name,
                token_hash=None,
                public_key=public_key,
                permissions=permissions,
                trust=trust,
                created=now,
                last_seen=now,
            )
            self._index(record)
            self._save()
            return record
