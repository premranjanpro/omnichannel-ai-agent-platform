from datetime import UTC, datetime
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
from app.database.models import (
    ApiRequestLog,
    AuditLog,
    LoginLog,
    Message,
    PlatformDefaultConfig,
    Tenant,
    TenantControlConfig,
    TenantUsageQuota,
    User,
)
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/admin", tags=["superadmin"])


class AdminTenantOut(BaseModel):
    id: UUID
    name: str
    slug: str
    status: str
    plan: str
    blocked_until: datetime | None = None
    allowed_ips: list[str] = Field(default_factory=list)
    blocked_ips: list[str] = Field(default_factory=list)
    superadmin_allowed_ips: list[str] = Field(default_factory=list)
    superadmin_blocked_ips: list[str] = Field(default_factory=list)
    quota_summary: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class UpdateTenantStatusRequest(BaseModel):
    status: str = Field(pattern=r"^(active|read_only|suspended|blocked)$")


class UpdateTenantGovernanceRequest(BaseModel):
    status: str = Field(pattern=r"^(active|read_only|suspended|blocked)$")
    blocked_until: datetime | None = None
    superadmin_allowed_ips: list[str] = Field(default_factory=list)
    superadmin_blocked_ips: list[str] = Field(default_factory=list)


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


def _to_admin_tenant_out(t: Tenant, quota_summary: dict[str, Any] | None = None) -> AdminTenantOut:
    return AdminTenantOut(
        id=t.id,
        name=t.name,
        slug=t.slug,
        status=t.status,
        plan=t.plan,
        blocked_until=t.blocked_until,
        allowed_ips=list(t.allowed_ips_json or []),
        blocked_ips=list(t.blocked_ips_json or []),
        superadmin_allowed_ips=list(t.superadmin_allowed_ips_json or []),
        superadmin_blocked_ips=list(t.superadmin_blocked_ips_json or []),
        quota_summary=quota_summary or {},
        created_at=t.created_at,
    )


@router.get("/tenants", response_model=list[AdminTenantOut])
async def list_all_tenants(
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[AdminTenantOut]:
    """Superuser view: list every registered tenant across the platform with quota & usage summary."""
    db.add(
        AuditLog(
            tenant_id=None,
            actor_user_id=auth.user.id,
            action="admin.tenants.list",
            target_type="platform",
            target_id="all_tenants",
            details_json={"superadmin_email": auth.user.email},
        )
    )
    await db.commit()
    result = await db.execute(select(Tenant).order_by(desc(Tenant.created_at)))
    tenants = list(result.scalars().all())
    default_cfg = (
        await db.execute(select(PlatformDefaultConfig).where(PlatformDefaultConfig.key == "default"))
    ).scalar_one_or_none()
    quotas = {
        q.tenant_id: q
        for q in (await db.execute(select(TenantUsageQuota))).scalars().all()
    }
    ctrls = {
        c.tenant_id: c
        for c in (await db.execute(select(TenantControlConfig))).scalars().all()
    }
    today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    today_rows = (
        await db.execute(
            select(Message.tenant_id, func.sum(Message.input_tokens + Message.output_tokens))
            .where(Message.created_at >= today_start, Message.tenant_id.is_not(None))
            .group_by(Message.tenant_id)
        )
    ).all()
    today_tokens = {tid: int(tot or 0) for tid, tot in today_rows}

    out: list[AdminTenantOut] = []
    for t in tenants:
        q = quotas.get(t.id)
        c = ctrls.get(t.id)
        is_unlim = c.is_unlimited if c else (default_cfg.is_unlimited if default_cfg else False)
        monthly_lim = q.monthly_token_limit if q else (default_cfg.monthly_token_limit if default_cfg else 500_000)
        daily_lim = c.daily_token_limit if c else (default_cfg.daily_token_limit if default_cfg else 25_000)
        rpm_lim = q.api_rpm_limit if q else (default_cfg.api_rpm_limit if default_cfg else 120)
        used_m = q.tokens_used if q else 0
        out.append(
            _to_admin_tenant_out(
                t,
                quota_summary={
                    "plan": q.plan if q else t.plan,
                    "is_unlimited": is_unlim,
                    "monthly_token_limit": monthly_lim,
                    "daily_token_limit": daily_lim,
                    "tokens_used": used_m,
                    "tokens_today": today_tokens.get(t.id, 0),
                    "api_rpm_limit": rpm_lim,
                },
            )
        )
    return out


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
    return _to_admin_tenant_out(tenant)


@router.patch("/tenants/{tenant_id}/governance", response_model=AdminTenantOut)
async def update_tenant_governance(
    tenant_id: UUID,
    body: UpdateTenantGovernanceRequest,
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> AdminTenantOut:
    """Superuser action: set tenant block/read-only/timed-block & superadmin IP allow/block rules."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    tenant.status = body.status
    tenant.blocked_until = body.blocked_until
    tenant.superadmin_allowed_ips_json = [ip.strip() for ip in body.superadmin_allowed_ips if ip.strip()]
    tenant.superadmin_blocked_ips_json = [ip.strip() for ip in body.superadmin_blocked_ips if ip.strip()]
    db.add(
        AuditLog(
            tenant_id=tenant.id,
            actor_user_id=auth.user.id,
            action="superadmin.tenant_governance_updated",
            target_type="tenant",
            target_id=str(tenant.id),
            details_json={
                "status": body.status,
                "blocked_until": body.blocked_until.isoformat() if body.blocked_until else None,
                "superadmin_allowed_ips": tenant.superadmin_allowed_ips_json,
                "superadmin_blocked_ips": tenant.superadmin_blocked_ips_json,
            },
        )
    )
    await db.commit()
    await db.refresh(tenant)
    return _to_admin_tenant_out(tenant)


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
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[GlobalMessageLogOut]:
    """Superuser centralized Q&A logs across all tenants (or filtered by tenant_id)."""
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=auth.user.id,
            action="admin.logs.read",
            target_type="message_logs",
            target_id=str(tenant_id) if tenant_id else "all",
            details_json={"limit": limit},
        )
    )
    await db.commit()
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


@router.get("/reports/request-logs")
async def superadmin_request_logs(
    tenant_id: UUID | None = Query(default=None),
    method: str = Query(default="", max_length=16),
    status_code: int | None = Query(default=None),
    ip: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=120),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Superadmin report: inspect masked API request/response logs across all tenants."""
    stmt = (
        select(ApiRequestLog, Tenant.slug)
        .outerjoin(Tenant, Tenant.id == ApiRequestLog.tenant_id)
        .order_by(desc(ApiRequestLog.created_at))
        .limit(limit)
    )
    if tenant_id is not None:
        stmt = stmt.where(ApiRequestLog.tenant_id == tenant_id)
    if method.strip():
        stmt = stmt.where(ApiRequestLog.method == method.strip().upper())
    if status_code is not None:
        stmt = stmt.where(ApiRequestLog.status_code == status_code)
    if ip.strip():
        stmt = stmt.where(ApiRequestLog.ip_address.contains(ip.strip()))
    if date_from is not None:
        stmt = stmt.where(ApiRequestLog.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(ApiRequestLog.created_at <= date_to)

    rows = (await db.execute(stmt)).all()
    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log, t_slug in rows:
        item = {
            "id": str(log.id),
            "tenant_id": str(log.tenant_id) if log.tenant_id else None,
            "tenant_slug": t_slug or "platform",
            "actor_email": log.actor_email,
            "method": log.method,
            "path": log.path,
            "status_code": log.status_code,
            "ip_address": log.ip_address,
            "duration_ms": log.duration_ms,
            "request_body": log.request_body_json,
            "response_body": log.response_body_json,
            "created_at": log.created_at.isoformat(),
        }
        if term:
            hay = f"{item['tenant_slug']} {item['actor_email']} {item['method']} {item['path']} {item['ip_address']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out


@router.get("/reports/login-logs")
async def superadmin_login_logs(
    tenant_id: UUID | None = Query(default=None),
    status_filter: str = Query(default="", alias="status", max_length=32),
    ip: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=120),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Superadmin report: inspect login history and client IP addresses across all tenants."""
    stmt = (
        select(LoginLog, Tenant.slug)
        .outerjoin(Tenant, Tenant.id == LoginLog.tenant_id)
        .order_by(desc(LoginLog.created_at))
        .limit(limit)
    )
    if tenant_id is not None:
        stmt = stmt.where(LoginLog.tenant_id == tenant_id)
    if status_filter.strip():
        stmt = stmt.where(LoginLog.status == status_filter.strip().lower())
    if ip.strip():
        stmt = stmt.where(LoginLog.ip_address.contains(ip.strip()))
    if date_from is not None:
        stmt = stmt.where(LoginLog.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(LoginLog.created_at <= date_to)

    rows = (await db.execute(stmt)).all()
    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log, t_slug in rows:
        item = {
            "id": str(log.id),
            "tenant_id": str(log.tenant_id) if log.tenant_id else None,
            "tenant_slug": t_slug or "platform",
            "email": log.email,
            "ip_address": log.ip_address,
            "user_agent": log.user_agent,
            "status": log.status,
            "failure_reason": log.failure_reason,
            "created_at": log.created_at.isoformat(),
        }
        if term:
            hay = f"{item['tenant_slug']} {item['email']} {item['ip_address']} {item['status']} {item['failure_reason']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out


@router.get("/reports/audit-logs")
async def superadmin_audit_logs(
    tenant_id: UUID | None = Query(default=None),
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Superadmin report: inspect audit trail across all tenants."""
    stmt = (
        select(AuditLog, User.email, User.full_name, Tenant.slug)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .outerjoin(Tenant, Tenant.id == AuditLog.tenant_id)
        .order_by(desc(AuditLog.created_at))
        .limit(limit)
    )
    if tenant_id is not None:
        stmt = stmt.where(AuditLog.tenant_id == tenant_id)
    rows = (await db.execute(stmt)).all()
    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log, actor_email, actor_name, t_slug in rows:
        item = {
            "id": str(log.id),
            "tenant_slug": t_slug or "platform",
            "action": log.action,
            "target_type": log.target_type,
            "target_id": log.target_id,
            "actor_email": actor_email or "system",
            "actor_name": actor_name or "System",
            "details": log.details_json or {},
            "created_at": log.created_at.isoformat(),
        }
        if term:
            hay = f"{item['tenant_slug']} {item['action']} {item['target_type']} {item['target_id']} {item['actor_email']} {item['details']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out
