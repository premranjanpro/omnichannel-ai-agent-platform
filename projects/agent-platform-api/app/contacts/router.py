from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import Contact, VoiceChannel, WhatsAppChannel
from app.database.session import get_db

router = APIRouter(prefix="/api/v1", tags=["contacts-and-channel-status"])


@router.get("/contacts")
async def list_contacts(
    channel: str | None = Query(default=None),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List tenant contacts/visitors across WhatsApp and Public Web Chat."""
    assert auth.tenant is not None
    stmt = (
        select(Contact)
        .where(Contact.tenant_id == auth.tenant.id)
        .order_by(desc(Contact.last_message_at), desc(Contact.created_at))
    )
    if channel:
        stmt = stmt.where(Contact.channel == channel)
    res = await db.execute(stmt)
    return [
        {
            "id": str(c.id),
            "channel": c.channel,
            "external_id": c.external_id,
            "display_name": c.display_name,
            "phone_e164": c.phone_e164,
            "email": c.email,
            "tags": c.tags_json,
            "last_message_preview": c.last_message_preview,
            "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None,
            "unread_count": c.unread_count,
        }
        for c in res.scalars().all()
    ]


@router.get("/channels/status")
async def get_channels_status(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return connection flags so UI conditionally unlocks WhatsApp Contacts & Inbox."""
    assert auth.tenant is not None
    wa_count = (
        await db.execute(
            select(func.count(WhatsAppChannel.id)).where(
                WhatsAppChannel.tenant_id == auth.tenant.id,
                WhatsAppChannel.status == "active",
            )
        )
    ).scalar_one()
    voice_count = (
        await db.execute(
            select(func.count(VoiceChannel.id)).where(
                VoiceChannel.tenant_id == auth.tenant.id,
                VoiceChannel.status == "active",
            )
        )
    ).scalar_one()
    return {
        "whatsapp_connected": wa_count > 0,
        "whatsapp_channels_count": wa_count,
        "voice_connected": voice_count > 0,
        "voice_channels_count": voice_count,
    }
