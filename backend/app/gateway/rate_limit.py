"""Rate limiting: a sliding one-minute window per key, in memory.

Protects the free LLM quota and slows password guessing. Chat is limited per
user id (``RATE_LIMIT_PER_MINUTE``); login is limited per client address.

This is a small in-process limiter rather than slowapi, which the plan named:
the chat limit has to be keyed by the *verified user*, which is only known
after the auth dependency runs, and a plain function called from the route is
simpler to reason about and to test. A multi-process deployment would move the
counters to Redis.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

WINDOW_SECONDS = 60.0


class RateLimiter:
    """Sliding-window counter per key."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int) -> tuple[bool, int]:
        """Record a hit and say whether it is within the limit.

        Returns:
            ``(allowed, retry_after_seconds)``.
        """
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= limit:
                return False, max(1, int(WINDOW_SECONDS - (now - hits[0])) + 1)
            hits.append(now)
            return True, 0

    def reset(self) -> None:
        """Forget every counter (used by tests)."""
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
LOGIN_LIMIT_PER_MINUTE = 10
