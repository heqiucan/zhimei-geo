"""Tiny in-process cache for expensive, read-only dashboard responses.

Entries are keyed by request parameters PLUS a data fingerprint (row counts / newest timestamps),
so a new observation, analysis or question changes the key and the old entry is never served.
The short TTL is a safety net for edits the fingerprint does not see. Each worker process keeps
its own copy; that is fine for a read cache (move to Redis only if you ever need one shared copy).
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any, Callable


class TTLCache:
    def __init__(self, ttl_seconds: float = 15.0, max_entries: int = 128) -> None:
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._data: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._inflight: dict[Any, threading.Lock] = {}
        self.hits = 0
        self.misses = 0

    def get_or_compute(self, key: Any, compute: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._data.get(key)
            if hit is not None and now - hit[0] < self.ttl:
                self._data.move_to_end(key)
                self.hits += 1
                return hit[1]
            self.misses += 1
        # Single flight: when many users ask for the same uncached page at once, one computes and the
        # others wait for that result instead of repeating the same heavy work (cache stampede).
        with self._lock:
            gate = self._inflight.setdefault(key, threading.Lock())
        with gate:
            with self._lock:
                hit = self._data.get(key)
                if hit is not None and time.monotonic() - hit[0] < self.ttl:
                    self.hits += 1
                    return hit[1]
            try:
                value = compute()
            finally:
                with self._lock:
                    self._inflight.pop(key, None)
            with self._lock:
                self._data[key] = (time.monotonic(), value)
                self._data.move_to_end(key)
                while len(self._data) > self.max_entries:
                    self._data.popitem(last=False)
            return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
