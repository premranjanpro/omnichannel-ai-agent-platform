"""Shared multi-tenant DB, RLS & caller-auth helpers for the MCP Server."""

import hmac
import os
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
from app.database.session import AsyncSessionLocal, set_tenant_rls_context  # noqa: E402

_session_factory: Any = None


def set_mcp_session_factory(factory: Any) -> None:
    """Allow unit tests to inject an isolated async session factory."""
    global _session_factory
    _session_factory = factory


def get_session() -> AsyncSession:
    factory = _session_factory or AsyncSessionLocal
    return factory()


def verify_mcp_caller_secret(auth_token: str | None = None) -> None:
    """Enforce MCP_SHARED_SECRET when configured so unauthenticated callers cannot spoof tenant_id."""
    expected = (os.getenv("MCP_SHARED_SECRET") or "").strip()
    if not expected:
        return
    provided = (auth_token or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise PermissionError("Unauthorized MCP caller: invalid or missing auth_token")


async def require_active_tenant(
    db: AsyncSession,
    tenant_id_str: str,
    *,
    auth_token: str | None = None,
) -> Tenant:
    """Verify caller auth, validate UUID format, ensure tenant is active, and bind strict PostgreSQL RLS."""
    verify_mcp_caller_secret(auth_token)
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
    await set_tenant_rls_context(db, tenant_id=tenant.id)
    return tenant
