"""Small thread-safe in-memory stores for the web app: entries that expire, an LRU cache
and a sliding-window rate limiter. Each keeps itself bounded, so memory can't grow forever.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque

SWEEP_SECONDS = 60   # how often stores drop expired entries


class ExpiringStore:
    """A dict whose entries expire after `ttl` seconds.

    Expired entries are swept as new ones arrive, and the oldest are dropped past
    `max_items`. It also behaves like a plain dict (`store[key] = value`), which keeps tests short.
    """

    def __init__(self, ttl: float, max_items: int = 10_000):
        self.ttl, self.max_items = ttl, max_items
        self._items: OrderedDict = OrderedDict()   # key -> (expires_at, value), oldest first
        self._lock = threading.Lock()
        self._swept = time.monotonic()

    def put(self, key, value, ttl: float | None = None) -> None:
        now = time.monotonic()
        with self._lock:
            self._items.pop(key, None)
            self._items[key] = (now + (self.ttl if ttl is None else ttl), value)
            if now - self._swept > SWEEP_SECONDS:
                self._sweep(now)
            while len(self._items) > self.max_items:
                self._items.popitem(last=False)

    def get(self, key, default=None):
        with self._lock:
            entry = self._items.get(key)
            if entry is None:
                return default
            if entry[0] < time.monotonic():
                del self._items[key]
                return default
            return entry[1]

    def pop(self, key, default=None):
        with self._lock:
            entry = self._items.pop(key, None)
        if entry is None or entry[0] < time.monotonic():
            return default
        return entry[1]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def _sweep(self, now: float) -> None:
        for key in [k for k, (expires, _) in self._items.items() if expires < now]:
            del self._items[key]
        self._swept = now

    # dict-style access
    def __setitem__(self, key, value):
        self.put(key, value)

    def __getitem__(self, key):
        missing = object()
        value = self.get(key, missing)
        if value is missing:
            raise KeyError(key)
        return value

    def __contains__(self, key) -> bool:
        missing = object()
        return self.get(key, missing) is not missing

    def __iter__(self):
        now = time.monotonic()
        with self._lock:
            return iter([k for k, (expires, _) in self._items.items() if expires >= now])

    def __len__(self) -> int:
        return len(list(iter(self)))


class LRUCache(ExpiringStore):
    """An ExpiringStore that drops the least recently *used* entry when full."""

    def get(self, key, default=None):
        value = super().get(key, default)
        if value is not default:
            with self._lock:
                if key in self._items:
                    self._items.move_to_end(key)
        return value


class RateLimiter:
    """At most `limit` hits per key in any `window` seconds."""

    def __init__(self, window: float = 60):
        self.window = window
        self._hits: dict = {}
        self._lock = threading.Lock()
        self._swept = time.monotonic()

    def hit(self, key, limit: int) -> bool:
        """Record a hit; False (and nothing recorded) when the key is over its limit."""
        now = time.monotonic()
        with self._lock:
            if now - self._swept > SWEEP_SECONDS:   # forget idle keys, so the dict stays small
                self._hits = {k: q for k, q in self._hits.items() if q and now - q[-1] <= self.window}
                self._swept = now
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
