from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import httpx

from app.auth.deps import AuthContext, require_tenant
from app.channels.whatsapp.client import (
    META_GRAPH_BASE,
    create_whatsapp_template_on_meta,
    exchange_embedded_signup_code,
    fetch_whatsapp_media_bytes,
    is_within_24h_window,
    send_whatsapp_template,
    send_whatsapp_text,
)
from app.channels.whatsapp.error_explainer import explain_meta_error
from app.channels.whatsapp.signature import verify_meta_signature
from app.channels.whatsapp.stt import transcribe_whatsapp_audio
from app.core.config import get_settings
from app.core.redis_client import get_async_redis
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import (
    Agent,
    AuditLog,
    SecretVaultEntry,
    Tenant,
    WhatsAppChannel,
    WhatsAppSession,
    WhatsAppTemplate,
)
from app.database.session import get_db, set_tenant_rls_context
from app.orchestration.runtime import CanonicalMessage, run_agent_turn

router = APIRouter(tags=["whatsapp-channel"])


class ConnectWhatsAppRequest(BaseModel):
    agent_id: UUID
    waba_id: str = Field(min_length=3, max_length=120)
    phone_number_id: str = Field(min_length=3, max_length=120)
    display_phone_number: str = Field(default="", max_length=64)
    access_token: str = Field(min_length=8, max_length=2048)
    app_secret: str = Field(min_length=8, max_length=512)
    verify_token: str = Field(min_length=4, max_length=120)


class EmbeddedSignupRequest(BaseModel):
    agent_id: UUID
    code: str = Field(min_length=4, max_length=2048)
    waba_id: str = Field(min_length=3, max_length=120)
    phone_number_id: str = Field(min_length=3, max_length=120)
    verify_token: str = Field(default="agentos_wa_verify", min_length=4, max_length=120)


def _extract_message_text(msg: dict[str, Any]) -> str | None:
    msg_type = msg.get("type")
    if msg_type == "text":
        return (msg.get("text") or {}).get("body")
    if msg_type == "interactive":
        inter = msg.get("interactive") or {}
        if "button_reply" in inter:
            return inter["button_reply"].get("title") or inter["button_reply"].get("id")
        if "list_reply" in inter:
            return inter["list_reply"].get("title") or inter["list_reply"].get("id")
    if msg_type == "audio":
        # Hook point for STT transcription; uses pre-transcribed caption/text if provided
        return (msg.get("audio") or {}).get("transcript") or "[Voice note received]"
    return None


@router.post("/api/v1/channels/whatsapp/connect", status_code=status.HTTP_201_CREATED)
async def connect_whatsapp_channel(
    body: ConnectWhatsAppRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Connect a tenant's Meta WhatsApp Business Account & Phone Number ID."""
    assert auth.tenant is not None
    a_res = await db.execute(
        select(Agent).where(Agent.id == body.agent_id, Agent.tenant_id == auth.tenant.id)
    )
    if a_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    existing_pn = await db.execute(
        select(WhatsAppChannel).where(WhatsAppChannel.phone_number_id == body.phone_number_id)
    )
    if existing_pn.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="phone_number_id is already connected",
        )

    vault = SecretVaultEntry(
        tenant_id=auth.tenant.id,
        scope="channel",
        name=f"whatsapp-{body.phone_number_id}",
        encrypted_blob=encrypt_secret_dict(
            {"access_token": body.access_token, "app_secret": body.app_secret}
        ),
    )
    db.add(vault)
    await db.flush()

    channel = WhatsAppChannel(
        tenant_id=auth.tenant.id,
        agent_id=body.agent_id,
        waba_id=body.waba_id,
        phone_number_id=body.phone_number_id,
        display_phone_number=body.display_phone_number,
        verify_token=body.verify_token,
        vault_entry_id=vault.id,
        status="active",
    )
    db.add(channel)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="channel.whatsapp_connected",
            target_type="whatsapp_channel",
            target_id=body.phone_number_id,
            details_json={"waba_id": body.waba_id},
        )
    )
    await db.commit()
    await db.refresh(channel)
    return {
        "channel_id": str(channel.id),
        "phone_number_id": channel.phone_number_id,
        "webhook_url": f"/webhooks/whatsapp/{auth.tenant.slug}",
        "status": channel.status,
    }


@router.post("/api/v1/channels/whatsapp/embedded-signup", status_code=status.HTTP_201_CREATED)
async def whatsapp_embedded_signup(
    body: EmbeddedSignupRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """1-click Meta Embedded Signup: exchange OAuth code and connect tenant's WhatsApp."""
    assert auth.tenant is not None
    settings = get_settings()
    app_id = (getattr(settings, "meta_app_id", "") or "").strip()
    app_secret = (getattr(settings, "meta_app_secret", "") or "").strip()
    if not app_id or not app_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Meta Embedded Signup is not configured (META_APP_ID / META_APP_SECRET missing)",
        )

    token_data = await exchange_embedded_signup_code(
        code=body.code, app_id=app_id, app_secret=app_secret
    )
    access_token = str(token_data.get("access_token") or "")
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Meta OAuth did not return an access_token",
        )

    return await connect_whatsapp_channel(
        ConnectWhatsAppRequest(
            agent_id=body.agent_id,
            waba_id=body.waba_id,
            phone_number_id=body.phone_number_id,
            access_token=access_token,
            app_secret=app_secret,
            verify_token=body.verify_token,
        ),
        auth=auth,
        db=db,
    )


@router.get("/api/v1/channels/whatsapp")
async def list_whatsapp_channels(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    res = await db.execute(
        select(WhatsAppChannel).where(WhatsAppChannel.tenant_id == auth.tenant.id)
    )
    return [
        {
            "id": str(c.id),
            "agent_id": str(c.agent_id),
            "waba_id": c.waba_id,
            "phone_number_id": c.phone_number_id,
            "display_phone_number": c.display_phone_number,
            "status": c.status,
        }
        for c in res.scalars().all()
    ]


class CreateTemplateRequest(BaseModel):
    channel_id: UUID
    name: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9_]+$")
    category: str = Field(default="UTILITY", pattern=r"^(UTILITY|MARKETING|AUTHENTICATION)$")
    language: str = Field(default="en_US", max_length=16)
    body_text: str = Field(min_length=1, max_length=1024)
    components: list[dict[str, Any]] = Field(default_factory=list)


class SendTemplateRequest(BaseModel):
    to_wa_id: str = Field(min_length=6, max_length=64)
    components: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/api/v1/channels/whatsapp/templates", status_code=status.HTTP_201_CREATED)
async def create_whatsapp_template(
    body: CreateTemplateRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create/register a tenant's own Meta WhatsApp message template."""
    assert auth.tenant is not None
    ch_res = await db.execute(
        select(WhatsAppChannel).where(
            WhatsAppChannel.id == body.channel_id,
            WhatsAppChannel.tenant_id == auth.tenant.id,
        )
    )
    if ch_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="WhatsApp channel not found")

    tpl = WhatsAppTemplate(
        tenant_id=auth.tenant.id,
        channel_id=body.channel_id,
        name=body.name,
        category=body.category,
        language=body.language,
        body_text=body.body_text,
        components_json=body.components,
        status="pending",
    )
    db.add(tpl)
    await db.commit()
    await db.refresh(tpl)
    return {
        "id": str(tpl.id),
        "name": tpl.name,
        "category": tpl.category,
        "language": tpl.language,
        "status": tpl.status,
    }


@router.get("/api/v1/channels/whatsapp/templates")
async def list_whatsapp_templates(
    limit: int = 50,
    offset: int = 0,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    res = await db.execute(
        select(WhatsAppTemplate)
        .where(WhatsAppTemplate.tenant_id == auth.tenant.id)
        .limit(min(max(limit, 1), 200))
        .offset(max(offset, 0))
    )
    return [
        {
            "id": str(t.id),
            "channel_id": str(t.channel_id),
            "name": t.name,
            "category": t.category,
            "language": t.language,
            "body_text": t.body_text,
            "status": t.status,
        }
        for t in res.scalars().all()
    ]


DEFAULT_WA_TEMPLATES = [
    ("welcome_greeting", "MARKETING", "Hi {{1}}, welcome to {{2}}! Reply here anytime for instant AI support."),
    ("booking_confirmation", "UTILITY", "Hi {{1}}, your booking #{{2}} is confirmed for {{3}}. Thank you!"),
    ("payment_reminder", "UTILITY", "Hi {{1}}, your payment of {{2}} is pending. Complete it safely here: {{3}}"),
    ("otp_verification", "AUTHENTICATION", "Your verification code is {{1}}. Valid for 5 minutes. Do not share it."),
]


@router.post("/api/v1/channels/whatsapp/templates/seed-defaults", status_code=status.HTTP_201_CREATED)
async def seed_default_whatsapp_templates(
    channel_id: UUID | None = None,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """1-click install 4 ready-to-use default Meta WhatsApp templates for this tenant."""
    assert auth.tenant is not None
    ch_q = select(WhatsAppChannel).where(WhatsAppChannel.tenant_id == auth.tenant.id)
    if channel_id is not None:
        ch_q = ch_q.where(WhatsAppChannel.id == channel_id)
    ch = (await db.execute(ch_q.limit(1))).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=404, detail="Connect a WhatsApp channel first")

    existing = {
        t.name
        for t in (
            await db.execute(
                select(WhatsAppTemplate).where(
                    WhatsAppTemplate.tenant_id == auth.tenant.id, WhatsAppTemplate.channel_id == ch.id
                )
            )
        )
        .scalars()
        .all()
    }
    created: list[dict[str, Any]] = []
    for name, cat, body_text in DEFAULT_WA_TEMPLATES:
        if name in existing:
            continue
        tpl = WhatsAppTemplate(
            tenant_id=auth.tenant.id,
            channel_id=ch.id,
            name=name,
            category=cat,
            language="en",
            body_text=body_text,
            status="pending",
        )
        db.add(tpl)
        await db.flush()
        created.append({"id": str(tpl.id), "name": tpl.name, "category": tpl.category, "status": tpl.status})
    await db.commit()
    return created


class SyncTemplateStatusRequest(BaseModel):
    provider_status: str | None = Field(default=None, max_length=32)


@router.post("/api/v1/channels/whatsapp/templates/{template_id}/sync")
async def sync_tenant_whatsapp_template(
    template_id: UUID,
    body: SyncTemplateStatusRequest | None = None,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Synchronize a WhatsApp template's approval status from Meta Graph API (or explicit status update)."""
    assert auth.tenant is not None
    res = await db.execute(
        select(WhatsAppTemplate, WhatsAppChannel)
        .join(WhatsAppChannel, WhatsAppChannel.id == WhatsAppTemplate.channel_id)
        .where(
            WhatsAppTemplate.id == template_id,
            WhatsAppTemplate.tenant_id == auth.tenant.id,
        )
    )
    row = res.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    tpl, channel = row

    provider_status = body.provider_status if (body and body.provider_status) else None
    if not provider_status:
        vault = await db.get(SecretVaultEntry, channel.vault_entry_id)
        if vault is None:
            raise HTTPException(status_code=500, detail="Channel vault entry missing")
        creds = decrypt_secret_dict(vault.encrypted_blob)
        access_token = creds.get("access_token", "")
        url = f"{META_GRAPH_BASE}/{channel.waba_id}/message_templates"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                url,
                params={"name": tpl.name},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if resp.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Meta template status fetch failed: {resp.text[:300]}",
                )
            data = resp.json().get("data") or []
            matched = next((item for item in data if item.get("name") == tpl.name), None)
            if matched is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Template '{tpl.name}' not found on Meta WABA '{channel.waba_id}'",
                )
            provider_status = str(matched.get("status") or "pending")

    await sync_whatsapp_template_status(db, template=tpl, provider_status=provider_status)
    return {
        "id": str(tpl.id),
        "name": tpl.name,
        "status": tpl.status,
    }


@router.post("/api/v1/channels/whatsapp/templates/{template_id}/submit")
async def submit_whatsapp_template_to_meta(
    template_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Submit a local pending WhatsApp template to Meta Graph API for approval."""
    assert auth.tenant is not None
    res = await db.execute(
        select(WhatsAppTemplate, WhatsAppChannel)
        .join(WhatsAppChannel, WhatsAppChannel.id == WhatsAppTemplate.channel_id)
        .where(
            WhatsAppTemplate.id == template_id,
            WhatsAppTemplate.tenant_id == auth.tenant.id,
        )
    )
    row = res.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    tpl, channel = row
    vault = await db.get(SecretVaultEntry, channel.vault_entry_id)
    if vault is None:
        raise HTTPException(status_code=500, detail="Channel vault entry missing")
    creds = decrypt_secret_dict(vault.encrypted_blob)
    meta_res = await create_whatsapp_template_on_meta(
        waba_id=channel.waba_id,
        access_token=creds.get("access_token", ""),
        name=tpl.name,
        category=tpl.category,
        language=tpl.language,
        body_text=tpl.body_text,
        components=tpl.components_json or None,
    )
    meta_status = str(meta_res.get("status") or "pending").lower()
    await sync_whatsapp_template_status(db, template=tpl, provider_status=meta_status)
    return {
        "id": str(tpl.id),
        "name": tpl.name,
        "meta_template_id": str(meta_res.get("id") or ""),
        "status": tpl.status,
    }


class SendWhatsAppMessageRequest(BaseModel):
    channel_id: UUID
    to_wa_id: str = Field(min_length=6, max_length=64)
    text: str = Field(min_length=1, max_length=4096)
    fallback_template_id: UUID | None = None


@router.post("/api/v1/channels/whatsapp/send-message")
async def send_whatsapp_outbound_message(
    body: SendWhatsAppMessageRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Send an outbound WhatsApp message, enforcing Meta's 24h window with approved template fallback."""
    assert auth.tenant is not None
    ch = (
        await db.execute(
            select(WhatsAppChannel).where(
                WhatsAppChannel.id == body.channel_id,
                WhatsAppChannel.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="WhatsApp channel not found")
    vault = await db.get(SecretVaultEntry, ch.vault_entry_id)
    if vault is None:
        raise HTTPException(status_code=500, detail="Channel vault entry missing")
    creds = decrypt_secret_dict(vault.encrypted_blob)

    session = (
        await db.execute(
            select(WhatsAppSession).where(
                WhatsAppSession.tenant_id == auth.tenant.id,
                WhatsAppSession.channel_id == ch.id,
                WhatsAppSession.customer_wa_id == body.to_wa_id,
            )
        )
    ).scalar_one_or_none()

    if session is not None and is_within_24h_window(session.last_inbound_at):
        meta_res = await send_whatsapp_text(
            phone_number_id=ch.phone_number_id,
            access_token=creds.get("access_token", ""),
            to_wa_id=body.to_wa_id,
            text=body.text,
        )
        return {"mode": "free_form", "status": "sent", "meta_response": meta_res}

    # Outside 24h customer service window -> must fall back to an approved template
    tpl_q = select(WhatsAppTemplate).where(
        WhatsAppTemplate.tenant_id == auth.tenant.id,
        WhatsAppTemplate.channel_id == ch.id,
        WhatsAppTemplate.status == "approved",
    )
    if body.fallback_template_id is not None:
        tpl_q = tpl_q.where(WhatsAppTemplate.id == body.fallback_template_id)
    tpl = (await db.execute(tpl_q.limit(1))).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="24-hour customer service window expired and no approved fallback template is available.",
        )
    meta_res = await send_whatsapp_template(
        phone_number_id=ch.phone_number_id,
        access_token=creds.get("access_token", ""),
        to_wa_id=body.to_wa_id,
        template_name=tpl.name,
        language_code=tpl.language,
        components=tpl.components_json or None,
    )
    return {
        "mode": "template_fallback",
        "template_name": tpl.name,
        "status": "sent",
        "meta_response": meta_res,
    }


@router.post("/api/v1/channels/whatsapp/templates/{template_id}/send")
async def send_tenant_whatsapp_template(
    template_id: UUID,
    body: SendTemplateRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Send a tenant's own Meta WhatsApp template to a customer WA ID."""
    assert auth.tenant is not None
    res = await db.execute(
        select(WhatsAppTemplate, WhatsAppChannel)
        .join(WhatsAppChannel, WhatsAppChannel.id == WhatsAppTemplate.channel_id)
        .where(
            WhatsAppTemplate.id == template_id,
            WhatsAppTemplate.tenant_id == auth.tenant.id,
        )
    )
    row = res.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    tpl, channel = row
    if (tpl.status or "").lower() != "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Template '{tpl.name}' is '{tpl.status}' and cannot be sent until approved by Meta.",
        )

    from app.core.rate_limit import SlidingWindowRateLimiter
    from app.database.models import ChannelOutbox

    wa_send_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=60)
    if not wa_send_limiter.allow(f"wa_tpl:{auth.tenant.id}"):
        raise HTTPException(status_code=429, detail="Tenant WhatsApp template rate limit exceeded")

    vault = await db.get(SecretVaultEntry, channel.vault_entry_id)
    if vault is None:
        raise HTTPException(status_code=500, detail="Channel vault entry missing")
    secrets = decrypt_secret_dict(vault.encrypted_blob)

    result = await send_whatsapp_template(
        phone_number_id=channel.phone_number_id,
        access_token=secrets["access_token"],
        to_wa_id=body.to_wa_id,
        template_name=tpl.name,
        language_code=tpl.language,
        components=body.components or tpl.components_json or None,
    )
    return {"status": "sent", "template": tpl.name, "to": body.to_wa_id, "meta_response": result}


@router.post("/api/v1/channels/whatsapp/{channel_id}/test-health")
async def test_whatsapp_channel_health(
    channel_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Verify Meta access token & phone number ID, returning plain-English fix hints on error."""
    assert auth.tenant is not None
    ch_res = await db.execute(
        select(WhatsAppChannel).where(
            WhatsAppChannel.id == channel_id,
            WhatsAppChannel.tenant_id == auth.tenant.id,
        )
    )
    channel = ch_res.scalar_one_or_none()
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="WhatsApp channel not found")

    vault = await db.get(SecretVaultEntry, channel.vault_entry_id)
    if vault is None:
        raise HTTPException(status_code=500, detail="Vault entry missing")
    secrets = decrypt_secret_dict(vault.encrypted_blob)

    url = f"{META_GRAPH_BASE}/{channel.phone_number_id}"
    headers = {"Authorization": f"Bearer {secrets['access_token']}"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            url,
            headers=headers,
            params={"fields": "display_phone_number,verified_name,quality_rating"},
        )
    if resp.is_success:
        return {"healthy": True, "details": resp.json()}

    try:
        err_json = resp.json()
    except Exception:
        err_json = {"error": {"message": resp.text}}
    explained = explain_meta_error(err_json, step="verify_number")
    return {
        "healthy": False,
        "summary": explained.summary,
        "field": explained.field,
        "side": explained.side,
        "code": explained.code,
        "fbtrace_id": explained.fbtrace_id,
    }


@router.get("/webhooks/whatsapp/{tenant_slug}")
async def verify_whatsapp_webhook(
    tenant_slug: str,
    hub_mode: str = Query(alias="hub.mode"),
    hub_verify_token: str = Query(alias="hub.verify_token"),
    hub_challenge: str = Query(alias="hub.challenge"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Meta WhatsApp webhook verification handshake."""
    t_res = await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))
    tenant = t_res.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    await set_tenant_rls_context(db, tenant_id=tenant.id)

    c_res = await db.execute(
        select(WhatsAppChannel).where(
            WhatsAppChannel.tenant_id == tenant.id,
            WhatsAppChannel.verify_token == hub_verify_token,
            WhatsAppChannel.status == "active",
        )
    )
    if hub_mode != "subscribe" or c_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid verify token")

    return Response(content=hub_challenge, media_type="text/plain")


_SEEN_WAMIDS: dict[str, float] = {}


async def _claim_wamid(tenant_id: UUID, wamid: str | None) -> bool:
    """Return True if this wamid has NOT been seen yet (idempotency guard against duplicate webhooks)."""
    if not wamid:
        return True
    key = f"wa:wamid:{tenant_id}:{wamid}"
    ar = get_async_redis()
    if ar is not None:
        try:
            claimed = await ar.set(key, "1", ex=86400, nx=True)
            return bool(claimed)
        except Exception:
            pass
    import time

    now = time.monotonic()
    if len(_SEEN_WAMIDS) > 5000:
        cutoff = now - 3600
        for k in [k for k, ts in _SEEN_WAMIDS.items() if ts < cutoff]:
            _SEEN_WAMIDS.pop(k, None)
    if key in _SEEN_WAMIDS:
        return False
    _SEEN_WAMIDS[key] = now
    return True


@router.post("/webhooks/whatsapp/{tenant_slug}")
async def receive_whatsapp_webhook(
    tenant_slug: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Receive Meta WhatsApp webhook events, verify signature, deduplicate wamid, run AgentRuntime, and reply."""
    raw_body = await request.body()
    payload = await request.json()

    t_res = await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))
    tenant = t_res.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    await set_tenant_rls_context(db, tenant_id=tenant.id)

    processed = 0
    deduplicated = 0
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            field_name = change.get("field") or ""
            value = change.get("value") or {}
            if field_name == "message_template_status_update":
                tpl_name = str(value.get("message_template_name") or "").strip()
                tpl_event = str(value.get("event") or "").strip().lower()
                if tpl_name and tpl_event:
                    tpl_row = (
                        await db.execute(
                            select(WhatsAppTemplate).where(
                                WhatsAppTemplate.tenant_id == tenant.id,
                                WhatsAppTemplate.name == tpl_name,
                            )
                        )
                    ).scalar_one_or_none()
                    if tpl_row is not None:
                        await sync_whatsapp_template_status(db, template=tpl_row, provider_status=tpl_event)
                        processed += 1
                continue
            metadata = value.get("metadata") or {}
            phone_number_id = metadata.get("phone_number_id")
            if not phone_number_id:
                continue

            ch_res = await db.execute(
                select(WhatsAppChannel).where(
                    WhatsAppChannel.tenant_id == tenant.id,
                    WhatsAppChannel.phone_number_id == phone_number_id,
                    WhatsAppChannel.status == "active",
                )
            )
            channel = ch_res.scalar_one_or_none()
            if channel is None:
                continue

            vault = await db.get(SecretVaultEntry, channel.vault_entry_id)
            if vault is None:
                continue
            secrets = decrypt_secret_dict(vault.encrypted_blob)

            sig = request.headers.get("X-Hub-Signature-256")
            if not verify_meta_signature(raw_body, sig, secrets.get("app_secret", "")):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid X-Hub-Signature-256",
                )

            for st_obj in value.get("statuses", []):
                st_val = str(st_obj.get("status") or "").lower()
                st_id = str(st_obj.get("id") or "")
                if st_id and st_val:
                    from app.database.models import ChannelOutbox

                    ob_res = await db.execute(
                        select(ChannelOutbox).where(
                            ChannelOutbox.tenant_id == tenant.id,
                            ChannelOutbox.provider_message_id == st_id,
                        )
                    )
                    ob = ob_res.scalar_one_or_none()
                    if ob is not None and should_apply_wa_status_transition(ob.status, st_val):
                        ob.status = st_val.upper()
                        await db.commit()

            for msg in value.get("messages", []):
                wamid = msg.get("id")
                if not await _claim_wamid(tenant.id, str(wamid) if wamid else None):
                    deduplicated += 1
                    continue
                from_wa_id = str(msg.get("from", ""))
                text = _extract_message_text(msg)
                if msg.get("type") == "audio":
                    audio_obj = msg.get("audio") or {}
                    if audio_obj.get("id") and not audio_obj.get("transcript"):
                        try:
                            audio_bytes = await fetch_whatsapp_media_bytes(
                                media_id=str(audio_obj["id"]),
                                access_token=secrets["access_token"],
                            )
                            text = await transcribe_whatsapp_audio(
                                audio_bytes,
                                mime_type=str(audio_obj.get("mime_type") or "audio/ogg"),
                            )
                        except Exception:
                            text = "[Voice note received]"
                if not from_wa_id or not text:
                    continue

                if text.strip().upper() in {"STOP", "UNSUBSCRIBE", "OPT OUT", "OPTOUT"}:
                    await send_whatsapp_text(
                        phone_number_id=channel.phone_number_id,
                        access_token=secrets["access_token"],
                        to_wa_id=from_wa_id,
                        text="You have been opted out from automated WhatsApp messages. Reply START to opt back in.",
                    )
                    processed += 1
                    continue

                from app.database.models import ChannelOutbox

                db.add(
                    ChannelOutbox(
                        tenant_id=tenant.id,
                        channel="whatsapp_inbox",
                        recipient=from_wa_id,
                        payload_json={"wamid": str(wamid or ""), "text": text[:1000]},
                        status="RECEIVED",
                    )
                )

                now = datetime.now(UTC)
                s_res = await db.execute(
                    select(WhatsAppSession).where(
                        WhatsAppSession.channel_id == channel.id,
                        WhatsAppSession.customer_wa_id == from_wa_id,
                    )
                )
                wa_session = s_res.scalar_one_or_none()
                if wa_session is None:
                    wa_session = WhatsAppSession(
                        tenant_id=tenant.id,
                        channel_id=channel.id,
                        customer_wa_id=from_wa_id,
                        last_inbound_at=now,
                    )
                    db.add(wa_session)
                else:
                    wa_session.last_inbound_at = now
                await db.flush()

                ai_res = await run_agent_turn(
                    db,
                    CanonicalMessage(
                        tenant_id=tenant.id,
                        agent_id=channel.agent_id,
                        text=text,
                        channel="whatsapp",
                        external_user_id=from_wa_id,
                        metadata={"wamid": msg.get("id"), "phone_number_id": phone_number_id},
                    ),
                )
                if not ai_res.paused_for_human and ai_res.reply:
                    from app.billing_cost.ledger import record_cost_entry
                    from app.channels.outbox import enqueue_outbox_message
                    from app.channels.whatsapp.client import is_within_24h_window

                    if not is_within_24h_window(wa_session.last_inbound_at):
                        await enqueue_outbox_message(
                            db,
                            tenant_id=tenant.id,
                            channel="whatsapp",
                            recipient=from_wa_id,
                            payload={
                                "phone_number_id": channel.phone_number_id,
                                "text": ai_res.reply,
                                "outside_24h_window": True,
                            },
                        )
                        processed += 1
                        continue

                    try:
                        wa_resp = await send_whatsapp_text(
                            phone_number_id=channel.phone_number_id,
                            access_token=secrets["access_token"],
                            to_wa_id=from_wa_id,
                            text=ai_res.reply,
                        )
                        out_msg_id = ""
                        if isinstance(wa_resp, dict):
                            msgs = wa_resp.get("messages") or []
                            if msgs and isinstance(msgs[0], dict):
                                out_msg_id = str(msgs[0].get("id") or "")
                        db.add(
                            ChannelOutbox(
                                tenant_id=tenant.id,
                                channel="whatsapp",
                                recipient=from_wa_id,
                                payload_json={
                                    "phone_number_id": channel.phone_number_id,
                                    "text": ai_res.reply,
                                },
                                status="SENT",
                                provider_message_id=out_msg_id or None,
                            )
                        )
                        await record_cost_entry(
                            db,
                            tenant_id=tenant.id,
                            agent_id=channel.agent_id,
                            model_tier="fast",
                            model_id="whatsapp-cloud",
                            input_tokens=0,
                            output_tokens=0,
                            provider="meta",
                            channel="whatsapp",
                        )
                        wa_session.last_outbound_at = datetime.now(UTC)
                        await db.commit()
                    except Exception:
                        await enqueue_outbox_message(
                            db,
                            tenant_id=tenant.id,
                            channel="whatsapp",
                            recipient=from_wa_id,
                            payload={
                                "phone_number_id": channel.phone_number_id,
                                "text": ai_res.reply,
                            },
                        )
                processed += 1

    return {"status": "ok", "processed_messages": processed, "deduplicated": deduplicated}


_WA_STATUS_ORDER = {"queued": 0, "sent": 1, "delivered": 2, "read": 3, "failed": 4}


def validate_whatsapp_media(filename: str, content_type: str, data: bytes) -> None:
    """Validate WhatsApp media MIME type, size (<=16MB), and block executable magic bytes."""
    from app.rag.extractor import validate_uploaded_file

    if len(data) > 16 * 1024 * 1024:
        raise ValueError("Media file exceeds 16 MB limit")
    allowed_prefixes = ("image/", "audio/", "video/", "application/pdf")
    if not any((content_type or "").lower().startswith(p) for p in allowed_prefixes):
        raise ValueError(f"Disallowed media content type '{content_type}'")
    validate_uploaded_file(filename, data)


async def sync_whatsapp_template_status(db: AsyncSession, *, template: Any, provider_status: str) -> Any:
    """Sync Meta template approval state strictly from provider confirmation (never auto-approve locally)."""
    normalized = (provider_status or "pending").strip().lower()
    if normalized not in {"pending", "approved", "rejected", "paused", "disabled"}:
        normalized = "pending"
    template.status = normalized
    await db.commit()
    await db.refresh(template)
    return template


def should_apply_wa_status_transition(current_status: str | None, next_status: str) -> bool:
    """Prevent out-of-order WhatsApp delivery callbacks from regressing status (e.g. read -> sent)."""
    cur_rank = _WA_STATUS_ORDER.get((current_status or "queued").lower(), 0)
    next_rank = _WA_STATUS_ORDER.get((next_status or "").lower(), 0)
    return next_rank >= cur_rank


@router.get("/api/v1/channels/whatsapp/logs")
async def list_whatsapp_delivery_logs(
    limit: int = 50,
    offset: int = 0,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Tenant-visible paginated WhatsApp inbox/outbox delivery logs."""
    from app.database.models import ChannelOutbox

    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(ChannelOutbox)
            .where(
                ChannelOutbox.tenant_id == auth.tenant.id,
                ChannelOutbox.channel.in_(["whatsapp", "whatsapp_inbox"]),
            )
            .order_by(ChannelOutbox.created_at.desc())
            .limit(min(max(limit, 1), 200))
            .offset(max(offset, 0))
        )
    ).scalars().all()
    return [
        {
            "id": str(r.id),
            "channel": r.channel,
            "recipient": r.recipient,
            "status": r.status,
            "attempts": r.attempts,
            "provider_message_id": r.provider_message_id,
            "last_error": r.last_error,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
