"""Bounded replay, nonce and rate-limit state for the relay service."""

from __future__ import annotations

import collections
from collections import OrderedDict


class ReplayCacheFull(Exception):
    """Raised when a new key cannot be remembered without eviction."""


class BoundedReplayCache:
    """Bounded replay cache with caller-supplied absolute expiry times."""

    def __init__(self, max_entries: int = 4096) -> None:
        self._max = max(1, int(max_entries))
        self._items: dict[str, float] = {}

    def __len__(self) -> int:
        return len(self._items)

    def _prune(self, now: float) -> None:
        expired = [key for key, exp in self._items.items() if exp <= now]
        for key in expired:
            self._items.pop(key, None)

    def check_and_add(self, key: str, now: float, *, expires_at: float) -> bool:
        """Return False for a replay; raise ``ReplayCacheFull`` when full."""
        self._prune(now)
        if key in self._items:
            return False
        if len(self._items) >= self._max:
            raise ReplayCacheFull
        self._items[key] = expires_at
        return True


class SlidingWindowLimiter:
    """Per-key request limiter with a bounded number of tracked keys."""

    def __init__(self, window_s: float = 60.0, max_keys: int = 4096) -> None:
        self._window = float(window_s)
        self._max_keys = max(1, int(max_keys))
        self._buckets: OrderedDict[str, collections.deque[float]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._buckets)

    def purge(self, now: float) -> None:
        for key in list(self._buckets):
            bucket = self._buckets[key]
            while bucket and now - bucket[0] >= self._window:
                bucket.popleft()
            if not bucket:
                self._buckets.pop(key, None)

    def allow(self, key: str, limit: int, now: float) -> bool:
        if limit <= 0:
            return False
        bucket = self._buckets.get(key)
        if bucket is None:
            while len(self._buckets) >= self._max_keys:
                self._buckets.popitem(last=False)
            bucket = collections.deque()
            self._buckets[key] = bucket
        else:
            self._buckets.move_to_end(key)
        while bucket and now - bucket[0] >= self._window:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True
