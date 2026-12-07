"""Unified multi-tenant Business Email dispatcher supporting multiple senders, one active default, Vault secrets, and audit logging."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Any
from uuid import UUID

import httpx
from app.core.vault import decrypt_secret_dict
from app.database.models import (
    Conversation,
    CustomerProfile,
    EmailDeliveryLog,
    SecretVaultEntry,
    TenantEmailConfig,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# Captured in-memory ONLY when provider == "mock" / smtp_host == "mock" in automated tests
mock_sent_emails: list[dict[str, Any]] = []


async def resolve_active_default_email_config(
    db: AsyncSession, *, tenant_id: UUID
) -> TenantEmailConfig | None:
    """Return the tenant's single active default Business Email config (or None if missing/inactive)."""
    res = await db.execute(
        select(TenantEmailConfig)
        .where(
            TenantEmailConfig.tenant_id == tenant_id,
            TenantEmailConfig.is_default.is_(True),
            TenantEmailConfig.is_active.is_(True),
        )
        .limit(1)
    )
    return res.scalars().first()


async def resolve_customer_contact_for_conversation(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    conversation_id: UUID | None,
) -> dict[str, str]:
    """Best-effort customer contact lookup (email, phone, name) tied to a conversation."""
    if conversation_id is None:
        return {"email": "", "phone": "", "name": ""}
    conv = await db.get(Conversation, conversation_id)
    if conv is None or conv.tenant_id != tenant_id or not conv.external_user_id:
        return {"email": "", "phone": "", "name": ""}
    prof = (
        await db.execute(
            select(CustomerProfile)
            .where(
                CustomerProfile.tenant_id == tenant_id,
                CustomerProfile.external_user_id == conv.external_user_id,
            )
            .limit(1)
        )
    ).scalars().first()
    if prof is None:
        return {"email": "", "phone": conv.external_user_id, "name": ""}
    return {
        "email": (prof.email or "").strip(),
        "phone": (prof.phone or prof.external_user_id or "").strip(),
        "name": (prof.display_name or "").strip(),
    }


def _build_from_header(cfg: TenantEmailConfig) -> str:
    addr = (cfg.from_email or cfg.smtp_username or "").strip()
    name = (cfg.from_name or "").strip()
    if name and addr:
        return f"{name} <{addr}>"
    return addr


async def _send_via_provider(
    cfg: TenantEmailConfig,
    *,
    secret_data: dict[str, Any],
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str,
) -> None:
    provider = (cfg.provider or "custom_smtp").lower().strip()
    from_header = _build_from_header(cfg)
    from_email = (cfg.from_email or cfg.smtp_username or "").strip()
    reply_to = (cfg.reply_to_email or from_email).strip()

    if provider == "mock" or (cfg.smtp_host or "").strip().lower() == "mock":
        mock_sent_emails.append(
            {
                "tenant_id": str(cfg.tenant_id),
                "config_id": str(cfg.id),
                "provider": provider,
                "from": from_header,
                "to": to_email,
                "subject": subject,
                "text_body": text_body,
                "html_body": html_body,
            }
        )
        return

    if provider in {"custom_smtp", "mailpit", "smtp_relay"}:
        host = (cfg.smtp_host or ("mailpit" if provider == "mailpit" else "")).strip()
        port = int(cfg.smtp_port or (1025 if provider == "mailpit" else 587))
        if not host:
            raise ValueError("SMTP host is missing for custom_smtp email config")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_header or "noreply@agentos.local"
        msg["To"] = to_email
        if reply_to:
            msg["Reply-To"] = reply_to
        msg.set_content(text_body or "")
        if html_body:
            msg.add_alternative(html_body, subtype="html")

        username = (cfg.smtp_username or secret_data.get("username") or "").strip()
        password = str(secret_data.get("password") or secret_data.get("api_key") or "")
        with smtplib.SMTP(host, port, timeout=15) as server:
            if cfg.use_tls and provider != "mailpit":
                server.starttls()
            if username and password:
                server.login(username, password)
            server.send_message(msg)
        return

    api_key = str(secret_data.get("api_key") or secret_data.get("token") or "").strip()
    if provider == "resend":
        if not api_key:
            raise ValueError("Resend API key missing in Vault")
        payload: dict[str, Any] = {
            "from": from_header or from_email,
            "to": [to_email],
            "subject": subject,
            "text": text_body,
        }
        if html_body:
            payload["html"] = html_body
        if reply_to:
            payload["reply_to"] = reply_to
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            )
            resp.raise_for_status()
        return

    if provider == "sendgrid":
        if not api_key:
            raise ValueError("SendGrid API key missing in Vault")
        content_blocks = [{"type": "text/plain", "value": text_body or subject}]
        if html_body:
            content_blocks.append({"type": "text/html", "value": html_body})
        sg_payload: dict[str, Any] = {
            "personalizations": [{"to": [{"email": to_email}]}],
            "from": {"email": from_email, **({"name": cfg.from_name} if cfg.from_name else {})},
            "subject": subject,
            "content": content_blocks,
        }
        if reply_to:
            sg_payload["reply_to"] = {"email": reply_to}
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.sendgrid.com/v3/mail/send",
                headers={"Authorization": f"Bearer {api_key}"},
                json=sg_payload,
            )
            resp.raise_for_status()
        return

    if provider == "gmail_oauth":
        import base64

        access_token = str(secret_data.get("access_token") or api_key or "").strip()
        if not access_token:
            raise ValueError("Gmail OAuth access_token missing in Vault")
        mime = EmailMessage()
        mime["To"] = to_email
        if from_header:
            mime["From"] = from_header
        mime["Subject"] = subject
        mime.set_content(text_body or "")
        if html_body:
            mime.add_alternative(html_body, subtype="html")
        raw_b64 = base64.urlsafe_b64encode(mime.as_bytes()).decode("utf-8")
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                headers={"Authorization": f"Bearer {access_token}"},
                json={"raw": raw_b64},
            )
            resp.raise_for_status()
        return

    raise ValueError(f"Unsupported email provider '{provider}'")


async def record_skipped_api_native_email(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    conversation_id: UUID | None = None,
    event_type: str = "booking.created",
    recipient_email: str = "",
    subject: str = "",
    idempotency_key: str = "",
) -> None:
    """Log that the client's Business API sent email natively so platform avoids duplicates."""
    db.add(
        EmailDeliveryLog(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            event_type=event_type,
            recipient_email=recipient_email,
            recipient_role="customer",
            subject=subject[:300],
            provider_used="api_native",
            status="skipped_api_native",
            idempotency_key=idempotency_key[:160],
        )
    )
    await db.flush()


async def dispatch_tenant_email(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str = "",
    event_type: str = "general",
    recipient_role: str = "customer",
    conversation_id: UUID | None = None,
    idempotency_key: str = "",
    config_override: TenantEmailConfig | None = None,
) -> dict[str, Any]:
    """Send an email strictly using the tenant's active default Business Email config."""
    clean_to = (to_email or "").strip()
    if not clean_to or "@" not in clean_to:
        return {
            "sent": False,
            "status": "invalid_recipient",
            "setup_required": False,
            "message": "A valid recipient email address is required.",
        }

    if idempotency_key:
        prior = (
            await db.execute(
                select(EmailDeliveryLog).where(
                    EmailDeliveryLog.tenant_id == tenant_id,
                    EmailDeliveryLog.idempotency_key == idempotency_key,
                    EmailDeliveryLog.status == "sent",
                )
            )
        ).scalars().first()
        if prior is not None:
            return {
                "sent": True,
                "idempotent_replay": True,
                "status": "sent",
                "provider": prior.provider_used,
                "to": clean_to,
            }

    cfg = config_override or await resolve_active_default_email_config(db, tenant_id=tenant_id)
    if cfg is None:
        db.add(
            EmailDeliveryLog(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                event_type=event_type,
                recipient_email=clean_to,
                recipient_role=recipient_role,
                subject=subject[:300],
                provider_used="none",
                status="setup_required",
                idempotency_key=idempotency_key[:160],
                error_detail="No active default Business Email configured for tenant",
            )
        )
        await db.flush()
        return {
            "sent": False,
            "status": "setup_required",
            "setup_required": True,
            "message": (
                "No active default Business Email is configured for this tenant. "
                "Please add and activate a default email sender in Settings -> Email Channels."
            ),
        }

    secret_data: dict[str, Any] = {}
    if cfg.vault_entry_id is not None:
        ve = await db.get(SecretVaultEntry, cfg.vault_entry_id)
        if ve is not None and ve.encrypted_blob:
            secret_data = decrypt_secret_dict(ve.encrypted_blob)

    try:
        await _send_via_provider(
            cfg,
            secret_data=secret_data,
            to_email=clean_to,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )
    except Exception as exc:
        err_msg = str(exc)[:400]
        db.add(
            EmailDeliveryLog(
                tenant_id=tenant_id,
                email_config_id=cfg.id,
                conversation_id=conversation_id,
                event_type=event_type,
                recipient_email=clean_to,
                recipient_role=recipient_role,
                subject=subject[:300],
                provider_used=cfg.provider,
                status="failed",
                idempotency_key=idempotency_key[:160],
                error_detail=err_msg,
            )
        )
        await db.flush()
        return {
            "sent": False,
            "status": "failed",
            "setup_required": False,
            "provider": cfg.provider,
            "error": err_msg,
            "message": f"Email delivery via '{cfg.label}' failed: {err_msg}",
        }

    db.add(
        EmailDeliveryLog(
            tenant_id=tenant_id,
            email_config_id=cfg.id,
            conversation_id=conversation_id,
            event_type=event_type,
            recipient_email=clean_to,
            recipient_role=recipient_role,
            subject=subject[:300],
            provider_used=cfg.provider,
            status="sent",
            idempotency_key=idempotency_key[:160],
        )
    )
    await db.flush()
    return {
        "sent": True,
        "status": "sent",
        "setup_required": False,
        "provider": cfg.provider,
        "from_email": cfg.from_email or cfg.smtp_username,
        "to": clean_to,
        "config_label": cfg.label,
    }
