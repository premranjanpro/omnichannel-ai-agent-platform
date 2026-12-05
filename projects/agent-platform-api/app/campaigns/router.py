from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.channels.whatsapp.client import send_whatsapp_template
from app.core.vault import decrypt_secret_dict
from app.database.models import (
    BroadcastCampaign,
    SecretVaultEntry,
    WhatsAppChannel,
    WhatsAppTemplate,
)
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/campaigns", tags=["broadcast-campaigns"])


class CreateWhatsAppCampaignRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    template_id: UUID
    recipients: list[dict[str, Any]] = Field(min_length=1, max_length=500)


@router.post("/whatsapp", status_code=status.HTTP_201_CREATED)
async def launch_whatsapp_campaign(
    body: CreateWhatsAppCampaignRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Send an approved tenant Meta WhatsApp template to a batch of recipients."""
    assert auth.tenant is not None
    res = await db.execute(
        select(WhatsAppTemplate, WhatsAppChannel)
        .join(WhatsAppChannel, WhatsAppChannel.id == WhatsAppTemplate.channel_id)
        .where(
            WhatsAppTemplate.id == body.template_id,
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
    access_token = decrypt_secret_dict(vault.encrypted_blob)["access_token"]

    sent = 0
    failed = 0
    for rec in body.recipients:
        phone = str(rec.get("phone") or "").strip()
        if not phone:
            failed += 1
            continue
        try:
            await send_whatsapp_template(
                phone_number_id=channel.phone_number_id,
                access_token=access_token,
                to_wa_id=phone,
                template_name=tpl.name,
                language_code=tpl.language,
                components=rec.get("components") or tpl.components_json or None,
            )
            sent += 1
        except Exception:
            failed += 1

    campaign = BroadcastCampaign(
        tenant_id=auth.tenant.id,
        name=body.name.strip(),
        channel="whatsapp",
        template_id=tpl.id,
        recipients_json=body.recipients,
        sent_count=sent,
        failed_count=failed,
        status="completed",
    )
    db.add(campaign)
    await db.commit()
    await db.refresh(campaign)
    return {
        "campaign_id": str(campaign.id),
        "name": campaign.name,
        "sent_count": campaign.sent_count,
        "failed_count": campaign.failed_count,
        "status": campaign.status,
    }


@router.get("")
async def list_campaigns(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    res = await db.execute(
        select(BroadcastCampaign)
        .where(BroadcastCampaign.tenant_id == auth.tenant.id)
        .order_by(desc(BroadcastCampaign.created_at))
    )
    return [
        {
            "id": str(c.id),
            "name": c.name,
            "channel": c.channel,
            "sent_count": c.sent_count,
            "failed_count": c.failed_count,
            "status": c.status,
            "created_at": c.created_at.isoformat(),
        }
        for c in res.scalars().all()
    ]
