import time
from collections import defaultdict, deque

from app.core.redis_client import get_sync_redis


class SlidingWindowRateLimiter:
    """Redis-backed rate limiter with automatic in-memory sliding-window fallback."""

    def __init__(self, *, max_requests: int = 30, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        return self.allow_with_limit(key, self.max_requests)

    def allow_with_limit(self, key: str, max_requests: int) -> bool:
        limit = max(1, max_requests)
        r = get_sync_redis()
        if r is not None:
            try:
                bucket = int(time.time() // self.window_seconds)
                rkey = f"agentos:rl:{key}:{bucket}"
                count = int(r.incr(rkey))
                if count == 1:
                    r.expire(rkey, self.window_seconds + 2)
                return count <= limit
            except Exception:
                pass

        now = time.monotonic()
        cutoff = now - self.window_seconds
        q = self._hits[key]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


public_chat_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60)
login_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60)
tenant_api_limiter = SlidingWindowRateLimiter(max_requests=120, window_seconds=60)
scoped_abuse_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=60)


def check_scoped_rate_limit(
    *,
    scope: str,
    identifier: str,
    max_requests: int = 60,
) -> bool:
    """Enforce per-user, per-tenant, per-channel, or per-tool rate limits."""
    clean_scope = (scope or "tenant").strip().lower()
    return scoped_abuse_limiter.allow_with_limit(f"{clean_scope}:{identifier}", max_requests)
