"""One-time pairing codes, attempt lockout and QR URL construction."""

from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass

from pocketdesk.clock import Clock
from pocketdesk.config import Settings

CODE_LENGTH = 6


class PairingError(Exception):
    """A pairing failure with a protocol error code."""

    def __init__(self, code: str, msg: str) -> None:
        super().__init__(msg)
        self.code = code
        self.msg = msg


@dataclass
class _Code:
    value: str
    created: float
    attempts: int


class PairingManager:
    """Holds a single active one-time code and the anti-brute-force counters."""

    def __init__(self, settings: Settings, clock: Clock) -> None:
        self._settings = settings
        self._clock = clock
        self._lock = threading.RLock()
        self._code: _Code | None = None
        self._failed_by_ip: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._requests: list[float] = []
        self._regenerate()

    def _regenerate(self) -> None:
        value = f"{secrets.randbelow(10**CODE_LENGTH):0{CODE_LENGTH}d}"
        self._code = _Code(value, self._clock.now(), 0)

    def current_code(self) -> str:
        """Return the active code, regenerating it if expired or burned."""
        with self._lock:
            now = self._clock.now()
            if (
                self._code is None
                or now - self._code.created >= self._settings.pairing_code_ttl_s
                or self._code.attempts >= self._settings.max_pair_attempts
            ):
                self._regenerate()
            assert self._code is not None
            return self._code.value

    def reset(self) -> str:
        """Issue a fresh code (used by the tray 'show QR' action)."""
        with self._lock:
            self._regenerate()
            return self.current_code()

    def _lockout_seconds(self) -> float:
        return self._settings.ip_lockout_minutes * 60.0

    def _record_failure(self, ip: str, now: float) -> None:
        window = self._lockout_seconds()
        recent = [
            stamp for stamp in self._failed_by_ip.get(ip, []) if now - stamp < window
        ]
        recent.append(now)
        self._failed_by_ip[ip] = recent
        if len(recent) >= self._settings.max_pair_attempts:
            self._locked_until[ip] = now + window

    def consume(self, code: object, ip: str) -> None:
        """Validate and burn a code, or raise :class:`PairingError`."""
        with self._lock:
            now = self._clock.now()
            self._requests = [stamp for stamp in self._requests if now - stamp < 60]
            if len(self._requests) >= self._settings.pairing_global_rate_per_min:
                raise PairingError("rate_limited", "too many pairing requests")
            self._requests.append(now)

            if self._locked_until.get(ip, 0.0) > now:
                raise PairingError(
                    "rate_limited", "pairing temporarily locked for this network"
                )

            valid_shape = (
                isinstance(code, str)
                and len(code) == CODE_LENGTH
                and code.isascii()
                and code.isdigit()
            )
            if not valid_shape:
                self._record_failure(ip, now)
                raise PairingError("auth_failed", "invalid pairing code")

            if (
                self._code is None
                or now - self._code.created >= self._settings.pairing_code_ttl_s
                or self._code.attempts >= self._settings.max_pair_attempts
            ):
                self._code = None
                raise PairingError(
                    "auth_failed", "pairing code expired or already used"
                )

            if code != self._code.value:
                self._code.attempts += 1
                self._record_failure(ip, now)
                if self._code.attempts >= self._settings.max_pair_attempts:
                    self._code = None
                raise PairingError("auth_failed", "wrong pairing code")

            self._code = None

    def qr_url(self, address: str, port: int, fingerprint: str) -> str:
        """Build the QR landing URL carrying the current code and cert fingerprint."""
        host = f"[{address}]" if ":" in address else address
        return f"https://{host}:{port}/?code={self.current_code()}&fp={fingerprint}"
