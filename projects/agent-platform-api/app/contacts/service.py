from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Contact


async def upsert_contact(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    channel: str,
    external_id: str,
    message_preview: str,
    display_name: str | None = None,
    phone_e164: str | None = None,
    email: str | None = None,
    increment_unread: bool = True,
) -> Contact:
    """Create or update a tenant-scoped Contact on inbound WhatsApp or Public Web activity."""
    res = await db.execute(
        select(Contact).where(
            Contact.tenant_id == tenant_id,
            Contact.channel == channel,
            Contact.external_id == external_id,
        )
    )
    contact = res.scalar_one_or_none()
    now = datetime.now(UTC)

    if contact is None:
        inferred_phone = phone_e164 or (external_id if channel == "whatsapp" else None)
        inferred_email = email or (external_id if "@" in external_id else None)
        contact = Contact(
            tenant_id=tenant_id,
            channel=channel,
            external_id=external_id,
            display_name=display_name or external_id,
            phone_e164=inferred_phone,
            email=inferred_email,
            last_message_preview=message_preview[:280],
            last_message_at=now,
            unread_count=1 if increment_unread else 0,
        )
        db.add(contact)
    else:
        if display_name:
            contact.display_name = display_name
        if phone_e164:
            contact.phone_e164 = phone_e164
        if email:
            contact.email = email
        contact.last_message_preview = message_preview[:280]
        contact.last_message_at = now
        if increment_unread:
            contact.unread_count += 1

    await db.flush()
    return contact
