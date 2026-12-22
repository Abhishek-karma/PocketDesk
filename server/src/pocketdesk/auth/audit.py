"""Local audit log for R7 security events. Never writes codes or secrets."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from pocketdesk.clock import Clock
from pocketdesk.fs_security import restrict_file

LOGGER = logging.getLogger("pocketdesk.auth.audit")

# Fields that must never reach the audit log.
_SECRET_KEYS = frozenset(
    {
        "code",
        "codes",
        "token",
        "tokens",
        "text",
        "typed",
        "password",
        "secret",
        "device_key",
        "private_key",
    }
)


class AuditLog:
    """Append-only JSON-lines audit log in the per-user config directory."""

    def __init__(self, path: Path, clock: Clock) -> None:
        self.path = path
        self._clock = clock
        self._lock = threading.Lock()

    def record(self, event: str, **fields: Any) -> None:
        entry: dict[str, Any] = {"time": self._clock.now(), "event": event}
        for key, value in fields.items():
            if key in _SECRET_KEYS or value is None:
                continue
            entry[key] = value
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                created = not self.path.exists()
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
                if created:
                    restrict_file(self.path)
            except OSError:
                LOGGER.debug("audit write failed", exc_info=True)

    def read(self) -> list[dict[str, Any]]:
        """Return parsed audit entries (used by tests and local support)."""
        if not self.path.is_file():
            return []
        entries: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                entries.append(value)
        return entries
