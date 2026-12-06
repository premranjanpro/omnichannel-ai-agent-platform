from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_menu, require_permission, require_tenant
from app.auth.schemas import InviteMemberRequest, MemberResponse
from app.core.governance import build_menu_permissions
from app.core.security import hash_password
from app.database.models import (
    Agent,
    ApiRequestLog,
    AuditLog,
    Conversation,
    CustomerProfile,
    Flow,
    KnowledgeBase,
    LeadRecord,
    LoginLog,
    Message,
    TenantMembership,
    TenantUsageQuota,
    User,
    WalletAccount,
    WalletLedger,
)
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/tenants", tags=["tenants"])

DEFAULT_ROLE_MENUS: dict[str, list[str]] = {
    "owner": ["*"],
    "admin": ["dashboard", "agents", "models", "flows", "rag", "plugins", "wa", "templates", "voice", "roles", "customers", "inbox", "approvals", "evals", "campaigns", "payments", "team", "audit", "reports"],
    "manager": ["dashboard", "customers", "inbox", "approvals", "campaigns", "wa", "templates", "reports"],
    "operator": ["inbox", "customers", "voice", "contacts"],
    "viewer": ["dashboard", "evals", "payments", "customers", "reports"],
}


class UpdateMemberPermissionsRequest(BaseModel):
    role: str = Field(pattern=r"^(owner|admin|manager|operator|viewer)$")
    allowed_menus: list[str] = Field(min_length=1)
    menu_permissions: dict[str, list[str]] | None = None


class TenantIpPolicyRequest(BaseModel):
    allowed_ips: list[str] = Field(default_factory=list)
    blocked_ips: list[str] = Field(default_factory=list)


@router.get("/me/members", response_model=list[MemberResponse])
async def list_tenant_members(
    auth: AuthContext = Depends(require_permission("team", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[MemberResponse]:
    """List all members belonging to the current tenant with menu permissions."""
    assert auth.tenant is not None
    result = await db.execute(
        select(User, TenantMembership)
        .join(TenantMembership, TenantMembership.user_id == User.id)
        .where(TenantMembership.tenant_id == auth.tenant.id)
    )
    out: list[MemberResponse] = []
    for u, m in result.all():
        menus = list(m.allowed_menus_json or DEFAULT_ROLE_MENUS.get(m.role, ["*"]))
        perms = build_menu_permissions(
            role=m.role,
            allowed_menus=menus,
            explicit_perms=m.menu_permissions_json or None,
        )
        out.append(
            MemberResponse(
                user_id=u.id,
                email=u.email,
                full_name=u.full_name,
                role=m.role,
                allowed_menus=menus,
                menu_permissions=perms,
            )
        )
    return out


@router.post("/me/members", response_model=MemberResponse, status_code=status.HTTP_201_CREATED)
async def add_tenant_member(
    body: InviteMemberRequest,
    auth: AuthContext = Depends(require_permission("team", "add")),
    db: AsyncSession = Depends(get_db),
) -> MemberResponse:
    """Add a new member to the current tenant with granular menu permissions."""
    assert auth.tenant is not None
    if auth.role not in {"owner", "admin", "platform_super_admin"} and not auth.user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only tenant owner or admin can add members",
        )

    email = body.email.strip().lower()
    user_res = await db.execute(select(User).where(User.email == email))
    user = user_res.scalar_one_or_none()
    if user is None:
        user = User(
            email=email,
            password_hash=hash_password(body.password),
            full_name=body.full_name.strip(),
            is_active=True,
            is_superadmin=False,
            email_verified=True,
        )
        db.add(user)
        await db.flush()

    existing = await db.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == auth.tenant.id,
            TenantMembership.user_id == user.id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User already in tenant")

    menus = body.allowed_menus or (list(body.menu_permissions.keys()) if body.menu_permissions else DEFAULT_ROLE_MENUS.get(body.role, ["inbox", "customers"]))
    perms = build_menu_permissions(
        role=body.role,
        allowed_menus=menus,
        explicit_perms=body.menu_permissions,
    )
    membership = TenantMembership(
        tenant_id=auth.tenant.id,
        user_id=user.id,
        role=body.role,
        allowed_menus_json=menus,
        menu_permissions_json=perms,
    )
    audit = AuditLog(
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        action="tenant.member_added",
        target_type="user",
        target_id=str(user.id),
        details_json={"email": email, "role": body.role, "allowed_menus": menus, "menu_permissions": perms},
    )
    db.add_all([membership, audit])
    await db.commit()

    return MemberResponse(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=body.role,
        allowed_menus=menus,
        menu_permissions=perms,
    )


@router.patch("/me/members/{user_id}/permissions", response_model=MemberResponse)
async def update_member_permissions(
    user_id: UUID,
    body: UpdateMemberPermissionsRequest,
    auth: AuthContext = Depends(require_permission("team", "edit")),
    db: AsyncSession = Depends(get_db),
) -> MemberResponse:
    """Update a staff user's role and allowed menu tabs."""
    assert auth.tenant is not None
    if auth.role not in {"owner", "admin", "platform_super_admin"} and not auth.user.is_superadmin:
        raise HTTPException(status_code=403, detail="Only owner or admin can update permissions")

    res = await db.execute(
        select(TenantMembership, User)
        .join(User, User.id == TenantMembership.user_id)
        .where(
            TenantMembership.tenant_id == auth.tenant.id,
            TenantMembership.user_id == user_id,
        )
    )
    row = res.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Member not found in tenant")
    membership, user = row
    membership.role = body.role
    membership.allowed_menus_json = body.allowed_menus
    perms = build_menu_permissions(
        role=body.role,
        allowed_menus=body.allowed_menus,
        explicit_perms=body.menu_permissions,
    )
    membership.menu_permissions_json = perms
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tenant.member_permissions_updated",
            target_type="user",
            target_id=str(user.id),
            details_json={"email": user.email, "role": body.role, "allowed_menus": body.allowed_menus, "menu_permissions": perms},
        )
    )
    await db.commit()
    return MemberResponse(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=membership.role,
        allowed_menus=list(membership.allowed_menus_json),
        menu_permissions=perms,
    )


class BrandingUpdateRequest(BaseModel):
    brand_color: str = Field(default="#4f46e5", max_length=32)
    brand_logo_url: str = Field(default="", max_length=500)
    custom_domain: str = Field(default="", max_length=255)


@router.get("/me/branding")
async def get_tenant_branding(
    auth: AuthContext = Depends(require_tenant),
) -> dict[str, str]:
    assert auth.tenant is not None
    return {
        "tenant_name": auth.tenant.name,
        "brand_color": auth.tenant.brand_color,
        "brand_logo_url": auth.tenant.brand_logo_url,
        "custom_domain": auth.tenant.custom_domain,
    }


@router.get("/me/analytics")
async def get_tenant_analytics(
    auth: AuthContext = Depends(require_menu("dashboard")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return live analytics: conversations, AI vs human handoff rate, quota usage & wallet ledger summary."""
    assert auth.tenant is not None
    tid = auth.tenant.id

    conv_rows = (
        await db.execute(
            select(Conversation.status, Conversation.channel, func.count(Conversation.id))
            .where(Conversation.tenant_id == tid)
            .group_by(Conversation.status, Conversation.channel)
        )
    ).all()
    total_convs = 0
    ai_active_convs = 0
    handoff_convs = 0
    channel_breakdown: dict[str, int] = {}
    for st, ch, cnt in conv_rows:
        c = int(cnt)
        total_convs += c
        if st in {"human_handoff", "assigned", "escalated"}:
            handoff_convs += c
        else:
            ai_active_convs += c
        channel_breakdown[ch] = channel_breakdown.get(ch, 0) + c

    handoff_rate_pct = round((handoff_convs / total_convs) * 100, 1) if total_convs > 0 else 0.0

    msg_rows = (
        await db.execute(
            select(Message.role, func.count(Message.id))
            .where(Message.tenant_id == tid)
            .group_by(Message.role)
        )
    ).all()
    msg_counts = {r: int(c) for r, c in msg_rows}

    quota = (
        await db.execute(select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == tid))
    ).scalar_one_or_none()

    agents_count = int((await db.execute(select(func.count(Agent.id)).where(Agent.tenant_id == tid))).scalar() or 0)
    flows_count = int((await db.execute(select(func.count(Flow.id)).where(Flow.tenant_id == tid))).scalar() or 0)
    kb_count = int((await db.execute(select(func.count(KnowledgeBase.id)).where(KnowledgeBase.tenant_id == tid))).scalar() or 0)
    customers_count = int((await db.execute(select(func.count(CustomerProfile.id)).where(CustomerProfile.tenant_id == tid))).scalar() or 0)

    total_balance_minor = int(
        (await db.execute(select(func.coalesce(func.sum(WalletAccount.balance_minor), 0)).where(WalletAccount.tenant_id == tid))).scalar() or 0
    )

    ledger_rows = (
        await db.execute(
            select(WalletLedger, WalletAccount.owner_id)
            .join(WalletAccount, WalletAccount.id == WalletLedger.wallet_id)
            .where(WalletAccount.tenant_id == tid)
            .order_by(desc(WalletLedger.created_at))
            .limit(10)
        )
    ).all()

    total_credits_minor = sum(l.amount_minor for l, _ in ledger_rows if l.entry_type == "credit")
    total_debits_minor = sum(l.amount_minor for l, _ in ledger_rows if l.entry_type == "debit")

    return {
        "tenant_name": auth.tenant.name,
        "tenant_slug": auth.tenant.slug,
        "conversations": {
            "total": total_convs,
            "ai_active": ai_active_convs,
            "human_handoff": handoff_convs,
            "handoff_rate_pct": handoff_rate_pct,
            "by_channel": channel_breakdown,
        },
        "messages": {
            "total": sum(msg_counts.values()),
            "user": msg_counts.get("user", 0),
            "ai_assistant": msg_counts.get("assistant", 0),
            "human_agent": msg_counts.get("human_agent", 0),
        },
        "resources": {
            "agents": agents_count,
            "flows": flows_count,
            "knowledge_bases": kb_count,
            "customers": customers_count,
        },
        "quota": {
            "plan": quota.plan if quota else auth.tenant.plan,
            "tokens_used": quota.tokens_used if quota else 0,
            "monthly_token_limit": quota.monthly_token_limit if quota else 100_000,
            "voice_minutes_used": quota.voice_minutes_used if quota else 0,
            "voice_minutes_limit": quota.voice_minutes_limit if quota else 60,
        },
        "wallets": {
            "total_balance_minor": total_balance_minor,
            "recent_credits_minor": total_credits_minor,
            "recent_debits_minor": total_debits_minor,
            "recent_transactions": [
                {
                    "id": str(l.id),
                    "owner_id": o,
                    "entry_type": l.entry_type,
                    "amount_minor": l.amount_minor,
                    "purpose": l.purpose,
                    "description": l.description,
                    "created_at": l.created_at.isoformat(),
                }
                for l, o in ledger_rows
            ],
        },
    }


@router.get("/me/ip-policy")
async def get_tenant_ip_policy(
    auth: AuthContext = Depends(require_permission("team", "read")),
) -> dict[str, Any]:
    """Return tenant-configured IP allowlist and blocklist."""
    assert auth.tenant is not None
    return {
        "allowed_ips": list(auth.tenant.allowed_ips_json or []),
        "blocked_ips": list(auth.tenant.blocked_ips_json or []),
        "superadmin_allowed_ips": list(auth.tenant.superadmin_allowed_ips_json or []),
        "superadmin_blocked_ips": list(auth.tenant.superadmin_blocked_ips_json or []),
    }


@router.patch("/me/ip-policy")
async def update_tenant_ip_policy(
    body: TenantIpPolicyRequest,
    auth: AuthContext = Depends(require_permission("team", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Update tenant-level IP allowlist and blocklist."""
    assert auth.tenant is not None
    auth.tenant.allowed_ips_json = [ip.strip() for ip in body.allowed_ips if ip.strip()]
    auth.tenant.blocked_ips_json = [ip.strip() for ip in body.blocked_ips if ip.strip()]
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tenant.ip_policy_updated",
            target_type="tenant",
            target_id=str(auth.tenant.id),
            details_json={
                "allowed_ips": auth.tenant.allowed_ips_json,
                "blocked_ips": auth.tenant.blocked_ips_json,
            },
        )
    )
    await db.commit()
    return {
        "allowed_ips": auth.tenant.allowed_ips_json,
        "blocked_ips": auth.tenant.blocked_ips_json,
    }


@router.get("/me/reports/request-logs")
async def tenant_request_logs(
    method: str = Query(default="", max_length=16),
    status_code: int | None = Query(default=None),
    ip: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=120),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    auth: AuthContext = Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Tenant report: inspect masked API request/response logs for this tenant."""
    assert auth.tenant is not None
    stmt = (
        select(ApiRequestLog)
        .where(ApiRequestLog.tenant_id == auth.tenant.id)
        .order_by(desc(ApiRequestLog.created_at))
        .limit(limit)
    )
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

    rows = (await db.execute(stmt)).scalars().all()
    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log in rows:
        item = {
            "id": str(log.id),
            "tenant_id": str(log.tenant_id),
            "tenant_slug": auth.tenant.slug,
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
            hay = f"{item['actor_email']} {item['method']} {item['path']} {item['ip_address']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out


@router.get("/me/reports/login-logs")
async def tenant_login_logs(
    status_filter: str = Query(default="", alias="status", max_length=32),
    ip: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=120),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    auth: AuthContext = Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Tenant report: inspect login history and client IP addresses for this tenant."""
    assert auth.tenant is not None
    stmt = (
        select(LoginLog)
        .where(LoginLog.tenant_id == auth.tenant.id)
        .order_by(desc(LoginLog.created_at))
        .limit(limit)
    )
    if status_filter.strip():
        stmt = stmt.where(LoginLog.status == status_filter.strip().lower())
    if ip.strip():
        stmt = stmt.where(LoginLog.ip_address.contains(ip.strip()))
    if date_from is not None:
        stmt = stmt.where(LoginLog.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(LoginLog.created_at <= date_to)

    rows = (await db.execute(stmt)).scalars().all()
    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log in rows:
        item = {
            "id": str(log.id),
            "tenant_id": str(log.tenant_id),
            "tenant_slug": auth.tenant.slug,
            "email": log.email,
            "ip_address": log.ip_address,
            "user_agent": log.user_agent,
            "status": log.status,
            "failure_reason": log.failure_reason,
            "created_at": log.created_at.isoformat(),
        }
        if term:
            hay = f"{item['email']} {item['ip_address']} {item['status']} {item['failure_reason']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out


@router.get("/me/audit-logs")
async def list_tenant_audit_logs(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=300),
    auth: AuthContext = Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return searchable tenant audit trail (flows, permissions, model keys, wallet adjustments)."""
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(AuditLog, User.email, User.full_name)
            .outerjoin(User, User.id == AuditLog.actor_user_id)
            .where(AuditLog.tenant_id == auth.tenant.id)
            .order_by(desc(AuditLog.created_at))
            .limit(limit)
        )
    ).all()

    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log, actor_email, actor_name in rows:
        item = {
            "id": str(log.id),
            "action": log.action,
            "target_type": log.target_type,
            "target_id": log.target_id,
            "actor_email": actor_email or "system",
            "actor_name": actor_name or "System",
            "details": log.details_json or {},
            "created_at": log.created_at.isoformat(),
        }
        if term:
            hay = f"{item['action']} {item['target_type']} {item['target_id']} {item['actor_email']} {item['details']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out


class AdminCopilotRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


@router.post("/me/admin-ai/chat")
async def admin_copilot_chat(
    body: AdminCopilotRequest,
    auth: AuthContext = Depends(require_permission("dashboard", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Admin AI Copilot: query live leads/analytics, email leads, skip leads, or inspect agents."""
    from app.tools.admin_copilot import run_admin_copilot_turn

    assert auth.tenant is not None
    return await run_admin_copilot_turn(
        db,
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        message=body.message,
    )


@router.patch("/me/branding")
async def update_tenant_branding(
    body: BrandingUpdateRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    assert auth.tenant is not None
    auth.tenant.brand_color = body.brand_color.strip() or "#4f46e5"
    auth.tenant.brand_logo_url = body.brand_logo_url.strip()
    auth.tenant.custom_domain = body.custom_domain.strip()
    await db.commit()
    return {
        "tenant_name": auth.tenant.name,
        "brand_color": auth.tenant.brand_color,
        "brand_logo_url": auth.tenant.brand_logo_url,
        "custom_domain": auth.tenant.custom_domain,
    }


@router.get("/me/analytics")
async def get_tenant_analytics(
    auth: AuthContext = Depends(require_menu("dashboard")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return live analytics: conversations, AI vs human handoff rate, quota usage & wallet ledger summary."""
    assert auth.tenant is not None
    tid = auth.tenant.id

    conv_rows = (
        await db.execute(
            select(Conversation.status, Conversation.channel, func.count(Conversation.id))
            .where(Conversation.tenant_id == tid)
            .group_by(Conversation.status, Conversation.channel)
        )
    ).all()
    total_convs = 0
    ai_active_convs = 0
    handoff_convs = 0
    channel_breakdown: dict[str, int] = {}
    for st, ch, cnt in conv_rows:
        c = int(cnt)
        total_convs += c
        if st in {"human_handoff", "assigned", "escalated"}:
            handoff_convs += c
        else:
            ai_active_convs += c
        channel_breakdown[ch] = channel_breakdown.get(ch, 0) + c

    handoff_rate_pct = round((handoff_convs / total_convs) * 100, 1) if total_convs > 0 else 0.0

    msg_rows = (
        await db.execute(
            select(Message.role, func.count(Message.id))
            .where(Message.tenant_id == tid)
            .group_by(Message.role)
        )
    ).all()
    msg_counts = {r: int(c) for r, c in msg_rows}

    quota = (
        await db.execute(select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == tid))
    ).scalar_one_or_none()

    agents_count = int((await db.execute(select(func.count(Agent.id)).where(Agent.tenant_id == tid))).scalar() or 0)
    flows_count = int((await db.execute(select(func.count(Flow.id)).where(Flow.tenant_id == tid))).scalar() or 0)
    kb_count = int((await db.execute(select(func.count(KnowledgeBase.id)).where(KnowledgeBase.tenant_id == tid))).scalar() or 0)
    customers_count = int((await db.execute(select(func.count(CustomerProfile.id)).where(CustomerProfile.tenant_id == tid))).scalar() or 0)

    total_balance_minor = int(
        (await db.execute(select(func.coalesce(func.sum(WalletAccount.balance_minor), 0)).where(WalletAccount.tenant_id == tid))).scalar() or 0
    )

    ledger_rows = (
        await db.execute(
            select(WalletLedger, WalletAccount.owner_id)
            .join(WalletAccount, WalletAccount.id == WalletLedger.wallet_id)
            .where(WalletAccount.tenant_id == tid)
            .order_by(desc(WalletLedger.created_at))
            .limit(10)
        )
    ).all()

    total_credits_minor = sum(l.amount_minor for l, _ in ledger_rows if l.entry_type == "credit")
    total_debits_minor = sum(l.amount_minor for l, _ in ledger_rows if l.entry_type == "debit")

    return {
        "tenant_name": auth.tenant.name,
        "tenant_slug": auth.tenant.slug,
        "conversations": {
            "total": total_convs,
            "ai_active": ai_active_convs,
            "human_handoff": handoff_convs,
            "handoff_rate_pct": handoff_rate_pct,
            "by_channel": channel_breakdown,
        },
        "messages": {
            "total": sum(msg_counts.values()),
            "user": msg_counts.get("user", 0),
            "ai_assistant": msg_counts.get("assistant", 0),
            "human_agent": msg_counts.get("human_agent", 0),
        },
        "resources": {
            "agents": agents_count,
            "flows": flows_count,
            "knowledge_bases": kb_count,
            "customers": customers_count,
        },
        "quota": {
            "plan": quota.plan if quota else auth.tenant.plan,
            "tokens_used": quota.tokens_used if quota else 0,
            "monthly_token_limit": quota.monthly_token_limit if quota else 100_000,
            "voice_minutes_used": quota.voice_minutes_used if quota else 0,
            "voice_minutes_limit": quota.voice_minutes_limit if quota else 60,
        },
        "wallets": {
            "total_balance_minor": total_balance_minor,
            "recent_credits_minor": total_credits_minor,
            "recent_debits_minor": total_debits_minor,
            "recent_transactions": [
                {
                    "id": str(l.id),
                    "owner_id": o,
                    "entry_type": l.entry_type,
                    "amount_minor": l.amount_minor,
                    "purpose": l.purpose,
                    "description": l.description,
                    "created_at": l.created_at.isoformat(),
                }
                for l, o in ledger_rows
            ],
        },
    }


@router.get("/me/ip-policy")
async def get_tenant_ip_policy(
    auth: AuthContext = Depends(require_permission("team", "read")),
) -> dict[str, Any]:
    """Return tenant-configured IP allowlist and blocklist."""
    assert auth.tenant is not None
    return {
        "allowed_ips": list(auth.tenant.allowed_ips_json or []),
        "blocked_ips": list(auth.tenant.blocked_ips_json or []),
        "superadmin_allowed_ips": list(auth.tenant.superadmin_allowed_ips_json or []),
        "superadmin_blocked_ips": list(auth.tenant.superadmin_blocked_ips_json or []),
    }


@router.patch("/me/ip-policy")
async def update_tenant_ip_policy(
    body: TenantIpPolicyRequest,
    auth: AuthContext = Depends(require_permission("team", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Update tenant-level IP allowlist and blocklist."""
    assert auth.tenant is not None
    auth.tenant.allowed_ips_json = [ip.strip() for ip in body.allowed_ips if ip.strip()]
    auth.tenant.blocked_ips_json = [ip.strip() for ip in body.blocked_ips if ip.strip()]
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tenant.ip_policy_updated",
            target_type="tenant",
            target_id=str(auth.tenant.id),
            details_json={
                "allowed_ips": auth.tenant.allowed_ips_json,
                "blocked_ips": auth.tenant.blocked_ips_json,
            },
        )
    )
    await db.commit()
    return {
        "allowed_ips": auth.tenant.allowed_ips_json,
        "blocked_ips": auth.tenant.blocked_ips_json,
    }


@router.get("/me/reports/request-logs")
async def tenant_request_logs(
    method: str = Query(default="", max_length=16),
    status_code: int | None = Query(default=None),
    ip: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=120),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    auth: AuthContext = Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Tenant report: inspect masked API request/response logs for this tenant."""
    assert auth.tenant is not None
    stmt = (
        select(ApiRequestLog)
        .where(ApiRequestLog.tenant_id == auth.tenant.id)
        .order_by(desc(ApiRequestLog.created_at))
        .limit(limit)
    )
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

    rows = (await db.execute(stmt)).scalars().all()
    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log in rows:
        item = {
            "id": str(log.id),
            "tenant_id": str(log.tenant_id),
            "tenant_slug": auth.tenant.slug,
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
            hay = f"{item['actor_email']} {item['method']} {item['path']} {item['ip_address']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out


@router.get("/me/reports/login-logs")
async def tenant_login_logs(
    status_filter: str = Query(default="", alias="status", max_length=32),
    ip: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=120),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    auth: AuthContext = Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Tenant report: inspect login history and client IP addresses for this tenant."""
    assert auth.tenant is not None
    stmt = (
        select(LoginLog)
        .where(LoginLog.tenant_id == auth.tenant.id)
        .order_by(desc(LoginLog.created_at))
        .limit(limit)
    )
    if status_filter.strip():
        stmt = stmt.where(LoginLog.status == status_filter.strip().lower())
    if ip.strip():
        stmt = stmt.where(LoginLog.ip_address.contains(ip.strip()))
    if date_from is not None:
        stmt = stmt.where(LoginLog.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(LoginLog.created_at <= date_to)

    rows = (await db.execute(stmt)).scalars().all()
    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log in rows:
        item = {
            "id": str(log.id),
            "tenant_id": str(log.tenant_id),
            "tenant_slug": auth.tenant.slug,
            "email": log.email,
            "ip_address": log.ip_address,
            "user_agent": log.user_agent,
            "status": log.status,
            "failure_reason": log.failure_reason,
            "created_at": log.created_at.isoformat(),
        }
        if term:
            hay = f"{item['email']} {item['ip_address']} {item['status']} {item['failure_reason']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out


@router.get("/me/audit-logs")
async def list_tenant_audit_logs(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=300),
    auth: AuthContext = Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return searchable tenant audit trail (flows, permissions, model keys, wallet adjustments)."""
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(AuditLog, User.email, User.full_name)
            .outerjoin(User, User.id == AuditLog.actor_user_id)
            .where(AuditLog.tenant_id == auth.tenant.id)
            .order_by(desc(AuditLog.created_at))
            .limit(limit)
        )
    ).all()

    term = q.strip().lower()
    out: list[dict[str, Any]] = []
    for log, actor_email, actor_name in rows:
        item = {
            "id": str(log.id),
            "action": log.action,
            "target_type": log.target_type,
            "target_id": log.target_id,
            "actor_email": actor_email or "system",
            "actor_name": actor_name or "System",
            "details": log.details_json or {},
            "created_at": log.created_at.isoformat(),
        }
        if term:
            hay = f"{item['action']} {item['target_type']} {item['target_id']} {item['actor_email']} {item['details']}".lower()
            if term not in hay:
                continue
        out.append(item)
    return out


class AdminCopilotRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


@router.post("/me/admin-ai/chat")
async def admin_copilot_chat(
    body: AdminCopilotRequest,
    auth: AuthContext = Depends(require_permission("dashboard", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Admin AI Copilot: query live leads/analytics, email leads, skip leads, or inspect agents."""
    from app.tools.admin_copilot import run_admin_copilot_turn

    assert auth.tenant is not None
    return await run_admin_copilot_turn(
        db,
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        message=body.message,
    )


@router.get("/me/export")
async def export_tenant_data(
    auth: AuthContext = Depends(require_permission("dashboard", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Export tenant workspace data (agents, flows, KBs, tools metadata, customers) without secrets."""
    from app.database.models import ApiTool

    assert auth.tenant is not None
    tid = auth.tenant.id
    agents = (await db.execute(select(Agent).where(Agent.tenant_id == tid))).scalars().all()
    flows = (await db.execute(select(Flow).where(Flow.tenant_id == tid))).scalars().all()
    kbs = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tid))).scalars().all()
    tools = (await db.execute(select(ApiTool).where(ApiTool.tenant_id == tid))).scalars().all()
    customers = (await db.execute(select(CustomerProfile).where(CustomerProfile.tenant_id == tid))).scalars().all()
    conv_count = int(
        (await db.execute(select(func.count(Conversation.id)).where(Conversation.tenant_id == tid))).scalar_one()
        or 0
    )
    msg_count = int(
        (await db.execute(select(func.count(Message.id)).where(Message.tenant_id == tid))).scalar_one()
        or 0
    )
    db.add(
        AuditLog(
            tenant_id=tid,
            actor_user_id=auth.user.id,
            action="tenant.data_exported",
            target_type="tenant",
            target_id=str(tid),
            details_json={"conversations": conv_count, "messages": msg_count},
        )
    )
    await db.commit()
    return {
        "tenant": {"id": str(auth.tenant.id), "name": auth.tenant.name, "slug": auth.tenant.slug},
        "agents": [{"id": str(a.id), "name": a.name, "slug": a.slug, "industry": a.industry} for a in agents],
        "flows": [{"id": str(f.id), "name": f.name, "version": f.version} for f in flows],
        "knowledge_bases": [{"id": str(k.id), "name": k.name, "audience_role": k.audience_role} for k in kbs],
        "api_tools": [{"id": str(t.id), "name": t.name, "method": t.http_method, "path": t.path, "status": t.status} for t in tools],
        "customers": [{"id": str(c.id), "display_name": c.display_name, "email": c.email, "role_key": c.role_key} for c in customers],
        "stats": {"conversations": conv_count, "messages": msg_count},
    }


@router.delete("/me/data")
async def delete_tenant_customer_data(
    confirm: str = Query(default=""),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """GDPR/compliance wipe of customer conversations, messages, profiles, and tool logs for this tenant."""
    from sqlalchemy import delete
    from app.database.models import ChannelOutbox, McpExecutionLog, ToolExecution, VoiceCall

    assert auth.tenant is not None
    if auth.role not in {"owner", "platform_super_admin"} and not auth.user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only tenant owner can delete tenant data")
    if confirm != "DELETE":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Pass ?confirm=DELETE to confirm data deletion")

    tid = auth.tenant.id
    m_res = await db.execute(delete(Message).where(Message.tenant_id == tid))
    c_res = await db.execute(delete(Conversation).where(Conversation.tenant_id == tid))
    p_res = await db.execute(delete(CustomerProfile).where(CustomerProfile.tenant_id == tid))
    t_res = await db.execute(delete(ToolExecution).where(ToolExecution.tenant_id == tid))
    v_res = await db.execute(delete(VoiceCall).where(VoiceCall.tenant_id == tid))
    mcp_res = await db.execute(delete(McpExecutionLog).where(McpExecutionLog.tenant_id == tid))
    out_res = await db.execute(delete(ChannelOutbox).where(ChannelOutbox.tenant_id == tid))
    db.add(
        AuditLog(
            tenant_id=tid,
            actor_user_id=auth.user.id,
            action="tenant.data_deleted",
            target_type="tenant",
            target_id=str(tid),
            details_json={
                "messages_deleted": m_res.rowcount or 0,
                "conversations_deleted": c_res.rowcount or 0,
                "customers_deleted": p_res.rowcount or 0,
                "tool_executions_deleted": t_res.rowcount or 0,
                "voice_calls_deleted": v_res.rowcount or 0,
                "mcp_logs_deleted": mcp_res.rowcount or 0,
                "outbox_deleted": out_res.rowcount or 0,
            },
        )
    )
    await db.commit()
    return {
        "status": "deleted",
        "messages_deleted": m_res.rowcount or 0,
        "conversations_deleted": c_res.rowcount or 0,
        "customers_deleted": p_res.rowcount or 0,
        "tool_executions_deleted": t_res.rowcount or 0,
    }


class TenantProfileOut(BaseModel):
    id: UUID
    name: str
    slug: str
    industry: str
    timezone: str
    language: str
    description: str
    onboarding_completed: bool


class UpdateTenantProfileRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    industry: str | None = Field(default=None, max_length=64)
    timezone: str | None = Field(default=None, max_length=64)
    language: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=2000)
    onboarding_completed: bool | None = None


class ApplyTemplateRequest(BaseModel):
    template_key: str = Field(pattern=r"^(cab|hospital|ecommerce|salon|hotel|school)$")
    switch_public_agent: bool = True


_INDUSTRY_TEMPLATES: dict[str, dict[str, Any]] = {
    "cab": {
        "industry": "cab",
        "agent_name": "Cab Booking Assistant",
        "agent_slug": "cab-assistant",
        "system_prompt": (
            "You are a helpful cab booking & support assistant. Help customers estimate fares, "
            "book cabs, check ride status, and answer cancellation policy questions accurately."
        ),
        "kb_name": "Cab Fare & Cancellation Policy",
        "kb_doc_title": "cab_policy.txt",
        "kb_doc_text": (
            "Cab Policy: Base fare starts at INR 50. Hatchback is INR 12/km, Sedan is INR 15/km, SUV is INR 20/km. "
            "Free cancellation is available within 5 minutes of booking. After 5 minutes, a INR 30 cancellation fee applies."
        ),
        "roles": [
            ("customer", "Passenger / Rider", "Books rides and checks fares"),
            ("driver", "Driver Partner", "Checks payouts and trip rules"),
        ],
    },
    "hospital": {
        "industry": "hospital",
        "agent_name": "Clinic Appointment Assistant",
        "agent_slug": "clinic-assistant",
        "system_prompt": (
            "You are a polite hospital & clinic front-desk AI assistant. Help patients find doctors, "
            "check available slots, book appointments, and answer clinic timing/policy questions."
        ),
        "kb_name": "Clinic Timings & Appointment Policy",
        "kb_doc_title": "clinic_policy.txt",
        "kb_doc_text": (
            "Clinic Policy: OPD hours are 9:00 AM to 7:00 PM Monday to Saturday. "
            "Patients should arrive 15 minutes before their slot. Rescheduling is free up to 2 hours prior."
        ),
        "roles": [
            ("customer", "Patient", "Books doctor appointments and checks timings"),
            ("associate", "Front Desk Staff", "Manages doctor schedules and patient queue"),
        ],
    },
    "ecommerce": {
        "industry": "ecommerce",
        "agent_name": "Order & Returns Support AI",
        "agent_slug": "ecommerce-assistant",
        "system_prompt": (
            "You are an e-commerce customer support assistant. Help customers look up orders, "
            "check return/cancellation policies, and process order cancellations safely."
        ),
        "kb_name": "Returns, Refunds & Cancellation Policy",
        "kb_doc_title": "ecommerce_policy.txt",
        "kb_doc_text": (
            "E-Commerce Policy: Orders can be cancelled for free before shipment. "
            "Delivered items are eligible for 7-day easy return if unused with original tags. Refunds process in 3-5 business days."
        ),
        "roles": [
            ("customer", "Shopper", "Tracks orders, requests cancellations & refunds"),
            ("associate", "Support Operator", "Handles escalations and refunds"),
        ],
    },
    "salon": {
        "industry": "salon",
        "agent_name": "Salon & Spa Concierge AI",
        "agent_slug": "salon-assistant",
        "system_prompt": (
            "You are a warm, stylish salon & spa concierge AI. Help clients explore hair/skin treatments, "
            "check stylist availability, book appointments, and answer service pricing & cancellation questions."
        ),
        "kb_name": "Salon Services, Pricing & Booking Policy",
        "kb_doc_title": "salon_policy.txt",
        "kb_doc_text": (
            "Salon Policy: Open 10:00 AM to 8:30 PM daily. HydraFacial is INR 2999, Hair Spa is INR 1499, "
            "Haircut & Styling starts at INR 699. Free rescheduling up to 3 hours before appointment."
        ),
        "roles": [
            ("customer", "Client", "Books salon services and checks pricing"),
            ("stylist", "Stylist / Therapist", "Checks daily roster and client bookings"),
        ],
    },
    "hotel": {
        "industry": "hotel",
        "agent_name": "Hotel Front-Desk AI",
        "agent_slug": "hotel-assistant",
        "system_prompt": (
            "You are a courteous hotel concierge AI. Help guests check room rates, book stays, "
            "request early check-in, and answer hotel policy questions."
        ),
        "kb_name": "Hotel Rooms & Check-in Policy",
        "kb_doc_title": "hotel_policy.txt",
        "kb_doc_text": (
            "Hotel Policy: Deluxe Room is INR 4500/night, Suite is INR 8500/night. Check-in 2:00 PM, Check-out 11:00 AM. "
            "Free cancellation up to 24 hours before check-in."
        ),
        "roles": [
            ("customer", "Guest", "Books rooms and requests concierge services"),
            ("staff", "Housekeeping / Desk", "Manages room readiness and guest requests"),
        ],
    },
    "school": {
        "industry": "school",
        "agent_name": "School Admissions & Parent AI",
        "agent_slug": "school-assistant",
        "system_prompt": (
            "You are a helpful school admissions & parent support AI. Answer fee structure, "
            "admission process, and campus timing questions accurately."
        ),
        "kb_name": "School Prospectus & Fee Policy",
        "kb_doc_title": "school_policy.txt",
        "kb_doc_text": (
            "School Policy: Nursery admission fee is INR 12000, monthly tuition INR 3500. "
            "Class 1 admission fee is INR 15000, monthly tuition INR 4200. Campus hours 8:00 AM to 2:30 PM."
        ),
        "roles": [
            ("customer", "Parent / Applicant", "Checks fees, admissions, and school timings"),
            ("associate", "Admissions Counselor", "Follows up on admission inquiries"),
        ],
    },
}


@router.get("/me/profile", response_model=TenantProfileOut)
async def get_tenant_profile(
    auth: AuthContext = Depends(require_tenant),
) -> TenantProfileOut:
    """Get current tenant's business onboarding profile."""
    assert auth.tenant is not None
    t = auth.tenant
    return TenantProfileOut(
        id=t.id,
        name=t.name,
        slug=t.slug,
        industry=t.industry,
        timezone=t.timezone,
        language=t.language,
        description=t.description,
        onboarding_completed=t.onboarding_completed,
    )


@router.patch("/me/profile", response_model=TenantProfileOut)
async def update_tenant_profile(
    body: UpdateTenantProfileRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> TenantProfileOut:
    """Update current tenant's business profile (onboarding wizard)."""
    assert auth.tenant is not None
    t = auth.tenant
    if body.name is not None:
        t.name = body.name.strip()
    if body.industry is not None:
        t.industry = body.industry.strip()
    if body.timezone is not None:
        t.timezone = body.timezone.strip()
    if body.language is not None:
        t.language = body.language.strip()
    if body.description is not None:
        t.description = body.description.strip()
    if body.onboarding_completed is not None:
        t.onboarding_completed = body.onboarding_completed
    else:
        t.onboarding_completed = True
    await db.commit()
    await db.refresh(t)
    return TenantProfileOut(
        id=t.id,
        name=t.name,
        slug=t.slug,
        industry=t.industry,
        timezone=t.timezone,
        language=t.language,
        description=t.description,
        onboarding_completed=t.onboarding_completed,
    )


@router.post("/me/apply-template")
async def apply_industry_template(
    body: ApplyTemplateRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """1-click provision starter Agent, Knowledge Base, and Roles for Cab, Hospital, or E-commerce."""
    from app.database.models import AgentKnowledgeBase, AgentScheduleConfig, Document, DocumentChunk, TenantRole

    assert auth.tenant is not None
    tid = auth.tenant.id
    tpl = _INDUSTRY_TEMPLATES[body.template_key]

    auth.tenant.industry = tpl["industry"]
    auth.tenant.onboarding_completed = True

    # 1. Roles
    for role_key, display_name, desc in tpl["roles"]:
        existing_role = (
            await db.execute(
                select(TenantRole).where(TenantRole.tenant_id == tid, TenantRole.role_key == role_key)
            )
        ).scalar_one_or_none()
        if existing_role is None:
            db.add(TenantRole(tenant_id=tid, role_key=role_key, display_name=display_name, description=desc))

    # 2. Starter Agent (optionally switch active public agent to the new industry)
    from app.models_registry.router import get_default_public_global_model

    default_global = await get_default_public_global_model(db)
    if body.switch_public_agent:
        existing_public = (
            await db.execute(select(Agent).where(Agent.tenant_id == tid, Agent.is_public.is_(True)))
        ).scalars().all()
        for pub_ag in existing_public:
            if pub_ag.slug != tpl["agent_slug"]:
                pub_ag.is_public = False

    ag_slug = tpl["agent_slug"]
    agent = (
        await db.execute(select(Agent).where(Agent.tenant_id == tid, Agent.slug == ag_slug))
    ).scalar_one_or_none()
    if agent is None:
        agent = Agent(
            tenant_id=tid,
            name=tpl["agent_name"],
            slug=ag_slug,
            public_slug=f"{auth.tenant.slug}-{ag_slug}",
            industry=tpl["industry"],
            system_prompt=tpl["system_prompt"],
            llm_provider=default_global.provider if default_global else "mock",
            llm_model=default_global.model_id if default_global else "mock-gpt-4o",
            model_config_id=default_global.id if default_global else None,
            is_public=True,
            status="active",
        )
        db.add(agent)
        await db.flush()
        db.add(
            AgentScheduleConfig(
                agent_id=agent.id,
                tenant_id=tid,
                persona_tone="friendly_concierge",
                persona_goal=f"Help {tpl['industry']} customers end-to-end.",
                fast_model_id=default_global.id if default_global else None,
                deep_model_id=default_global.id if default_global else None,
            )
        )
    elif body.switch_public_agent:
        agent.is_public = True

    # 3. Starter Knowledge Base + Policy Chunk
    kb = (
        await db.execute(
            select(KnowledgeBase).where(KnowledgeBase.tenant_id == tid, KnowledgeBase.name == tpl["kb_name"])
        )
    ).scalar_one_or_none()
    if kb is None:
        kb = KnowledgeBase(tenant_id=tid, name=tpl["kb_name"], audience_role="customer")
        db.add(kb)
        await db.flush()
        doc = Document(
            tenant_id=tid,
            knowledge_base_id=kb.id,
            filename=tpl["kb_doc_title"],
            content_type="text/plain",
            storage_path=f"template://{tpl['kb_doc_title']}",
            status="completed",
        )
        db.add(doc)
        await db.flush()

        from app.embeddings.factory import get_embedding_provider

        embedder = get_embedding_provider(kb.embedding_provider)
        vectors = await embedder.embed_texts(
            [tpl["kb_doc_text"]],
            model=kb.embedding_model,
            dimensions=kb.embedding_dimensions,
        )
        db.add(
            DocumentChunk(
                tenant_id=tid,
                knowledge_base_id=kb.id,
                document_id=doc.id,
                chunk_index=0,
                page_number=1,
                content=tpl["kb_doc_text"],
                token_count=len(tpl["kb_doc_text"].split()),
                embedding_vector=vectors[0],
                metadata_json={"filename": tpl["kb_doc_title"], "page": 1},
            )
        )

    # 4. Link KB to Agent
    link = (
        await db.execute(
            select(AgentKnowledgeBase).where(
                AgentKnowledgeBase.agent_id == agent.id,
                AgentKnowledgeBase.knowledge_base_id == kb.id,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        db.add(AgentKnowledgeBase(tenant_id=tid, agent_id=agent.id, knowledge_base_id=kb.id))

    await db.commit()
    return {
        "status": "applied",
        "template_key": body.template_key,
        "agent_id": str(agent.id),
        "knowledge_base_id": str(kb.id),
    }


class OnboardingPipelineRequest(BaseModel):
    template_key: str = Field(default="cab", min_length=2, max_length=60)
    api_name: str = Field(default="Business API", max_length=120)
    base_url: str = Field(default="https://api.example.com", max_length=500)
    spec_json: dict[str, Any] | None = None
    rag_title: str | None = Field(default=None, max_length=200)
    rag_text: str | None = None
    test_prompt: str = Field(default="What services and pricing do you offer?", min_length=2, max_length=500)
    auto_publish: bool = False


@router.post("/me/onboarding-pipeline")
async def run_intelligent_onboarding_pipeline(
    body: OnboardingPipelineRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """One-call Intelligent Business Onboarding: Template -> Swagger/Capabilities -> RAG -> Verify -> Publish."""
    from app.database.models import AgentTool, ApiConnection, ApiTool, Document, DocumentChunk
    from app.orchestration.runtime import CanonicalMessage, run_agent_turn
    from app.tools.capability_engine import build_capability_graph, classify_capability_group
    from app.tools.openapi_importer import parse_openapi_bundle

    assert auth.tenant is not None
    # 1. Apply industry template (Agent + Starter KB)
    applied = await apply_industry_template(
        ApplyTemplateRequest(template_key=body.template_key),
        auth=auth,
        db=db,
    )
    agent_id = UUID(applied["agent_id"])
    kb_id = UUID(applied["knowledge_base_id"])
    steps_summary: list[dict[str, Any]] = [
        {"step": "industry_template", "status": "completed", "template_key": body.template_key}
    ]

    # 2. Optional Swagger/OpenAPI import + capability auto-binding
    bound_tools: list[str] = []
    capability_counts: dict[str, int] = {}
    if body.spec_json:
        bundle = parse_openapi_bundle(body.spec_json)
        conn = ApiConnection(
            tenant_id=auth.tenant.id,
            name=body.api_name,
            base_url=bundle.base_url or body.base_url,
            auth_type="none",
            spec_version=bundle.version,
            status="active",
        )
        db.add(conn)
        await db.flush()
        tool_dicts: list[dict[str, Any]] = []
        for pt in bundle.tools:
            cap = classify_capability_group(pt.name, pt.path, pt.http_method, pt.description)
            tool = ApiTool(
                tenant_id=auth.tenant.id,
                connection_id=conn.id,
                name=pt.name,
                description=pt.description,
                http_method=pt.http_method,
                path=pt.path,
                parameters_schema=pt.parameters_schema,
                capability_group=cap,
                risk_level=pt.risk_level,
                requires_confirmation=pt.requires_confirmation,
                status="active",
            )
            db.add(tool)
            await db.flush()
            db.add(AgentTool(tenant_id=auth.tenant.id, agent_id=agent_id, tool_id=tool.id))
            bound_tools.append(tool.name)
            tool_dicts.append(
                {
                    "name": tool.name,
                    "http_method": tool.http_method,
                    "path": tool.path,
                    "capability_group": cap,
                    "parameters_schema": tool.parameters_schema,
                }
            )
        cap_graph = build_capability_graph(tool_dicts)
        capability_counts = cap_graph["capability_counts"]
        steps_summary.append(
            {
                "step": "swagger_capabilities",
                "status": "completed",
                "tools_bound": bound_tools,
                "capability_counts": capability_counts,
            }
        )

    # 3. Optional extra RAG text ingestion
    if body.rag_text and body.rag_text.strip():
        kb = await db.get(KnowledgeBase, kb_id)
        if kb is not None:
            from app.embeddings.factory import get_embedding_provider

            embedder = get_embedding_provider(kb.embedding_provider)
            vec = (
                await embedder.embed_texts(
                    [body.rag_text.strip()],
                    model=kb.embedding_model,
                    dimensions=kb.embedding_dimensions,
                )
            )[0]
            doc = Document(
                tenant_id=auth.tenant.id,
                knowledge_base_id=kb.id,
                filename=body.rag_title or "onboarding_faq.txt",
                storage_path="onboarding://inline",
                status="completed",
            )
            db.add(doc)
            await db.flush()
            db.add(
                DocumentChunk(
                    tenant_id=auth.tenant.id,
                    knowledge_base_id=kb.id,
                    document_id=doc.id,
                    chunk_index=0,
                    page_number=1,
                    content=body.rag_text.strip(),
                    token_count=len(body.rag_text.split()),
                    embedding_vector=vec,
                    metadata_json={"filename": doc.filename, "page": 1},
                )
            )
            steps_summary.append({"step": "rag_ingest", "status": "completed", "document": doc.filename})

    await db.commit()

    # 4. Run automated verification conversation
    verify_turn = await run_agent_turn(
        db,
        msg=CanonicalMessage(
            tenant_id=auth.tenant.id,
            agent_id=agent_id,
            channel="playground",
            text=body.test_prompt,
            external_user_id=f"onboarding-{agent_id}",
        ),
    )
    steps_summary.append(
        {
            "step": "test_conversation",
            "status": "completed" if verify_turn.reply else "warning",
            "rag_confidence": verify_turn.rag_confidence,
            "citations_count": len(verify_turn.citations),
        }
    )

    # 5. Optional auto-publish
    published = False
    if body.auto_publish and verify_turn.reply:
        agent_obj = await db.get(Agent, agent_id)
        if agent_obj is not None:
            agent_obj.is_public = True
            agent_obj.status = "active"
            await db.commit()
            published = True
    steps_summary.append({"step": "publish", "status": "completed" if published else "skipped"})

    from app.database.models import AuditLog

    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id if auth.user else None,
            action="tenant.onboarding_pipeline",
            target_type="tenant",
            target_id=str(auth.tenant.id),
            details_json={
                "template_key": body.template_key,
                "agent_id": str(agent_id),
                "knowledge_base_id": str(kb_id),
                "published": published,
                "steps": steps_summary,
            },
        )
    )
    await db.commit()

    return {
        "status": "completed",
        "agent_id": str(agent_id),
        "knowledge_base_id": str(kb_id),
        "published": published,
        "bound_tools": bound_tools,
        "capability_counts": capability_counts,
        "verification_reply": verify_turn.reply,
        "steps": steps_summary,
    }


@router.get("/me/onboarding-status")
async def get_onboarding_pipeline_status(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return the latest recorded onboarding pipeline run and step statuses for the tenant."""
    from app.database.models import AuditLog

    assert auth.tenant is not None
    log = (
        await db.execute(
            select(AuditLog)
            .where(
                AuditLog.tenant_id == auth.tenant.id,
                AuditLog.action == "tenant.onboarding_pipeline",
            )
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if log is None:
        return {"has_run": False, "steps": []}
    return {"has_run": True, "recorded_at": log.created_at.isoformat(), **(log.details_json or {})}
