from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_permission
from app.core.mailer import send_email
from app.core.security import hash_password
from app.database.models import AuditLog, CustomerProfile, LeadRecord, WalletAccount, WalletLedger
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/customers", tags=["customer-profiles-memory"])


class CreateCustomerRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=255)
    email: str = Field(default="", max_length=255)
    phone: str = Field(default="", max_length=64)
    password: str = Field(default="", max_length=128)
    tags_json: list[str] = Field(default_factory=list)
    audience_role: str = Field(default="customer", max_length=64)
    long_memory_summary: str = Field(default="", max_length=4000)


class UpdateCustomerProfileRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    audience_role: str | None = Field(default=None, max_length=64)
    tags_json: list[str] | None = None
    preferences_json: dict[str, Any] | None = None
    long_memory_summary: str | None = None
    clear_short_memory: bool = False


class SetCustomerPasswordRequest(BaseModel):
    new_password: str = Field(min_length=6, max_length=128)


class AdjustWalletRequest(BaseModel):
    action: str = Field(pattern=r"^(credit|debit)$")
    amount_minor: int = Field(gt=0)
    currency: str = Field(default="INR", max_length=8)
    reason: str = Field(default="Admin adjustment", max_length=500)


async def _get_customer_wallet(
    db: AsyncSession, *, tenant_id: UUID, profile: CustomerProfile, currency: str = "INR"
) -> WalletAccount | None:
    keys = [str(profile.id), profile.external_user_id]
    res = await db.execute(
        select(WalletAccount).where(
            WalletAccount.tenant_id == tenant_id,
            WalletAccount.owner_type == "customer",
            WalletAccount.owner_id.in_(keys),
            WalletAccount.currency == currency.upper(),
        )
    )
    return res.scalars().first()


def _serialize_profile(p: CustomerProfile, wallet: WalletAccount | None = None) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "external_user_id": p.external_user_id,
        "audience_role": p.audience_role,
        "channel": p.channel,
        "display_name": p.display_name,
        "email": p.email,
        "phone": p.phone,
        "has_password": bool(p.password_hash),
        "tags_json": p.tags_json,
        "preferences_json": p.preferences_json,
        "short_memory_json": p.short_memory_json,
        "long_memory_summary": p.long_memory_summary,
        "wallet_balance_minor": wallet.balance_minor if wallet else 0,
        "wallet_currency": wallet.currency if wallet else "INR",
        "last_seen_at": p.last_seen_at.isoformat(),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_customer_profile(
    body: CreateCustomerRequest,
    auth: AuthContext = Depends(require_permission("customers", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Admin manually creates a customer profile (with optional password)."""
    assert auth.tenant is not None
    ext_id = (body.phone or body.email or f"cust_{uuid4().hex[:8]}").strip().lower()
    dup = await db.execute(
        select(CustomerProfile).where(
            CustomerProfile.tenant_id == auth.tenant.id,
            CustomerProfile.external_user_id == ext_id,
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Customer with this phone/email already exists")

    profile = CustomerProfile(
        tenant_id=auth.tenant.id,
        external_user_id=ext_id,
        channel="admin",
        display_name=body.display_name.strip(),
        email=body.email.strip().lower(),
        phone=body.phone.strip(),
        password_hash=hash_password(body.password) if body.password else "",
        audience_role=body.audience_role.strip().lower() or "customer",
        tags_json=body.tags_json,
        long_memory_summary=body.long_memory_summary.strip(),
    )
    db.add(profile)
    await db.commit()
    await db.refresh(profile)
    return _serialize_profile(profile, None)


@router.get("")
async def list_customer_profiles(
    auth: AuthContext = Depends(require_permission("customers", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List all tenant customer profiles with Short-Term, Long-Term memory & Wallet balance."""
    assert auth.tenant is not None
    res = await db.execute(
        select(CustomerProfile)
        .where(CustomerProfile.tenant_id == auth.tenant.id)
        .order_by(desc(CustomerProfile.last_seen_at))
    )
    profiles = res.scalars().all()
    w_res = await db.execute(
        select(WalletAccount).where(
            WalletAccount.tenant_id == auth.tenant.id,
            WalletAccount.owner_type == "customer",
        )
    )
    wallets_by_owner = {w.owner_id: w for w in w_res.scalars().all()}
    out: list[dict[str, Any]] = []
    for p in profiles:
        w = wallets_by_owner.get(p.external_user_id) or wallets_by_owner.get(str(p.id))
        out.append(_serialize_profile(p, w))
    return out


@router.get("/leads")
async def list_tenant_leads(
    auth: AuthContext = Depends(require_permission("customers", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List AI-analyzed leads, appointments, orders, and follow-ups for this tenant."""
    assert auth.tenant is not None
    res = await db.execute(
        select(LeadRecord)
        .where(LeadRecord.tenant_id == auth.tenant.id)
        .order_by(desc(LeadRecord.created_at))
        .limit(100)
    )
    return [
        {
            "id": str(l.id),
            "customer_name": l.customer_name,
            "contact_info": l.contact_info,
            "source_channel": l.source_channel,
            "intent_type": l.intent_type,
            "ai_score": l.ai_score,
            "ai_analysis_summary": l.ai_analysis_summary,
            "budget_or_value": l.budget_or_value,
            "follow_up_at": l.follow_up_at.isoformat() if l.follow_up_at else None,
            "follow_up_channel": l.follow_up_channel,
            "status": l.status,
            "created_at": l.created_at.isoformat(),
        }
        for l in res.scalars().all()
    ]


@router.patch("/leads/{lead_id}")
async def update_tenant_lead(
    lead_id: UUID,
    body: dict[str, Any],
    auth: AuthContext = Depends(require_permission("customers", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Update lead status or AI score."""
    assert auth.tenant is not None
    res = await db.execute(
        select(LeadRecord).where(LeadRecord.id == lead_id, LeadRecord.tenant_id == auth.tenant.id)
    )
    lead = res.scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    if "status" in body:
        lead.status = str(body["status"])
    if "ai_score" in body:
        lead.ai_score = str(body["ai_score"])
    await db.commit()
    return {"id": str(lead.id), "status": lead.status, "ai_score": lead.ai_score}


@router.get("/{profile_id}")
async def get_customer_profile(
    profile_id: UUID,
    auth: AuthContext = Depends(require_permission("customers", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    res = await db.execute(
        select(CustomerProfile).where(
            CustomerProfile.id == profile_id, CustomerProfile.tenant_id == auth.tenant.id
        )
    )
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer profile not found")
    wallet = await _get_customer_wallet(db, tenant_id=auth.tenant.id, profile=p)
    return _serialize_profile(p, wallet)


@router.patch("/{profile_id}")
async def update_customer_profile(
    profile_id: UUID,
    body: UpdateCustomerProfileRequest,
    auth: AuthContext = Depends(require_permission("customers", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Update customer profile attributes, Long-Term memory, or reset Short-Term memory."""
    assert auth.tenant is not None
    res = await db.execute(
        select(CustomerProfile).where(
            CustomerProfile.id == profile_id, CustomerProfile.tenant_id == auth.tenant.id
        )
    )
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer profile not found")

    if body.display_name is not None:
        p.display_name = body.display_name.strip()
    if body.email is not None:
        p.email = body.email.strip()
    if body.phone is not None:
        p.phone = body.phone.strip()
    if body.audience_role is not None:
        p.audience_role = body.audience_role.strip().lower() or "customer"
    if body.tags_json is not None:
        p.tags_json = body.tags_json
    if body.preferences_json is not None:
        p.preferences_json = body.preferences_json
    if body.long_memory_summary is not None:
        p.long_memory_summary = body.long_memory_summary
    if body.clear_short_memory:
        p.short_memory_json = []

    await db.commit()
    await db.refresh(p)
    wallet = await _get_customer_wallet(db, tenant_id=auth.tenant.id, profile=p)
    return _serialize_profile(p, wallet)


@router.post("/{profile_id}/set-password")
async def set_customer_password(
    profile_id: UUID,
    body: SetCustomerPasswordRequest,
    auth: AuthContext = Depends(require_permission("customers", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Admin sets or resets a customer's password."""
    assert auth.tenant is not None
    res = await db.execute(
        select(CustomerProfile).where(
            CustomerProfile.id == profile_id, CustomerProfile.tenant_id == auth.tenant.id
        )
    )
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Customer profile not found")

    p.password_hash = hash_password(body.new_password)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="customer.password_reset",
            target_type="customer_profile",
            target_id=str(p.id),
        )
    )
    await db.commit()
    if p.email:
        send_email(
            to_email=p.email,
            subject="Your account password was updated",
            text_body=f"Hi {p.display_name or 'Customer'}, an administrator updated your account password.",
        )
    return {"id": str(p.id), "password_updated": True}


@router.post("/{profile_id}/wallet/adjust")
async def adjust_customer_wallet(
    profile_id: UUID,
    body: AdjustWalletRequest,
    auth: AuthContext = Depends(require_permission("customers", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Admin adds (credit) or deducts (debit) funds from a customer's wallet."""
    assert auth.tenant is not None
    res = await db.execute(
        select(CustomerProfile).where(
            CustomerProfile.id == profile_id, CustomerProfile.tenant_id == auth.tenant.id
        )
    )
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Customer profile not found")

    wallet = await _get_customer_wallet(
        db, tenant_id=auth.tenant.id, profile=p, currency=body.currency
    )
    if wallet is None:
        wallet = WalletAccount(
            tenant_id=auth.tenant.id,
            owner_type="customer",
            owner_id=p.external_user_id,
            currency=body.currency.upper(),
            balance_minor=0,
        )
        db.add(wallet)
        await db.flush()

    if body.action == "debit":
        if wallet.balance_minor < body.amount_minor:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Insufficient customer wallet balance",
            )
        wallet.balance_minor -= body.amount_minor
    else:
        wallet.balance_minor += body.amount_minor

    db.add(
        WalletLedger(
            wallet_id=wallet.id,
            entry_type=body.action,
            amount_minor=body.amount_minor,
            purpose="admin_adjustment",
            reference_id=str(auth.user.id),
            description=body.reason,
        )
    )
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action=f"customer.wallet_{body.action}",
            target_type="wallet_account",
            target_id=str(wallet.id),
            details_json={"amount_minor": body.amount_minor, "reason": body.reason},
        )
    )
    await db.commit()
    return {
        "customer_id": str(p.id),
        "wallet_id": str(wallet.id),
        "currency": wallet.currency,
        "balance_minor": wallet.balance_minor,
    }


@router.get("/{profile_id}/wallet/ledger")
async def get_customer_wallet_ledger(
    profile_id: UUID,
    auth: AuthContext = Depends(require_permission("customers", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    res = await db.execute(
        select(CustomerProfile).where(
            CustomerProfile.id == profile_id, CustomerProfile.tenant_id == auth.tenant.id
        )
    )
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Customer profile not found")

    wallet = await _get_customer_wallet(db, tenant_id=auth.tenant.id, profile=p)
    if wallet is None:
        return {"balance_minor": 0, "currency": "INR", "entries": []}
    l_res = await db.execute(
        select(WalletLedger)
        .where(WalletLedger.wallet_id == wallet.id)
        .order_by(desc(WalletLedger.created_at))
        .limit(50)
    )
    return {
        "balance_minor": wallet.balance_minor,
        "currency": wallet.currency,
        "entries": [
            {
                "id": str(e.id),
                "entry_type": e.entry_type,
                "amount_minor": e.amount_minor,
                "purpose": e.purpose,
                "description": e.description,
                "created_at": e.created_at.isoformat(),
            }
            for e in l_res.scalars().all()
        ],
    }
