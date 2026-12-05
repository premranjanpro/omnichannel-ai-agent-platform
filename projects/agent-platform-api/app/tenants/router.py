from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_menu, require_tenant
from app.auth.schemas import InviteMemberRequest, MemberResponse
from app.core.security import hash_password
from app.database.models import (
    Agent,
    AuditLog,
    Conversation,
    CustomerProfile,
    Flow,
    KnowledgeBase,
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
    "admin": ["dashboard", "agents", "models", "flows", "rag", "plugins", "wa", "templates", "voice", "roles", "customers", "inbox", "approvals", "evals", "campaigns", "payments", "team", "audit"],
    "manager": ["dashboard", "customers", "inbox", "approvals", "campaigns", "wa", "templates"],
    "operator": ["inbox", "customers", "voice", "contacts"],
    "viewer": ["dashboard", "evals", "payments", "customers"],
}


class UpdateMemberPermissionsRequest(BaseModel):
    role: str = Field(pattern=r"^(owner|admin|manager|operator|viewer)$")
    allowed_menus: list[str] = Field(min_length=1)


@router.get("/me/members", response_model=list[MemberResponse])
async def list_tenant_members(
    auth: AuthContext = Depends(require_menu("team")),
    db: AsyncSession = Depends(get_db),
) -> list[MemberResponse]:
    """List all members belonging to the current tenant with menu permissions."""
    assert auth.tenant is not None
    result = await db.execute(
        select(User, TenantMembership)
        .join(TenantMembership, TenantMembership.user_id == User.id)
        .where(TenantMembership.tenant_id == auth.tenant.id)
    )
    return [
        MemberResponse(
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=m.role,
            allowed_menus=list(m.allowed_menus_json or DEFAULT_ROLE_MENUS.get(m.role, ["*"])),
        )
        for u, m in result.all()
    ]


@router.post("/me/members", response_model=MemberResponse, status_code=status.HTTP_201_CREATED)
async def add_tenant_member(
    body: InviteMemberRequest,
    auth: AuthContext = Depends(require_menu("team")),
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

    menus = body.allowed_menus or DEFAULT_ROLE_MENUS.get(body.role, ["inbox", "customers"])
    membership = TenantMembership(
        tenant_id=auth.tenant.id,
        user_id=user.id,
        role=body.role,
        allowed_menus_json=menus,
    )
    audit = AuditLog(
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        action="tenant.member_added",
        target_type="user",
        target_id=str(user.id),
        details_json={"email": email, "role": body.role, "allowed_menus": menus},
    )
    db.add_all([membership, audit])
    await db.commit()

    return MemberResponse(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=body.role,
        allowed_menus=menus,
    )


@router.patch("/me/members/{user_id}/permissions", response_model=MemberResponse)
async def update_member_permissions(
    user_id: UUID,
    body: UpdateMemberPermissionsRequest,
    auth: AuthContext = Depends(require_menu("team")),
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
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tenant.member_permissions_updated",
            target_type="user",
            target_id=str(user.id),
            details_json={"email": user.email, "role": body.role, "allowed_menus": body.allowed_menus},
        )
    )
    await db.commit()
    return MemberResponse(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=membership.role,
        allowed_menus=list(membership.allowed_menus_json),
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


@router.get("/me/audit-logs")
async def list_tenant_audit_logs(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=300),
    auth: AuthContext = Depends(require_menu("audit")),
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


@router.get("/me/audit-logs")
async def list_tenant_audit_logs(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=300),
    auth: AuthContext = Depends(require_menu("audit")),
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
