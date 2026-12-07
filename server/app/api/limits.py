"""Client identity and in-memory rate limits for the public endpoints."""

import math
import time
from collections import deque
from collections.abc import Callable

from fastapi import Request


def client_ip(request: Request, trusted_proxy_hops: int) -> str | None:
    """The caller's IP. With N trusted proxies in front (the ALB is 1), it is the Nth X-Forwarded-For entry
    from the right; entries further left are client-controlled and ignored. Falls back to the direct peer."""
    peer = request.client.host if request.client else None
    if trusted_proxy_hops <= 0:
        return peer
    forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
    if len(forwarded) < trusted_proxy_hops:
        return peer
    return forwarded[-trusted_proxy_hops]


class SlidingWindowLimiter:
    """At most `limit` hits per key in any rolling `window_secs`. In-memory, so per process (Redis in prod).
    Single event loop / GIL-protected dict operations, so no lock needed."""

    MAX_KEYS = 10_000  # past this, forget keys whose hits have all expired

    def __init__(self, limit: int, window_secs: float, *, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window_secs = window_secs
        self.clock = clock
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str | None) -> int | None:
        """Record a hit for `key`. None if allowed; else the seconds until the next hit would be (Retry-After)."""
        now = self.clock()
        if len(self._hits) > self.MAX_KEYS:
            self._prune(now)
        hits = self._hits.setdefault(key or "unknown", deque())
        while hits and hits[0] <= now - self.window_secs:
            hits.popleft()
        if len(hits) >= self.limit:
            return max(1, math.ceil(hits[0] + self.window_secs - now))
        hits.append(now)
        return None

    def _prune(self, now: float) -> None:
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= now - self.window_secs]:
            del self._hits[key]
