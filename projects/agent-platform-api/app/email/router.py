"""Per-tenant multi-sender Business Email configuration, default-active enforcement, test send, and delivery logs."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.auth.deps import AuthContext, require_permission
from app.core.rbac import record_audit_event
from app.core.vault import encrypt_secret_dict
from app.database.models import EmailDeliveryLog, SecretVaultEntry, TenantEmailConfig
from app.database.session import get_db
from app.email.dispatcher import dispatch_tenant_email
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/tenants/me/email-configs", tags=["tenant-email"])

ALLOWED_EMAIL_PROVIDERS = {
    "custom_smtp",
    "resend",
    "sendgrid",
    "gmail_oauth",
    "mailpit",
    "mock",
}


class EmailConfigCreateRequest(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    provider: str = Field(default="custom_smtp", max_length=32)
    from_name: str = Field(default="", max_length=120)
    from_email: str = Field(default="", max_length=255)
    reply_to_email: str = Field(default="", max_length=255)
    smtp_host: str = Field(default="", max_length=255)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = Field(default="", max_length=255)
    use_tls: bool = True
    secret: str = Field(default="", description="SMTP password, Resend/SendGrid API key, or Gmail OAuth token")
    admin_alert_emails: list[str] = Field(default_factory=list)
    is_active: bool = True
    is_default: bool = False


class EmailConfigUpdateRequest(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=120)
    from_name: str | None = Field(default=None, max_length=120)
    from_email: str | None = Field(default=None, max_length=255)
    reply_to_email: str | None = Field(default=None, max_length=255)
    smtp_host: str | None = Field(default=None, max_length=255)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_username: str | None = Field(default=None, max_length=255)
    use_tls: bool | None = None
    secret: str | None = None
    admin_alert_emails: list[str] | None = None
    is_active: bool | None = None
    is_default: bool | None = None


class EmailTestRequest(BaseModel):
    to_email: str = Field(default="", max_length=255)


def _to_out(cfg: TenantEmailConfig) -> dict[str, Any]:
    return {
        "id": str(cfg.id),
        "label": cfg.label,
        "provider": cfg.provider,
        "from_name": cfg.from_name,
        "from_email": cfg.from_email,
        "reply_to_email": cfg.reply_to_email,
        "smtp_host": cfg.smtp_host,
        "smtp_port": cfg.smtp_port,
        "smtp_username": cfg.smtp_username,
        "use_tls": cfg.use_tls,
        "has_secret": cfg.vault_entry_id is not None,
        "admin_alert_emails": cfg.admin_alert_emails_json or [],
        "is_active": cfg.is_active,
        "is_default": cfg.is_default,
        "verification_status": cfg.verification_status,
        "last_error": cfg.last_error,
        "last_tested_at": cfg.last_tested_at.isoformat() if cfg.last_tested_at else None,
        "created_at": cfg.created_at.isoformat(),
    }


def _clean_alert_emails(raw: list[str]) -> list[str]:
    return [e.strip() for e in raw if e and "@" in e.strip()][:10]


async def _upsert_email_vault(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    cfg: TenantEmailConfig,
    secret_raw: str,
) -> None:
    if not secret_raw.strip():
        return
    blob_dict = {"username": cfg.smtp_username}
    if cfg.provider in {"resend", "sendgrid"}:
        blob_dict["api_key"] = secret_raw.strip()
    elif cfg.provider == "gmail_oauth":
        blob_dict["access_token"] = secret_raw.strip()
    else:
        blob_dict["password"] = secret_raw
    encrypted = encrypt_secret_dict(blob_dict)
    if cfg.vault_entry_id is not None:
        ve = await db.get(SecretVaultEntry, cfg.vault_entry_id)
        if ve is not None:
            ve.encrypted_blob = encrypted
            return
    ve = SecretVaultEntry(
        tenant_id=tenant_id,
        scope="email",
        name=f"email_{uuid4().hex[:12]}",
        encrypted_blob=encrypted,
    )
    db.add(ve)
    await db.flush()
    cfg.vault_entry_id = ve.id


@router.get("")
async def list_tenant_email_configs(
    auth: AuthContext = Depends(require_permission("settings", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List all configured Business Email senders and whether an active default exists."""
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(TenantEmailConfig)
            .where(TenantEmailConfig.tenant_id == auth.tenant.id)
            .order_by(TenantEmailConfig.is_default.desc(), TenantEmailConfig.created_at.desc())
        )
    ).scalars().all()
    has_active_default = any(r.is_default and r.is_active for r in rows)
    return {
        "has_active_default": has_active_default,
        "setup_required": not has_active_default,
        "configs": [_to_out(r) for r in rows],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_tenant_email_config(
    body: EmailConfigCreateRequest,
    auth: AuthContext = Depends(require_permission("settings", "write")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Add a Business Email sender (SMTP, Resend, SendGrid, Gmail, Mailpit). Enforces single active default."""
    assert auth.tenant is not None
    prov = body.provider.strip().lower()
    if prov not in ALLOWED_EMAIL_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported provider '{prov}'. Allowed: {sorted(ALLOWED_EMAIL_PROVIDERS)}",
        )
    if prov == "custom_smtp" and not body.smtp_host.strip():
        raise HTTPException(status_code=400, detail="smtp_host is required for custom_smtp")
    if prov in {"resend", "sendgrid"} and not body.from_email.strip():
        raise HTTPException(status_code=400, detail="from_email is required for API email providers")
    if body.is_default and not body.is_active:
        raise HTTPException(
            status_code=400,
            detail="Default email sender must be active (is_active=True).",
        )

    existing_rows = (
        await db.execute(
            select(TenantEmailConfig).where(TenantEmailConfig.tenant_id == auth.tenant.id)
        )
    ).scalars().all()
    has_active_default_already = any(r.is_default and r.is_active for r in existing_rows)

    make_default = bool(body.is_default) or (body.is_active and not has_active_default_already)
    if make_default:
        await db.execute(
            update(TenantEmailConfig)
            .where(TenantEmailConfig.tenant_id == auth.tenant.id)
            .values(is_default=False)
        )

    cfg = TenantEmailConfig(
        tenant_id=auth.tenant.id,
        label=body.label.strip(),
        provider=prov,
        from_name=body.from_name.strip() or auth.tenant.name,
        from_email=body.from_email.strip() or body.smtp_username.strip(),
        reply_to_email=body.reply_to_email.strip() or body.from_email.strip(),
        smtp_host=body.smtp_host.strip() or ("mailpit" if prov == "mailpit" else ""),
        smtp_port=1025 if prov == "mailpit" and body.smtp_port == 587 else body.smtp_port,
        smtp_username=body.smtp_username.strip(),
        use_tls=False if prov == "mailpit" else body.use_tls,
        admin_alert_emails_json=_clean_alert_emails(body.admin_alert_emails),
        is_active=body.is_active,
        is_default=make_default,
        verification_status="unverified",
    )
    db.add(cfg)
    await db.flush()
    await _upsert_email_vault(db, tenant_id=auth.tenant.id, cfg=cfg, secret_raw=body.secret)

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        action="tenant.email_config.created",
        target_type="tenant_email_config",
        target_id=str(cfg.id),
        details={"provider": cfg.provider, "from_email": cfg.from_email, "is_default": cfg.is_default},
    )
    await db.commit()
    await db.refresh(cfg)
    return _to_out(cfg)


@router.patch("/{config_id}")
async def update_tenant_email_config(
    config_id: UUID,
    body: EmailConfigUpdateRequest,
    auth: AuthContext = Depends(require_permission("settings", "write")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Update sender settings, rotate secret, deactivate non-default senders, or switch default."""
    assert auth.tenant is not None
    cfg = await db.get(TenantEmailConfig, config_id)
    if cfg is None or cfg.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=404, detail="Email configuration not found")

    next_active = cfg.is_active if body.is_active is None else body.is_active
    next_default = cfg.is_default if body.is_default is None else body.is_default

    if next_default and not next_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Default email sender must stay active. Promote another active sender as default before deactivating this one.",
        )

    if body.is_default is True and not cfg.is_default:
        await db.execute(
            update(TenantEmailConfig)
            .where(TenantEmailConfig.tenant_id == auth.tenant.id, TenantEmailConfig.id != cfg.id)
            .values(is_default=False)
        )

    for attr in ("label", "from_name", "from_email", "reply_to_email", "smtp_host", "smtp_username"):
        val = getattr(body, attr)
        if val is not None:
            setattr(cfg, attr, val.strip())
    if body.smtp_port is not None:
        cfg.smtp_port = body.smtp_port
    if body.use_tls is not None:
        cfg.use_tls = body.use_tls
    if body.admin_alert_emails is not None:
        cfg.admin_alert_emails_json = _clean_alert_emails(body.admin_alert_emails)

    cfg.is_active = next_active
    cfg.is_default = next_default

    if body.secret:
        await _upsert_email_vault(db, tenant_id=auth.tenant.id, cfg=cfg, secret_raw=body.secret)

    await db.commit()
    await db.refresh(cfg)
    return _to_out(cfg)


@router.post("/{config_id}/set-default")
async def set_default_tenant_email_config(
    config_id: UUID,
    auth: AuthContext = Depends(require_permission("settings", "write")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Promote this email sender to be the single active default for the tenant."""
    assert auth.tenant is not None
    cfg = await db.get(TenantEmailConfig, config_id)
    if cfg is None or cfg.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=404, detail="Email configuration not found")

    await db.execute(
        update(TenantEmailConfig)
        .where(TenantEmailConfig.tenant_id == auth.tenant.id)
        .values(is_default=False)
    )
    cfg.is_active = True
    cfg.is_default = True
    await db.commit()
    await db.refresh(cfg)
    return _to_out(cfg)


@router.delete("/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tenant_email_config(
    config_id: UUID,
    auth: AuthContext = Depends(require_permission("settings", "write")),
    db: AsyncSession = Depends(get_db),
) -> None:
    assert auth.tenant is not None
    cfg = await db.get(TenantEmailConfig, config_id)
    if cfg is None or cfg.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=404, detail="Email configuration not found")

    vault_id = cfg.vault_entry_id
    await db.delete(cfg)
    if vault_id is not None:
        ve = await db.get(SecretVaultEntry, vault_id)
        if ve is not None and ve.tenant_id == auth.tenant.id:
            await db.delete(ve)
    await db.commit()


@router.post("/{config_id}/test")
async def test_tenant_email_config(
    config_id: UUID,
    body: EmailTestRequest,
    auth: AuthContext = Depends(require_permission("settings", "write")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Send a live test email through this specific configuration and update verification status."""
    assert auth.tenant is not None
    cfg = await db.get(TenantEmailConfig, config_id)
    if cfg is None or cfg.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=404, detail="Email configuration not found")

    target_email = (body.to_email or auth.user.email or "").strip()
    res = await dispatch_tenant_email(
        db,
        tenant_id=auth.tenant.id,
        to_email=target_email,
        subject=f"[{auth.tenant.name}] Business Email Test",
        text_body=f"Your Business Email sender '{cfg.label}' ({cfg.provider}) is connected and working cleanly.",
        html_body=f"<p>Your Business Email sender <strong>{cfg.label}</strong> (<code>{cfg.provider}</code>) is working cleanly.</p>",
        event_type="email.test",
        recipient_role="admin",
        config_override=cfg,
    )
    cfg.last_tested_at = datetime.now(UTC)
    if res.get("sent"):
        cfg.verification_status = "verified"
        cfg.last_error = ""
    else:
        cfg.verification_status = "failed"
        cfg.last_error = str(res.get("error") or res.get("message") or "Send failed")
    await db.commit()
    await db.refresh(cfg)
    return {"test_result": res, "config": _to_out(cfg)}


@router.get("/logs")
async def list_tenant_email_logs(
    limit: int = Query(default=30, ge=1, le=100),
    auth: AuthContext = Depends(require_permission("settings", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List recent audited tenant email delivery records."""
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(EmailDeliveryLog)
            .where(EmailDeliveryLog.tenant_id == auth.tenant.id)
            .order_by(desc(EmailDeliveryLog.created_at))
            .limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(r.id),
            "event_type": r.event_type,
            "recipient_email": r.recipient_email,
            "recipient_role": r.recipient_role,
            "subject": r.subject,
            "provider_used": r.provider_used,
            "status": r.status,
            "error_detail": r.error_detail,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
