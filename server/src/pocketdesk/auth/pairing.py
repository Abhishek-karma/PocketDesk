"""One-time pairing codes, attempt lockout and QR URL construction."""

from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass

from pocketdesk.clock import Clock
from pocketdesk.config import Settings

CODE_LENGTH = 6
# Repeated requests while locked out close the socket with 4413.
LOCKOUT_ABUSE_CLOSE = 3


class PairingError(Exception):
    """A pairing failure with a protocol error code."""

    def __init__(self, code: str, msg: str, *, close: bool = False) -> None:
        super().__init__(msg)
        self.code = code
        self.msg = msg
        self.close = close


@dataclass
class _Code:
    value: str
    created: float
    attempts: int


@dataclass
class PairingFlow:
    """One active one-time code (pair_request or session approval)."""

    flow_id: str
    code: str
    purpose: str
    created: float
    attempts: int = 0
    device_id: str = ""


class PairingManager:
    """Holds a single active one-time code and the anti-brute-force counters."""

    def __init__(self, settings: Settings, clock: Clock) -> None:
        self._settings = settings
        self._clock = clock
        self._lock = threading.RLock()
        self._code: _Code | None = None
        self._flows: dict[str, PairingFlow] = {}
        self._failed_by: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._lockout_hits: dict[str, int] = {}
        self._requests: list[float] = []
        self._requests_by_key: dict[str, list[float]] = {}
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

    def _prune_flows(self, now: float) -> None:
        ttl = self._settings.pairing_code_ttl_s
        for flow_id, flow in list(self._flows.items()):
            if now - flow.created >= ttl:
                del self._flows[flow_id]

    def _new_flow_code(self) -> str:
        taken = {flow.code for flow in self._flows.values()}
        if self._code is not None:
            taken.add(self._code.value)
        while True:
            code = f"{secrets.randbelow(10**CODE_LENGTH):0{CODE_LENGTH}d}"
            if code not in taken:
                return code

    def create_flow(
        self, purpose: str = "pair", *, device_id: str = ""
    ) -> tuple[str, str]:
        """Issue a fresh code for one flow and return ``(flow_id, code)``."""
        with self._lock:
            now = self._clock.now()
            self._prune_flows(now)
            flow_id = secrets.token_hex(12)
            code = self._new_flow_code()
            self._flows[flow_id] = PairingFlow(
                flow_id=flow_id,
                code=code,
                purpose=purpose,
                created=now,
                device_id=device_id,
            )
            return flow_id, code

    def flow_code(self, flow_id: str) -> str | None:
        """Return the active code for one flow (PC UI/tests only; never log)."""
        with self._lock:
            now = self._clock.now()
            self._prune_flows(now)
            flow = self._flows.get(flow_id)
            return flow.code if flow is not None else None

    def cancel_flow(self, flow_id: str) -> None:
        with self._lock:
            self._flows.pop(flow_id, None)

    def _per_source_limit(self) -> int:
        """Keep one source below the global cap so it cannot block others."""
        return max(1, self._settings.pairing_global_rate_per_min // 4)

    def _prune(self, now: float) -> None:
        self._requests = [stamp for stamp in self._requests if now - stamp < 60]
        for key in list(self._requests_by_key):
            recent = [stamp for stamp in self._requests_by_key[key] if now - stamp < 60]
            if recent:
                self._requests_by_key[key] = recent
            else:
                del self._requests_by_key[key]

    def _record_failure(self, lock_keys: list[str], now: float) -> None:
        window = self._lockout_seconds()
        for key in lock_keys:
            recent = [
                stamp for stamp in self._failed_by.get(key, []) if now - stamp < window
            ]
            recent.append(now)
            self._failed_by[key] = recent
            if len(recent) >= self._settings.max_pair_attempts:
                self._locked_until[key] = now + window
                self._lockout_hits.pop(key, None)

    def _check_lockout(self, lock_keys: list[str], now: float) -> None:
        for key in lock_keys:
            until = self._locked_until.get(key, 0.0)
            if until > now:
                hits = self._lockout_hits.get(key, 0) + 1
                self._lockout_hits[key] = hits
                raise PairingError(
                    "rate_limited",
                    "pairing temporarily locked for this source",
                    close=hits >= LOCKOUT_ABUSE_CLOSE,
                )
            if until and until <= now:
                self._locked_until.pop(key, None)
                self._lockout_hits.pop(key, None)

    def _begin(
        self,
        ip: str,
        route_id: str,
        device_id: str,
        relay: bool,
    ) -> tuple[float, list[str]]:
        now = self._clock.now()
        self._prune(now)
        self._prune_flows(now)
        if relay:
            # After handshake the authenticated device id is the source;
            # before that use the relay route id, never the shared egress
            # IP. Using both at once would let one device fill the route
            # bucket and block other devices on the same PC.
            if device_id:
                rate_keys = [f"device:{device_id}"]
            elif route_id:
                rate_keys = [f"route:{route_id}"]
            else:
                rate_keys = [f"ip:{ip}"]
            lock_keys = rate_keys
        else:
            rate_keys = [f"ip:{ip}"]
            if device_id:
                rate_keys.append(f"device:{device_id}")
            lock_keys = [f"ip:{ip}"]

        self._check_lockout(lock_keys, now)

        source_limit = self._per_source_limit()
        for key in rate_keys:
            if len(self._requests_by_key.get(key, [])) >= source_limit:
                raise PairingError(
                    "rate_limited", "too many pairing requests from this source"
                )
        if len(self._requests) >= self._settings.pairing_global_rate_per_min:
            raise PairingError("rate_limited", "too many pairing requests")
        for key in rate_keys:
            self._requests_by_key.setdefault(key, []).append(now)
        self._requests.append(now)
        return now, lock_keys

    @staticmethod
    def _valid_shape(code: object) -> bool:
        return (
            isinstance(code, str)
            and len(code) == CODE_LENGTH
            and code.isascii()
            and code.isdigit()
        )

    def consume(
        self,
        code: object,
        ip: str,
        *,
        route_id: str = "",
        device_id: str = "",
        relay: bool = False,
    ) -> None:
        """Validate and burn the v1 process-wide code, or raise.

        Limits are layered: per-source/route/device request buckets, then the
        per-PC global bucket. A relay path keys on the relay route and device
        id, never the shared relay egress IP. The global bucket counts only
        requests that pass the per-source layer, so one source cannot exhaust
        it for other users. Lockout applies to the most specific source key.
        """
        with self._lock:
            now, lock_keys = self._begin(ip, route_id, device_id, relay)
            if not self._valid_shape(code):
                self._record_failure(lock_keys, now)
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
                self._record_failure(lock_keys, now)
                if self._code.attempts >= self._settings.max_pair_attempts:
                    self._code = None
                raise PairingError("auth_failed", "wrong pairing code")

            self._code = None

    def consume_pair(
        self,
        code: object,
        ip: str,
        *,
        route_id: str = "",
        device_id: str = "",
        relay: bool = False,
    ) -> str:
        """Consume one active v2 pair flow (or the LAN QR code); return its id.

        The LAN QR URL carries the v1 process-wide code. A v2 phone scanning
        that QR sends it in ``pair_request``, so LAN flows also accept and
        consume the legacy code (same TTL/attempt/single-use rules). Internet
        relay profiles accept only per-flow codes.
        """
        with self._lock:
            now, lock_keys = self._begin(ip, route_id, device_id, relay)
            pair_flows = [f for f in self._flows.values() if f.purpose == "pair"]
            if not self._valid_shape(code):
                self._record_failure(lock_keys, now)
                raise PairingError("auth_failed", "invalid pairing code")
            assert isinstance(code, str)
            match = next(
                (f for f in pair_flows if secrets.compare_digest(f.code, code)),
                None,
            )
            qr_match = False
            if match is None and not relay and self._code is not None:
                expired = (
                    now - self._code.created >= self._settings.pairing_code_ttl_s
                    or self._code.attempts >= self._settings.max_pair_attempts
                )
                if expired:
                    self._code = None
                elif secrets.compare_digest(self._code.value, code):
                    qr_match = True
            if match is None and not qr_match:
                # A wrong code fails against every active pair flow, so each
                # flow counts the attempt and burns at the limit. Otherwise
                # concurrent flows would never burn and allow brute force.
                self._record_failure(lock_keys, now)
                for flow in pair_flows:
                    flow.attempts += 1
                    if flow.attempts >= self._settings.max_pair_attempts:
                        del self._flows[flow.flow_id]
                if not relay and self._code is not None:
                    self._code.attempts += 1
                    if self._code.attempts >= self._settings.max_pair_attempts:
                        self._code = None
                raise PairingError("auth_failed", "wrong pairing code")
            if qr_match:
                self._code = None
                return "legacy"
            assert match is not None
            del self._flows[match.flow_id]
            return match.flow_id

    def consume_approval(
        self,
        code: object,
        flow_id: str,
        ip: str,
        *,
        route_id: str = "",
        device_id: str = "",
        relay: bool = False,
    ) -> None:
        """Validate and burn one session's approval flow, or raise."""
        with self._lock:
            now, lock_keys = self._begin(ip, route_id, device_id, relay)
            flow = self._flows.get(flow_id)
            if flow is None or flow.purpose != "approve":
                raise PairingError(
                    "auth_failed", "approval code expired or already used"
                )
            if not self._valid_shape(code):
                self._record_failure(lock_keys, now)
                flow.attempts += 1
                if flow.attempts >= self._settings.max_pair_attempts:
                    del self._flows[flow_id]
                raise PairingError("auth_failed", "invalid approval code")
            assert isinstance(code, str)
            if not secrets.compare_digest(flow.code, code):
                self._record_failure(lock_keys, now)
                flow.attempts += 1
                if flow.attempts >= self._settings.max_pair_attempts:
                    del self._flows[flow_id]
                raise PairingError("auth_failed", "wrong approval code")
            del self._flows[flow_id]

    def qr_url(self, address: str, port: int, fingerprint: str) -> str:
        """Build the QR landing URL carrying the current code and cert fingerprint."""
        host = f"[{address}]" if ":" in address else address
        return f"https://{host}:{port}/?code={self.current_code()}&fp={fingerprint}"
