import asyncio
import secrets
from typing import Any
from uuid import UUID
from weakref import WeakValueDictionary

from app.database.models import (
    PaymentGatewayConfig,
    PaymentLink,
    WalletAccount,
    WalletLedger,
)
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

_WALLET_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _get_wallet_lock(key: str) -> asyncio.Lock:
    lock = _WALLET_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _WALLET_LOCKS[key] = lock
    return lock


async def get_default_gateway(
    db: AsyncSession, *, scope: str, tenant_id: UUID | None
) -> PaymentGatewayConfig | None:
    """Return the default active gateway for the given scope+tenant (or first active)."""
    conds = [PaymentGatewayConfig.scope == scope, PaymentGatewayConfig.is_active.is_(True)]
    if tenant_id is None:
        conds.append(PaymentGatewayConfig.tenant_id.is_(None))
    else:
        conds.append(PaymentGatewayConfig.tenant_id == tenant_id)

    res = await db.execute(
        select(PaymentGatewayConfig)
        .where(*conds)
        .order_by(PaymentGatewayConfig.is_default.desc(), PaymentGatewayConfig.created_at)
        .limit(1)
    )
    return res.scalar_one_or_none()


async def set_single_default_gateway(
    db: AsyncSession, *, gateway: PaymentGatewayConfig
) -> None:
    """Ensure only ONE gateway is marked default for a (scope, tenant_id)."""
    conds = [PaymentGatewayConfig.scope == gateway.scope]
    if gateway.tenant_id is None:
        conds.append(PaymentGatewayConfig.tenant_id.is_(None))
    else:
        conds.append(PaymentGatewayConfig.tenant_id == gateway.tenant_id)

    await db.execute(update(PaymentGatewayConfig).where(*conds).values(is_default=False))
    gateway.is_default = True
    await db.flush()


async def create_dynamic_payment_link(
    db: AsyncSession,
    *,
    scope: str,
    tenant_id: UUID | None,
    purpose: str,
    entity_type: str,
    entity_id: str,
    amount_minor: int,
    currency: str = "INR",
    description: str = "",
    payer_name: str = "",
    payer_email: str = "",
    payer_phone: str = "",
    default_gateway_id: UUID | None = None,
    created_by: str = "admin",
    metadata_json: dict[str, Any] | None = None,
) -> PaymentLink:
    """Create a dynamic payment link usable by Admin, Driver, Customer, or AI Agent."""
    gw_id = default_gateway_id
    if gw_id is None:
        gw = await get_default_gateway(db, scope=scope, tenant_id=tenant_id)
        gw_id = gw.id if gw else None

    short_code = f"pay_{secrets.token_urlsafe(6).replace('-', '').replace('_', '')[:10]}"
    link = PaymentLink(
        short_code=short_code,
        scope=scope,
        tenant_id=tenant_id,
        purpose=purpose,
        entity_type=entity_type,
        entity_id=entity_id,
        payer_name=payer_name,
        payer_email=payer_email,
        payer_phone=payer_phone,
        amount_minor=amount_minor,
        currency=currency.upper(),
        description=description,
        default_gateway_id=gw_id,
        selected_gateway_id=gw_id,
        status="pending",
        created_by=created_by,
        metadata_json=metadata_json or {},
    )
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return link


async def credit_wallet(
    db: AsyncSession,
    *,
    tenant_id: UUID | None,
    owner_type: str,
    owner_id: str,
    amount_minor: int,
    currency: str,
    purpose: str,
    reference_id: str,
    description: str,
) -> WalletAccount:
    """Atomically & idempotently credit a Tenant, Customer, or Driver wallet & append ledger row."""
    if int(amount_minor) <= 0:
        raise ValueError(f"credit_wallet amount_minor must be positive (got {amount_minor})")

    norm_currency = currency.strip().upper()
    norm_ref = (reference_id or "").strip()
    lock_key = f"{tenant_id}:{owner_type}:{owner_id}:{norm_currency}"

    async with _get_wallet_lock(lock_key):
        conds = [
            WalletAccount.owner_type == owner_type,
            WalletAccount.owner_id == owner_id,
            WalletAccount.currency == norm_currency,
        ]
        if tenant_id is None:
            conds.append(WalletAccount.tenant_id.is_(None))
        else:
            conds.append(WalletAccount.tenant_id == tenant_id)

        res = await db.execute(select(WalletAccount).where(*conds).with_for_update())
        wallet = res.scalar_one_or_none()
        if wallet is None:
            wallet = WalletAccount(
                tenant_id=tenant_id,
                owner_type=owner_type,
                owner_id=owner_id,
                currency=norm_currency,
                balance_minor=0,
            )
            try:
                async with db.begin_nested():
                    db.add(wallet)
                    await db.flush()
            except IntegrityError:
                res = await db.execute(select(WalletAccount).where(*conds).with_for_update())
                wallet = res.scalar_one()

        # Idempotency check: never double-credit for the same non-empty reference_id + purpose
        if norm_ref:
            existing_ledger = (
                await db.execute(
                    select(WalletLedger.id).where(
                        WalletLedger.wallet_id == wallet.id,
                        WalletLedger.entry_type == "credit",
                        WalletLedger.purpose == purpose,
                        WalletLedger.reference_id == norm_ref,
                    )
                )
            ).scalar_one_or_none()
            if existing_ledger is not None:
                await db.refresh(wallet)
                return wallet

        # Atomic SQL increment avoids lost updates under concurrent sessions
        await db.execute(
            update(WalletAccount)
            .where(WalletAccount.id == wallet.id)
            .values(balance_minor=WalletAccount.balance_minor + int(amount_minor))
        )
        db.add(
            WalletLedger(
                wallet_id=wallet.id,
                entry_type="credit",
                amount_minor=int(amount_minor),
                purpose=purpose,
                reference_id=norm_ref,
                description=description,
            )
        )
        await db.flush()
        await db.refresh(wallet)
        return wallet
