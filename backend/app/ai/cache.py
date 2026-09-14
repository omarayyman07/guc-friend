import hashlib
from collections import OrderedDict
from threading import Lock

from ..config import CACHE_ENABLED, CACHE_MAX_ENTRIES


class LRUCache:
    """
    A tiny in-process LRU cache. Not Redis, not distributed -- this is
    a single local process, so a dict with an eviction policy is all
    that's justified. Thread-safe since FastAPI's sync routes run in a
    thread pool.
    """

    def __init__(self, max_entries: int = CACHE_MAX_ENTRIES):
        self.max_entries = max_entries
        self._store: OrderedDict[str, object] = OrderedDict()
        self._lock = Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str):

        if not CACHE_ENABLED:
            return None

        with self._lock:

            if key not in self._store:
                self.misses += 1
                return None

            self._store.move_to_end(key)
            self.hits += 1
            return self._store[key]

    def set(self, key: str, value):

        if not CACHE_ENABLED:
            return

        with self._lock:

            self._store[key] = value
            self._store.move_to_end(key)

            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)

    def clear(self):

        with self._lock:
            self._store.clear()
            self.hits = 0
            self.misses = 0


def make_key(*parts: str) -> str:
    """
    Stable cache key from arbitrary text parts (question + a hash of
    recent history, typically) -- avoids caching a follow-up's answer
    under the same key as the same words asked with different context.
    """

    joined = "\x1f".join(parts)

    return hashlib.sha256(joined.encode("utf-8")).hexdigest()
