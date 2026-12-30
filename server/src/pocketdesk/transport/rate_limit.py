"""Per-connection token-bucket rate limits (PROTOCOL.md §8)."""

from __future__ import annotations

from dataclasses import dataclass

from pocketdesk.clock import Clock

POINTER = "pointer"
TEXT = "text"
HOTKEY = "hotkey"
CLIPBOARD = "clipboard"
SCREEN = "screen"
OTHER = "other"
FILE_CREDIT = "file_credit"

RATE_LIMITS: dict[str, int] = {
    POINTER: 200,
    TEXT: 20,
    HOTKEY: 10,
    CLIPBOARD: 10,
    SCREEN: 60,
    OTHER: 20,
    # One request per credit window; large uploads need more than 20/s.
    FILE_CREDIT: 1024,
}

BUCKET_BY_TYPE: dict[str, str] = {
    "file_credit_request": FILE_CREDIT,
    "move": POINTER,
    "click": POINTER,
    "down": POINTER,
    "up": POINTER,
    "scroll": POINTER,
    "zoom": POINTER,
    "tap_abs": POINTER,
    "pointer_abs": POINTER,
    "text": TEXT,
    "key": TEXT,
    "key_batch": TEXT,
    "hotkey": HOTKEY,
    "clipboard_set": CLIPBOARD,
    "clipboard_get": CLIPBOARD,
    "clipboard_watch": CLIPBOARD,
    "screen_start": SCREEN,
    "screen_update": SCREEN,
    "screen_stop": SCREEN,
    "screen_ack": SCREEN,
}

VIOLATION_WINDOW_SECONDS = 10.0
ERROR_WINDOW_SECONDS = 1.0
CLOSE_AFTER_VIOLATIONS = 3


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    emit_error: bool = False
    close: bool = False


ALLOW = RateDecision(True)
DROP = RateDecision(False)
DROP_AND_REPORT = RateDecision(False, emit_error=True)
DROP_AND_CLOSE = RateDecision(False, emit_error=True, close=True)


@dataclass
class _Bucket:
    limit: int
    tokens: float
    last: float
    last_error: float


class RateLimiter:
    """Token bucket per bucket name, refilled at the bucket's per-second rate."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        now = clock.now()
        self._buckets = {
            name: _Bucket(limit, float(limit), now, float("-inf"))
            for name, limit in RATE_LIMITS.items()
        }
        self._violations: list[float] = []

    def bucket_for(self, message_type: str) -> str:
        return BUCKET_BY_TYPE.get(message_type, OTHER)

    def check(self, message_type: str) -> RateDecision:
        # Button releases must never be dropped: losing an "up" leaves the PC
        # mouse button stuck down. They also do not consume the pointer bucket.
        if message_type == "up":
            return ALLOW
        now = self._clock.now()
        bucket = self._buckets[self.bucket_for(message_type)]
        elapsed = max(0.0, now - bucket.last)
        bucket.last = now
        bucket.tokens = min(float(bucket.limit), bucket.tokens + elapsed * bucket.limit)

        if bucket.tokens >= 1.0:
            bucket.tokens -= 1.0
            return ALLOW

        if now - bucket.last_error < ERROR_WINDOW_SECONDS:
            return DROP
        bucket.last_error = now

        self._violations = [
            stamp
            for stamp in self._violations
            if now - stamp < VIOLATION_WINDOW_SECONDS
        ]
        self._violations.append(now)
        if len(self._violations) >= CLOSE_AFTER_VIOLATIONS:
            return DROP_AND_CLOSE
        return DROP_AND_REPORT
