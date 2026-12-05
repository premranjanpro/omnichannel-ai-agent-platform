from typing import Any

from app.core.config import get_settings

_sync_override: Any = None
_async_override: Any = None
_sync_client: Any = None
_async_client: Any = None


def set_redis_clients_for_test(sync_client: Any = None, async_client: Any = None) -> None:
    """Inject fake/mock Redis clients in tests or custom runners."""
    global _sync_override, _async_override
    _sync_override = sync_client
    _async_override = async_client


def get_sync_redis() -> Any | None:
    """Return a connected sync Redis client if configured and reachable, else None."""
    if _sync_override is not None:
        return _sync_override
    settings = get_settings()
    if not settings.redis_url or settings.app_env == "test":
        return None
    global _sync_client
    if _sync_client is not None:
        return _sync_client
    try:
        import redis  # type: ignore[import-untyped]

        client = redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=0.5)
        client.ping()
        _sync_client = client
        return _sync_client
    except Exception:
        return None


def get_async_redis() -> Any | None:
    """Return an async Redis client if configured and installed, else None."""
    if _async_override is not None:
        return _async_override
    settings = get_settings()
    if not settings.redis_url or settings.app_env == "test":
        return None
    global _async_client
    if _async_client is not None:
        return _async_client
    try:
        import redis.asyncio as aioredis  # type: ignore[import-untyped]

        _async_client = aioredis.from_url(settings.redis_url, decode_responses=True)
        return _async_client
    except Exception:
        return None
