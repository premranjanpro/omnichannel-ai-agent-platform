import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from weakref import WeakValueDictionary

from app.auth.deps import AuthContext, get_current_auth
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import (
    AuditLog,
    PaymentGatewayConfig,
    PaymentLink,
    PaymentTransaction,
    SecretVaultEntry,
    Tenant,
    TenantUsageQuota,
    WalletAccount,
)
from app.database.session import get_db
from app.payments.contracts import PaymentGatewayError
from app.payments.gateways.common import is_mock_credentials
from app.payments.registry import (
    create_gateway_order,
    get_payment_provider,
    get_supported_providers,
    parse_gateway_webhook,
    verify_gateway_signature,
)
from app.payments.service import (
    create_dynamic_payment_link,
    credit_wallet,
    set_single_default_gateway,
)
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(tags=["payments-and-wallets"])
_WEBHOOK_ORDER_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _get_webhook_lock(key: str) -> asyncio.Lock:
    lock = _WEBHOOK_ORDER_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _WEBHOOK_ORDER_LOCKS[key] = lock
    return lock


class AddGatewayRequest(BaseModel):
    scope: str | None = Field(default=None, pattern=r"^(platform|tenant)$")
    provider: str = Field(min_length=2, max_length=32)
    display_name: str = Field(min_length=2, max_length=120)
    mode: str = Field(default="test", pattern=r"^(test|live)$")
    is_default: bool = False
    credentials: dict[str, Any] = Field(default_factory=dict)

    @field_validator("provider")
    @classmethod
    def _validate_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        supported = get_supported_providers()
        if normalized not in supported:
            raise ValueError(f"Unsupported payment provider '{value}'. Supported: {', '.join(supported)}")
        return normalized


class UpdateGatewayModeRequest(BaseModel):
    mode: str | None = Field(default=None, pattern=r"^(test|live)$")
    is_active: bool | None = None


class CreatePaymentLinkRequest(BaseModel):
    scope: str | None = Field(default=None, pattern=r"^(platform|tenant)$")
    purpose: str = Field(
        default="custom",
        pattern=r"^(wallet_recharge|booking|driver|subscription|custom)$",
    )
    entity_type: str = Field(default="customer", pattern=r"^(customer|driver|tenant|booking|guest)$")
    entity_id: str = Field(default="", max_length=255)
    payer_name: str = Field(default="", max_length=255)
    payer_email: str = Field(default="", max_length=255)
    payer_phone: str = Field(default="", max_length=64)
    amount_minor: int = Field(gt=0)
    currency: str = Field(default="INR", max_length=8)
    description: str = Field(default="", max_length=500)
    default_gateway_id: UUID | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class CheckoutPayRequest(BaseModel):
    gateway_config_id: UUID | None = None


def _resolve_scope(auth: AuthContext, requested_scope: str | None) -> tuple[str, UUID | None]:
    if requested_scope == "platform" or (auth.user.is_superadmin and auth.tenant is None):
        if not auth.user.is_superadmin:
            raise HTTPException(status_code=403, detail="Superadmin required for platform scope")
        return "platform", None
    if auth.tenant is None:
        raise HTTPException(status_code=403, detail="Tenant context required")
    if not auth.user.is_superadmin and auth.role != "owner":
        allowed = auth.allowed_menus or []
        if "*" not in allowed and "payments" not in allowed:
            raise HTTPException(status_code=403, detail="Missing menu permission: payments")
    return "tenant", auth.tenant.id


@router.get("/api/v1/payments/providers")
async def list_supported_providers() -> list[str]:
    return get_supported_providers()


@router.post("/api/v1/payments/gateways", status_code=status.HTTP_201_CREATED)
async def add_payment_gateway(
    body: AddGatewayRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Configure a payment gateway (Test or Live) for Platform (Superadmin) or Tenant."""
    scope, tenant_id = _resolve_scope(auth, body.scope)

    vault = SecretVaultEntry(
        tenant_id=tenant_id,
        scope="payment_gateway",
        name=f"{scope}-{body.provider}-{body.mode}",
        encrypted_blob=encrypt_secret_dict(body.credentials),
    )
    db.add(vault)
    await db.flush()

    gw = PaymentGatewayConfig(
        scope=scope,
        tenant_id=tenant_id,
        provider=body.provider,
        display_name=body.display_name.strip(),
        mode=body.mode,
        is_default=False,
        is_active=True,
        vault_entry_id=vault.id,
    )
    db.add(gw)
    await db.flush()

    if body.is_default:
        await set_single_default_gateway(db, gateway=gw)
    else:
        # Auto-set default if it's the first gateway in this scope+tenant
        conds = [PaymentGatewayConfig.scope == scope]
        conds.append(PaymentGatewayConfig.tenant_id.is_(None) if tenant_id is None else PaymentGatewayConfig.tenant_id == tenant_id)
        existing = (await db.execute(select(PaymentGatewayConfig).where(*conds))).scalars().all()
        if len(existing) == 1:
            gw.is_default = True

    await db.commit()
    await db.refresh(gw)
    return {
        "id": str(gw.id),
        "scope": gw.scope,
        "provider": gw.provider,
        "display_name": gw.display_name,
        "mode": gw.mode,
        "is_default": gw.is_default,
        "is_active": gw.is_active,
    }


@router.get("/api/v1/payments/gateways")
async def list_payment_gateways(
    scope: str | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    resolved_scope, tenant_id = _resolve_scope(auth, scope)
    conds = [PaymentGatewayConfig.scope == resolved_scope]
    conds.append(PaymentGatewayConfig.tenant_id.is_(None) if tenant_id is None else PaymentGatewayConfig.tenant_id == tenant_id)
    res = await db.execute(
        select(PaymentGatewayConfig)
        .where(*conds)
        .order_by(PaymentGatewayConfig.is_default.desc(), desc(PaymentGatewayConfig.created_at))
    )
    return [
        {
            "id": str(g.id),
            "scope": g.scope,
            "provider": g.provider,
            "display_name": g.display_name,
            "mode": g.mode,
            "is_default": g.is_default,
            "is_active": g.is_active,
        }
        for g in res.scalars().all()
    ]


@router.patch("/api/v1/payments/gateways/{gateway_id}/set-default")
async def set_default_payment_gateway(
    gateway_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    gw = await db.get(PaymentGatewayConfig, gateway_id)
    if gw is None:
        raise HTTPException(status_code=404, detail="Gateway not found")
    if gw.scope == "platform" and not auth.user.is_superadmin:
        raise HTTPException(status_code=403, detail="Forbidden")
    if gw.scope == "tenant" and (auth.tenant is None or gw.tenant_id != auth.tenant.id):
        raise HTTPException(status_code=404, detail="Gateway not found")

    await set_single_default_gateway(db, gateway=gw)
    await db.commit()
    return {"id": str(gw.id), "is_default": True, "provider": gw.provider}


@router.patch("/api/v1/payments/gateways/{gateway_id}/mode")
async def update_gateway_mode(
    gateway_id: UUID,
    body: UpdateGatewayModeRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    gw = await db.get(PaymentGatewayConfig, gateway_id)
    if gw is None:
        raise HTTPException(status_code=404, detail="Gateway not found")
    if gw.scope == "platform" and not auth.user.is_superadmin:
        raise HTTPException(status_code=403, detail="Forbidden")
    if gw.scope == "tenant" and (auth.tenant is None or gw.tenant_id != auth.tenant.id):
        raise HTTPException(status_code=404, detail="Gateway not found")

    if body.mode is not None:
        gw.mode = body.mode
    if body.is_active is not None:
        gw.is_active = body.is_active
    await db.commit()
    return {"id": str(gw.id), "mode": gw.mode, "is_active": gw.is_active}


@router.post("/api/v1/payments/gateways/{gateway_id}/verify")
async def verify_payment_gateway_health(
    gateway_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Verify configured payment gateway credentials against the provider adapter before going live."""
    gw = await db.get(PaymentGatewayConfig, gateway_id)
    if gw is None:
        raise HTTPException(status_code=404, detail="Gateway not found")
    if gw.scope == "platform" and not auth.user.is_superadmin:
        raise HTTPException(status_code=403, detail="Forbidden")
    if gw.scope == "tenant" and (auth.tenant is None or gw.tenant_id != auth.tenant.id):
        raise HTTPException(status_code=404, detail="Gateway not found")

    vault = await db.get(SecretVaultEntry, gw.vault_entry_id)
    creds = decrypt_secret_dict(vault.encrypted_blob) if vault else {}

    if is_mock_credentials(creds):
        return {
            "id": str(gw.id),
            "provider": gw.provider,
            "mode": gw.mode,
            "healthy": True,
            "is_mock": True,
            "status": "mock_ok",
            "message": "Mock/demo credentials verified for local simulation",
        }

    adapter = get_payment_provider(gw.provider)
    if adapter is None:
        return {
            "id": str(gw.id),
            "provider": gw.provider,
            "mode": gw.mode,
            "healthy": False,
            "is_mock": False,
            "status": "unsupported_provider",
            "message": f"Provider '{gw.provider}' is not registered",
        }

    healthy = True
    health_status = "ok"
    message = "Gateway credentials authenticated"
    try:
        adapter.fetch_transaction(
            "healthcheck_probe_000",
            mode=gw.mode,
            credentials=creds,
        )
    except PaymentGatewayError as exc:
        err_msg = str(exc)
        # A 404 "not found" response on the probe ID proves auth succeeded; 401/403/missing key means invalid creds.
        if "(404)" in err_msg or "not found" in err_msg.lower():
            healthy = True
            health_status = "ok"
            message = "Gateway credentials authenticated"
        else:
            healthy = False
            health_status = "auth_failed"
            message = err_msg
    except Exception as exc:
        healthy = False
        health_status = "unreachable"
        message = str(exc)

    db.add(
        AuditLog(
            tenant_id=gw.tenant_id,
            actor_user_id=auth.user.id,
            action="payment_gateway.verified",
            target_type="payment_gateway",
            target_id=str(gw.id),
            details_json={"provider": gw.provider, "healthy": healthy, "status": health_status},
        )
    )
    await db.commit()
    return {
        "id": str(gw.id),
        "provider": gw.provider,
        "mode": gw.mode,
        "healthy": healthy,
        "is_mock": False,
        "status": health_status,
        "message": message,
    }


@router.post("/api/v1/payments/links", status_code=status.HTTP_201_CREATED)
async def create_payment_link_endpoint(
    body: CreatePaymentLinkRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a dynamic payment link (wallet recharge, booking, driver, subscription, custom)."""
    scope, tenant_id = _resolve_scope(auth, body.scope)
    link = await create_dynamic_payment_link(
        db,
        scope=scope,
        tenant_id=tenant_id,
        purpose=body.purpose,
        entity_type=body.entity_type,
        entity_id=body.entity_id or (str(tenant_id) if tenant_id else "platform_guest"),
        amount_minor=body.amount_minor,
        currency=body.currency,
        description=body.description,
        payer_name=body.payer_name,
        payer_email=body.payer_email,
        payer_phone=body.payer_phone,
        default_gateway_id=body.default_gateway_id,
        created_by="superadmin" if scope == "platform" else "tenant_admin",
        metadata_json=body.metadata_json,
    )
    return {
        "id": str(link.id),
        "short_code": link.short_code,
        "checkout_url": f"/pay/{link.short_code}",
        "scope": link.scope,
        "purpose": link.purpose,
        "amount_minor": link.amount_minor,
        "currency": link.currency,
        "status": link.status,
        "default_gateway_id": str(link.default_gateway_id) if link.default_gateway_id else None,
    }


@router.get("/api/v1/payments/links")
async def list_payment_links(
    scope: str | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    resolved_scope, tenant_id = _resolve_scope(auth, scope)
    conds = [PaymentLink.scope == resolved_scope]
    conds.append(PaymentLink.tenant_id.is_(None) if tenant_id is None else PaymentLink.tenant_id == tenant_id)
    res = await db.execute(select(PaymentLink).where(*conds).order_by(desc(PaymentLink.created_at)))
    return [
        {
            "id": str(l.id),
            "short_code": l.short_code,
            "checkout_url": f"/pay/{l.short_code}",
            "purpose": l.purpose,
            "entity_type": l.entity_type,
            "entity_id": l.entity_id,
            "payer_name": l.payer_name,
            "amount_minor": l.amount_minor,
            "currency": l.currency,
            "status": l.status,
            "created_by": l.created_by,
        }
        for l in res.scalars().all()
    ]


@router.get("/api/v1/payments/checkout/{short_code}")
async def get_public_checkout(
    short_code: str, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Public checkout endpoint showing default gateway AND all active gateways so user can switch."""
    res = await db.execute(select(PaymentLink).where(PaymentLink.short_code == short_code))
    link = res.scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Payment link not found")

    conds = [PaymentGatewayConfig.scope == link.scope, PaymentGatewayConfig.is_active.is_(True)]
    conds.append(
        PaymentGatewayConfig.tenant_id.is_(None)
        if link.tenant_id is None
        else PaymentGatewayConfig.tenant_id == link.tenant_id
    )
    gws = (
        await db.execute(
            select(PaymentGatewayConfig)
            .where(*conds)
            .order_by(PaymentGatewayConfig.is_default.desc(), PaymentGatewayConfig.created_at)
        )
    ).scalars().all()

    return {
        "short_code": link.short_code,
        "scope": link.scope,
        "purpose": link.purpose,
        "description": link.description,
        "payer_name": link.payer_name,
        "amount_minor": link.amount_minor,
        "currency": link.currency,
        "status": link.status,
        "default_gateway_id": str(link.default_gateway_id) if link.default_gateway_id else None,
        "available_gateways": [
            {
                "id": str(g.id),
                "provider": g.provider,
                "display_name": g.display_name,
                "mode": g.mode,
                "is_default": g.is_default,
            }
            for g in gws
        ],
    }


@router.post("/api/v1/payments/checkout/{short_code}/pay")
async def initiate_checkout_payment(
    short_code: str,
    body: CheckoutPayRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """User pays using default gateway OR switches to any active gateway for that tenant/platform."""
    res = await db.execute(select(PaymentLink).where(PaymentLink.short_code == short_code))
    link = res.scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Payment link not found")
    if link.status == "paid":
        raise HTTPException(status_code=409, detail="Payment link already paid")

    from app.commerce.quotation_service import ensure_payment_link_approved

    try:
        await ensure_payment_link_approved(db, link=link)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    gw_id = body.gateway_config_id or link.default_gateway_id
    if gw_id is None:
        raise HTTPException(status_code=400, detail="No active payment gateway configured")

    gw = await db.get(PaymentGatewayConfig, gw_id)
    if gw is None or not gw.is_active or gw.scope != link.scope or gw.tenant_id != link.tenant_id:
        raise HTTPException(status_code=404, detail="Selected gateway unavailable for this checkout")

    link.selected_gateway_id = gw.id
    vault = await db.get(SecretVaultEntry, gw.vault_entry_id)
    creds = decrypt_secret_dict(vault.encrypted_blob) if vault else {}

    try:
        order_info = create_gateway_order(
            provider=gw.provider,
            mode=gw.mode,
            amount_minor=link.amount_minor,
            currency=link.currency,
            short_code=link.short_code,
            credentials=creds,
            description=link.description,
            payer_name=link.payer_name,
            payer_email=link.payer_email,
            payer_phone=link.payer_phone,
        )
    except PaymentGatewayError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Payment gateway '{gw.provider}' failed: {exc}",
        ) from exc
    tx = PaymentTransaction(
        payment_link_id=link.id,
        gateway_config_id=gw.id,
        provider=gw.provider,
        mode=gw.mode,
        provider_order_id=order_info["provider_order_id"],
        amount_minor=link.amount_minor,
        currency=link.currency,
        status="created",
    )
    db.add(tx)
    await db.commit()
    await db.refresh(tx)
    return {
        "transaction_id": str(tx.id),
        "short_code": link.short_code,
        **order_info,
    }


@router.post("/webhooks/payments/{provider}/{gateway_config_id}")
async def receive_payment_webhook(
    provider: str,
    gateway_config_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Verify gateway webhook signature, settle transaction idempotently & credit wallet/plan."""
    raw_body = await request.body()
    gw = await db.get(PaymentGatewayConfig, gateway_config_id)
    if gw is None or gw.provider != provider:
        raise HTTPException(status_code=404, detail="Gateway config not found")

    vault = await db.get(SecretVaultEntry, gw.vault_entry_id)
    creds = decrypt_secret_dict(vault.encrypted_blob) if vault else {}
    webhook_secret = str(creds.get("webhook_secret") or creds.get("api_secret") or "")
    sig_header = (
        request.headers.get("X-Razorpay-Signature")
        or request.headers.get("Stripe-Signature")
        or request.headers.get("X-Webhook-Signature")
        or ""
    )
    if not verify_gateway_signature(
        provider=provider,
        raw_body=raw_body,
        signature_header=sig_header,
        webhook_secret=webhook_secret,
    ):
        raise HTTPException(status_code=401, detail="Invalid payment webhook signature")

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON webhook payload") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook payload must be a JSON object")

    try:
        parsed = parse_gateway_webhook(provider=provider, payload=payload)
    except PaymentGatewayError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    provider_order_id = parsed.provider_order_id
    provider_payment_id = parsed.provider_payment_id
    if not provider_order_id or not provider_payment_id:
        raise HTTPException(status_code=400, detail="Missing provider_order_id or provider_payment_id")

    lock = _get_webhook_lock(f"{gw.id}:{provider_order_id}")
    async with lock:
        tx_res = await db.execute(
            select(PaymentTransaction)
            .where(
                PaymentTransaction.provider_order_id == provider_order_id,
                PaymentTransaction.gateway_config_id == gw.id,
                PaymentTransaction.provider == provider,
            )
            .with_for_update()
        )
        tx = tx_res.scalar_one_or_none()
        if tx is None:
            raise HTTPException(status_code=404, detail="Transaction order not found")

        # Idempotency check (both by provider_payment_id and transaction status)
        dup_res = await db.execute(
            select(PaymentTransaction).where(PaymentTransaction.provider_payment_id == provider_payment_id)
        )
        dup_tx = dup_res.scalar_one_or_none()
        if dup_tx is not None:
            if dup_tx.id != tx.id:
                raise HTTPException(status_code=409, detail="Payment ID already associated with another transaction")
            if dup_tx.status == "paid":
                return {"status": "already_processed", "provider_payment_id": provider_payment_id}
        if tx.status == "paid":
            return {"status": "already_processed", "provider_payment_id": tx.provider_payment_id or provider_payment_id}

        # 1 & 2. Validate provider-specific event type and successful/captured payment status
        if not parsed.is_success:
            if tx.status != "paid" and parsed.payment_status in {
                "failed",
                "cancelled",
                "canceled",
                "expired",
                "aborted",
                "declined",
                "payment_error",
            }:
                await db.execute(
                    update(PaymentTransaction)
                    .where(PaymentTransaction.id == tx.id, PaymentTransaction.status != "paid")
                    .values(status="failed", raw_webhook_json=payload)
                )
                link_for_audit = await db.get(PaymentLink, tx.payment_link_id)
                db.add(
                    AuditLog(
                        tenant_id=link_for_audit.tenant_id if link_for_audit else gw.tenant_id,
                        action="payment.failed",
                        target_type="payment_transaction",
                        target_id=str(tx.id),
                        details_json={
                            "provider": provider,
                            "event_type": parsed.event_type,
                            "payment_status": parsed.payment_status,
                            "failure_reason": parsed.failure_reason,
                        },
                    )
                )
                await db.commit()
            return {
                "status": "payment_not_captured",
                "event_type": parsed.event_type,
                "payment_status": parsed.payment_status,
                "provider_payment_id": provider_payment_id,
            }

        # 3 & 4. Verify paid amount and currency match the expected transaction
        if parsed.amount_minor is None or int(parsed.amount_minor) != int(tx.amount_minor):
            raise HTTPException(
                status_code=422,
                detail=f"Payment amount mismatch: expected {tx.amount_minor}, got {parsed.amount_minor}",
            )
        if not parsed.currency or parsed.currency.upper() != tx.currency.upper():
            raise HTTPException(
                status_code=422,
                detail=f"Payment currency mismatch: expected {tx.currency}, got {parsed.currency}",
            )

        # 5. Verify link & order association (and enforce quotation approval gate)
        link = await db.get(PaymentLink, tx.payment_link_id)
        if link is None:
            raise HTTPException(status_code=404, detail="Associated payment link not found")
        if int(link.amount_minor) != int(tx.amount_minor) or link.currency.upper() != tx.currency.upper():
            raise HTTPException(status_code=422, detail="Payment link amount/currency mismatch with transaction")

        from app.commerce.quotation_service import ensure_payment_link_approved

        try:
            await ensure_payment_link_approved(db, link=link)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        # 6. Atomically claim transaction as paid (transactionally idempotent under concurrent deliveries)
        claim_res = await db.execute(
            update(PaymentTransaction)
            .where(
                PaymentTransaction.id == tx.id,
                PaymentTransaction.status != "paid",
            )
            .values(
                provider_payment_id=provider_payment_id,
                status="paid",
                raw_webhook_json=payload,
                paid_at=datetime.now(UTC),
            )
        )
        if claim_res.rowcount == 0:
            return {"status": "already_processed", "provider_payment_id": provider_payment_id}
        await db.refresh(tx)

        # 7. Atomically mark link paid and settle quotation/wallet/subscription/offer
        link_claim = await db.execute(
            update(PaymentLink)
            .where(PaymentLink.id == link.id, PaymentLink.status != "paid")
            .values(status="paid")
        )
        if link_claim.rowcount == 0:
            await db.rollback()
            return {"status": "already_processed", "provider_payment_id": provider_payment_id}
        await db.refresh(link)

        if link.purpose == "wallet_recharge":
            await credit_wallet(
                db,
                tenant_id=link.tenant_id,
                owner_type=link.entity_type,
                owner_id=link.entity_id,
                amount_minor=link.amount_minor,
                currency=link.currency,
                purpose="wallet_recharge",
                reference_id=provider_payment_id,
                description=link.description or f"Wallet recharge via {provider}",
            )
        elif link.purpose == "subscription" and link.entity_type == "tenant" and link.entity_id:
            t_uuid = UUID(link.entity_id)
            tenant = await db.get(Tenant, t_uuid)
            plan = str((link.metadata_json or {}).get("plan") or "pro")
            if tenant is not None:
                tenant.plan = plan
            q_res = await db.execute(select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == t_uuid))
            quota = q_res.scalar_one_or_none()
            if quota is None:
                db.add(
                    TenantUsageQuota(
                        tenant_id=t_uuid,
                        plan=plan,
                        monthly_token_limit=1_000_000 if plan == "enterprise" else 500_000,
                        voice_minutes_limit=1000 if plan == "enterprise" else 300,
                        api_rpm_limit=600 if plan == "enterprise" else 240,
                    )
                )
            else:
                quota.plan = plan
                quota.monthly_token_limit = 1_000_000 if plan == "enterprise" else 500_000
        elif link.purpose == "broadcast_offer_claim":
            from app.growth.service import settle_broadcast_offer_payment

            await settle_broadcast_offer_payment(db, link=link, tx=tx)
        else:
            from app.commerce.quotation_service import settle_commerce_payment_for_link

            await settle_commerce_payment_for_link(db, link=link, tx=tx)

        db.add(
            AuditLog(
                tenant_id=link.tenant_id,
                action="payment.settled",
                target_type="payment_link",
                target_id=str(link.id),
                details_json={"provider": provider, "amount_minor": link.amount_minor, "purpose": link.purpose},
            )
        )

        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            return {"status": "already_processed", "provider_payment_id": provider_payment_id}
        return {"status": "settled", "provider_payment_id": provider_payment_id}


@router.get("/api/v1/payments/wallets")
async def list_wallets(
    scope: str | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    resolved_scope, tenant_id = _resolve_scope(auth, scope)
    conds = []
    if resolved_scope == "platform":
        conds.append(WalletAccount.tenant_id.is_(None))
    else:
        conds.append(WalletAccount.tenant_id == tenant_id)
    res = await db.execute(select(WalletAccount).where(*conds).order_by(desc(WalletAccount.updated_at)))
    return [
        {
            "id": str(w.id),
            "owner_type": w.owner_type,
            "owner_id": w.owner_id,
            "currency": w.currency,
            "balance_minor": w.balance_minor,
        }
        for w in res.scalars().all()
    ]


@router.get("/api/v1/payments/transactions")
async def list_transactions(
    scope: str | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    resolved_scope, tenant_id = _resolve_scope(auth, scope)
    conds = [PaymentLink.scope == resolved_scope]
    conds.append(PaymentLink.tenant_id.is_(None) if tenant_id is None else PaymentLink.tenant_id == tenant_id)
    res = await db.execute(
        select(PaymentTransaction, PaymentLink)
        .join(PaymentLink, PaymentLink.id == PaymentTransaction.payment_link_id)
        .where(*conds)
        .order_by(desc(PaymentTransaction.created_at))
    )
    return [
        {
            "id": str(tx.id),
            "short_code": link.short_code,
            "purpose": link.purpose,
            "provider": tx.provider,
            "mode": tx.mode,
            "amount_minor": tx.amount_minor,
            "currency": tx.currency,
            "status": tx.status,
            "provider_order_id": tx.provider_order_id,
            "provider_payment_id": tx.provider_payment_id,
        }
        for tx, link in res.all()
    ]
