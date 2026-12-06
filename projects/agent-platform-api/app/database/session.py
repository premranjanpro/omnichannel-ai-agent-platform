from collections.abc import AsyncGenerator
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings


def _build_engine():
    settings = get_settings()
    kwargs = {"echo": False, "pool_pre_ping": True}
    if settings.database_url.startswith("postgresql"):
        kwargs.update({"pool_size": 20, "max_overflow": 10, "pool_timeout": 30})
    return create_async_engine(settings.database_url, **kwargs)


engine = _build_engine()
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@event.listens_for(Session, "after_begin")
def _reapply_rls_on_new_transaction(session: Session, _transaction, connection) -> None:
    """Re-apply transaction-local PostgreSQL RLS context on every new transaction after commit/rollback."""
    ctx = session.info.get("_rls_ctx")
    if not ctx:
        return
    dialect_name = getattr(getattr(connection, "dialect", None), "name", "")
    if dialect_name != "postgresql":
        return
    tid_str, sa_str = ctx
    connection.execute(
        text(
            "SELECT set_config('app.current_tenant_id', :tid, true), "
            "set_config('app.is_superadmin', :sa, true)"
        ),
        {"tid": tid_str, "sa": sa_str},
    )


async def set_tenant_rls_context(
    db: AsyncSession,
    *,
    tenant_id: UUID | str | None,
    is_superadmin: bool = False,
) -> None:
    """Bind transaction-local PostgreSQL RLS context and persist it on session.info for subsequent transactions."""
    tid_str = str(tenant_id) if tenant_id is not None else ""
    sa_str = "true" if is_superadmin else "false"
    db.info["_rls_ctx"] = (tid_str, sa_str)

    bind = db.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name != "postgresql":
        return
    await db.execute(
        text(
            "SELECT set_config('app.current_tenant_id', :tid, true), "
            "set_config('app.is_superadmin', :sa, true)"
        ),
        {"tid": tid_str, "sa": sa_str},
    )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async SQLAlchemy session per request, clearing RLS state on exit."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            session.info.pop("_rls_ctx", None)
