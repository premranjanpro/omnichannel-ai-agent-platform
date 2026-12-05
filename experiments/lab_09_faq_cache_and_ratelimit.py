"""Lab 09: Tenant FAQ Cache & Sliding-Window Rate Limiter."""
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "projects" / "agent-platform-api"))
from app.core.cache import TenantFaqCache
from app.core.rate_limit import SlidingWindowRateLimiter

if __name__ == "__main__":
    cache = TenantFaqCache(ttl_seconds=60)
    t_id, a_id = uuid4(), uuid4()
    cache.set(t_id, a_id, "  What   are clinic hours? ", "9 AM to 7 PM")
    assert cache.get(t_id, a_id, "what are clinic hours?") == "9 AM to 7 PM"

    limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=60)
    assert [limiter.allow("ip:1.2.3.4") for _ in range(4)] == [True, True, True, False]
    print("Lab 09 PASS.")
