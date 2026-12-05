import logging
from uuid import UUID

from app.core.config import get_settings

logger = logging.getLogger(__name__)


async def try_enqueue_ingestion(*, job_id: UUID, file_path: str) -> bool:
    """Enqueue document ingestion onto Redis/ARQ if available; return False to run inline."""
    settings = get_settings()
    if settings.app_env == "test" or not settings.redis_url:
        return False
    try:
        from arq import create_pool
        from arq.connections import RedisSettings

        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        await pool.enqueue_job("process_ingestion_job", str(job_id), file_path)
        await pool.close()
        return True
    except Exception as exc:
        logger.debug("Redis/ARQ unavailable (%s); falling back to inline ingestion", exc)
        return False
