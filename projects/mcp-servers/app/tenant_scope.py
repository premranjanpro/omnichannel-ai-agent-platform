"""Shared multi-tenant DB & validation helpers for the MCP Server."""

import sys
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

API_ROOT = Path(__file__).resolve().parents[2] / "agent-platform-api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.database.models import Tenant  # noqa: E402
from app.database.session import AsyncSessionLocal  # noqa: E402

_session_factory: Any = None


def set_mcp_session_factory(factory: Any) -> None:
    """Allow unit tests to inject an isolated async session factory."""
    global _session_factory
    _session_factory = factory


def get_session() -> AsyncSession:
    factory = _session_factory or AsyncSessionLocal
    return factory()


async def require_active_tenant(db: AsyncSession, tenant_id_str: str) -> Tenant:
    """Validate UUID format and ensure tenant exists and is active."""
    try:
        tid = UUID(tenant_id_str.strip())
    except ValueError as exc:
        raise ValueError("Invalid tenant_id UUID") from exc

    res = await db.execute(select(Tenant).where(Tenant.id == tid))
    tenant = res.scalar_one_or_none()
    if tenant is None:
        raise PermissionError(f"Tenant {tid} not found")
    if tenant.status != "active":
        raise PermissionError(f"Tenant {tenant.slug} is not active (status={tenant.status})")
    return tenant
