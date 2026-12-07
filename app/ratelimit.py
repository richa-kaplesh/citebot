"""In-memory sliding-window rate limiter.

For each key (here: bot public key + visitor IP) we remember the timestamps of
recent requests. A request is allowed if fewer than `limit` happened in the last
`window_seconds`. State lives in process memory, so it resets on restart and is
per-server-process, which is fine for a single small instance.
"""

import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, window_seconds: float = 60.0) -> None:
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int) -> bool:
        """Record a request for `key` and return False if it is over the limit."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self.window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


chat_limiter = SlidingWindowLimiter(window_seconds=60.0)
