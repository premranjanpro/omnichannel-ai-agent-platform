from collections.abc import AsyncGenerator
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings


def _build_engine():
    settings = get_settings()
    kwargs = {"echo": False, "pool_pre_ping": True}
    if settings.database_url.startswith("postgresql"):
        kwargs.update({"pool_size": 20, "max_overflow": 10, "pool_timeout": 30})
    return create_async_engine(settings.database_url, **kwargs)


engine = _build_engine()
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def set_tenant_rls_context(
    db: AsyncSession,
    *,
    tenant_id: UUID | str | None,
    is_superadmin: bool = False,
) -> None:
    """Bind transaction-local PostgreSQL RLS context (set_config ..., is_local=true)."""
    bind = db.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name != "postgresql":
        return
    tid_str = str(tenant_id) if tenant_id is not None else ""
    sa_str = "true" if is_superadmin else "false"
    await db.execute(
        text(
            "SELECT set_config('app.current_tenant_id', :tid, true), "
            "set_config('app.is_superadmin', :sa, true)"
        ),
        {"tid": tid_str, "sa": sa_str},
    )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async SQLAlchemy session per request."""
    async with AsyncSessionLocal() as session:
        yield session
