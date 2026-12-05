from datetime import datetime
import time
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_superadmin
from app.auth.schemas import TokenResponse
from app.core.config import get_settings
from app.core.redis_client import get_sync_redis
from app.core.security import create_access_token
from app.core.storage import S3StorageBackend, storage_backend
from app.database.models import AuditLog, Message, Tenant
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/admin", tags=["superadmin"])


class AdminTenantOut(BaseModel):
    id: UUID
    name: str
    slug: str
    status: str
    plan: str
    created_at: datetime


class UpdateTenantStatusRequest(BaseModel):
    status: str = Field(pattern=r"^(active|suspended)$")


class GlobalMessageLogOut(BaseModel):
    id: UUID
    tenant_id: UUID
    conversation_id: UUID
    role: str
    content: str
    provider: str | None
    model: str | None
    input_tokens: int
    output_tokens: int
    latency_ms: int
    created_at: datetime


@router.get("/tenants", response_model=list[AdminTenantOut])
async def list_all_tenants(
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[AdminTenantOut]:
    """Superuser view: list every registered tenant across the platform."""
    result = await db.execute(select(Tenant).order_by(desc(Tenant.created_at)))
    return [
        AdminTenantOut(
            id=t.id, name=t.name, slug=t.slug, status=t.status, plan=t.plan, created_at=t.created_at
        )
        for t in result.scalars().all()
    ]


@router.patch("/tenants/{tenant_id}/status", response_model=AdminTenantOut)
async def update_tenant_status(
    tenant_id: UUID,
    body: UpdateTenantStatusRequest,
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> AdminTenantOut:
    """Superuser action: activate or suspend a tenant."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    tenant.status = body.status
    db.add(
        AuditLog(
            tenant_id=tenant.id,
            actor_user_id=auth.user.id,
            action="superadmin.tenant_status_updated",
            target_type="tenant",
            target_id=str(tenant.id),
            details_json={"status": body.status},
        )
    )
    await db.commit()
    await db.refresh(tenant)
    return AdminTenantOut(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        status=tenant.status,
        plan=tenant.plan,
        created_at=tenant.created_at,
    )


@router.post("/tenants/{tenant_id}/impersonate", response_model=TokenResponse)
async def impersonate_tenant(
    tenant_id: UUID,
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Superuser impersonation: issue a tenant-scoped JWT with full audit logging."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    db.add(
        AuditLog(
            tenant_id=tenant.id,
            actor_user_id=auth.user.id,
            action="superadmin.tenant_impersonated",
            target_type="tenant",
            target_id=str(tenant.id),
            details_json={"superadmin_email": auth.user.email, "tenant_slug": tenant.slug},
        )
    )
    await db.commit()

    token = create_access_token(
        user_id=auth.user.id,
        email=auth.user.email,
        is_superadmin=True,
        tenant_id=tenant.id,
        role="platform_super_admin",
        impersonated_by=auth.user.id,
    )
    return TokenResponse(
        access_token=token,
        user_id=auth.user.id,
        email=auth.user.email,
        is_superadmin=True,
        tenant_id=tenant.id,
        tenant_slug=tenant.slug,
        role="platform_super_admin",
    )


@router.post("/exit-impersonation", response_model=TokenResponse)
async def exit_impersonation(
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Exit silent tenant login and return to clean Superuser token."""
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id if auth.tenant else None,
            actor_user_id=auth.user.id,
            action="superadmin.impersonation_exited",
            target_type="user",
            target_id=str(auth.user.id),
        )
    )
    await db.commit()
    token = create_access_token(
        user_id=auth.user.id,
        email=auth.user.email,
        is_superadmin=True,
        tenant_id=None,
        role="platform_super_admin",
    )
    return TokenResponse(
        access_token=token,
        user_id=auth.user.id,
        email=auth.user.email,
        is_superadmin=True,
        tenant_id=None,
        tenant_slug=None,
        role="platform_super_admin",
    )


@router.get("/logs", response_model=list[GlobalMessageLogOut])
async def get_global_qa_logs(
    tenant_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[GlobalMessageLogOut]:
    """Superuser centralized Q&A logs across all tenants (or filtered by tenant_id)."""
    stmt = select(Message).order_by(desc(Message.created_at)).limit(limit)
    if tenant_id is not None:
        stmt = stmt.where(Message.tenant_id == tenant_id)
    result = await db.execute(stmt)
    return [
        GlobalMessageLogOut(
            id=m.id,
            tenant_id=m.tenant_id,
            conversation_id=m.conversation_id,
            role=m.role,
            content=m.content,
            provider=m.provider,
            model=m.model,
            input_tokens=m.input_tokens,
            output_tokens=m.output_tokens,
            latency_ms=m.latency_ms,
            created_at=m.created_at,
        )
        for m in result.scalars().all()
    ]


@router.get("/health")
async def superadmin_system_health(
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superuser system health diagnostics (DB, Redis, Storage, Mailer, Totals)."""
    from app.database.models import Agent, Conversation, CustomerProfile, Tenant

    settings = get_settings()
    t0 = time.perf_counter()
    db_ok = True
    dialect = "unknown"
    try:
        await db.execute(text("SELECT 1"))
        bind = db.get_bind()
        if bind is not None:
            dialect = bind.dialect.name
    except Exception:
        db_ok = False
    db_ms = round((time.perf_counter() - t0) * 1000, 2)

    redis_status = "in_memory_fallback"
    r = get_sync_redis()
    if r is not None:
        try:
            r.ping()
            redis_status = "connected"
        except Exception:
            redis_status = "error"

    tenants_count = int((await db.execute(select(func.count(Tenant.id)))).scalar() or 0)
    agents_count = int((await db.execute(select(func.count(Agent.id)))).scalar() or 0)
    convs_count = int((await db.execute(select(func.count(Conversation.id)))).scalar() or 0)
    profiles_count = int((await db.execute(select(func.count(CustomerProfile.id)))).scalar() or 0)

    return {
        "status": "healthy" if db_ok else "degraded",
        "database": {"ok": db_ok, "dialect": dialect, "latency_ms": db_ms},
        "redis": {"status": redis_status},
        "storage": {"backend": "s3" if isinstance(storage_backend, S3StorageBackend) else "local"},
        "mailer": {"mode": "smtp" if settings.smtp_host else "local_outbox"},
        "totals": {
            "tenants": tenants_count,
            "agents": agents_count,
            "conversations": convs_count,
            "customer_profiles": profiles_count,
        },
    }
