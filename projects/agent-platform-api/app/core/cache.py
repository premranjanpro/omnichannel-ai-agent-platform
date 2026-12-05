import re
import time
from uuid import UUID

from app.core.redis_client import get_sync_redis

_WS_RE = re.compile(r"\s+")


class TenantFaqCache:
    """Tenant-scoped normalized FAQ cache backed by Redis with in-memory fallback."""

    def __init__(self, *, ttl_seconds: int = 300) -> None:
        self.ttl_seconds = ttl_seconds
        self._store: dict[str, tuple[float, str]] = {}

    def _key(self, tenant_id: UUID, agent_id: UUID, query: str) -> str:
        norm = _WS_RE.sub(" ", query.strip().lower())
        return f"agentos:faq:{tenant_id}:{agent_id}:{norm}"

    def get(self, tenant_id: UUID, agent_id: UUID, query: str) -> str | None:
        k = self._key(tenant_id, agent_id, query)
        r = get_sync_redis()
        if r is not None:
            try:
                val = r.get(k)
                if val is not None:
                    return str(val)
            except Exception:
                pass

        entry = self._store.get(k)
        if entry is None:
            return None
        expires_at, reply = entry
        if time.monotonic() > expires_at:
            self._store.pop(k, None)
            return None
        return reply

    def set(self, tenant_id: UUID, agent_id: UUID, query: str, reply: str) -> None:
        k = self._key(tenant_id, agent_id, query)
        r = get_sync_redis()
        if r is not None:
            try:
                r.setex(k, self.ttl_seconds, reply)
                return
            except Exception:
                pass
        self._store[k] = (time.monotonic() + self.ttl_seconds, reply)

    def clear_all(self) -> None:
        self._store.clear()


faq_cache = TenantFaqCache(ttl_seconds=300)
