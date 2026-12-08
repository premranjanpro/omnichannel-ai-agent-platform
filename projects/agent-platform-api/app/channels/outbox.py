from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.database.models import ChannelOutbox
from app.incidents.service import report_incident
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def enqueue_outbox_message(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    channel: str,
    recipient: str,
    payload: dict[str, Any],
    max_attempts: int = 3,
    commit: bool = True,
) -> ChannelOutbox:
    """Persist an outbound channel message in PENDING state (supports caller transaction boundary via commit=False)."""
    row = ChannelOutbox(
        tenant_id=tenant_id,
        channel=channel,
        recipient=recipient,
        payload_json=payload,
        status="PENDING",
        attempts=0,
        max_attempts=max_attempts,
    )
    db.add(row)
    if commit:
        await db.commit()
        await db.refresh(row)
    else:
        await db.flush()
    return row


async def default_outbox_sender(db: AsyncSession, row: ChannelOutbox) -> None:
    """Built-in omnichannel outbox dispatcher (Email via TenantEmailConfig, WhatsApp via Cloud API / safe fallback)."""
    payload = row.payload_json or {}
    text_body = str(payload.get("message") or payload.get("text") or "").strip()
    channel = (row.channel or "").strip().lower()

    if channel == "email":
        from app.email.dispatcher import dispatch_tenant_email

        subject = str(payload.get("subject") or "Update from Your AI Assistant")
        res = await dispatch_tenant_email(
            db,
            tenant_id=row.tenant_id,
            to_email=row.recipient,
            subject=subject,
            text_body=text_body or subject,
        )
        if not res.get("sent", True) and res.get("error"):
            raise RuntimeError(str(res["error"]))
        return

    if channel == "whatsapp":
        import httpx
        from app.core.vault import decrypt_secret_dict
        from app.database.models import SecretVaultEntry, WhatsAppChannel

        wa_ch = (
            await db.execute(
                select(WhatsAppChannel)
                .where(
                    WhatsAppChannel.tenant_id == row.tenant_id,
                    WhatsAppChannel.status == "active",
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if wa_ch is not None and wa_ch.phone_number_id and wa_ch.vault_entry_id:
            vault = await db.get(SecretVaultEntry, wa_ch.vault_entry_id)
            if vault is not None:
                token = str(decrypt_secret_dict(vault.encrypted_blob).get("access_token") or "")
                if token and not token.lower().startswith(("mock", "test", "demo")):
                    async with httpx.AsyncClient(timeout=8.0) as client:
                        resp = await client.post(
                            f"https://graph.facebook.com/v19.0/{wa_ch.phone_number_id}/messages",
                            headers={"Authorization": f"Bearer {token}"},
                            json={
                                "messaging_product": "whatsapp",
                                "to": row.recipient,
                                "type": "text",
                                "text": {"body": text_body or "Hello!"},
                            },
                        )
                        if resp.status_code >= 300:
                            raise RuntimeError(f"WhatsApp API error {resp.status_code}: {resp.text[:200]}")
        return


async def process_outbox_batch(
    db: AsyncSession,
    *,
    sender_fn: Callable[[ChannelOutbox], Awaitable[None]] | None = None,
    limit: int = 50,
) -> dict[str, int]:
    """Deliver PENDING/RETRY outbox messages with backoff and dead-letter escalation."""
    if sender_fn is None:
        async def _default_sender(r: ChannelOutbox) -> None:
            await default_outbox_sender(db, r)

        sender_fn = _default_sender
    now = datetime.now(UTC)
    rows = list(
        (
            await db.execute(
                select(ChannelOutbox)
                .where(ChannelOutbox.status.in_(["PENDING", "RETRY"]))
                .order_by(ChannelOutbox.created_at)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    sent = 0
    retried = 0
    dead_lettered = 0

    for row in rows:
        if row.next_retry_at is not None:
            nra = row.next_retry_at if row.next_retry_at.tzinfo else row.next_retry_at.replace(tzinfo=UTC)
            if nra > now:
                continue
        row.attempts += 1
        try:
            await sender_fn(row)
            row.status = "SENT"
            row.sent_at = datetime.now(UTC)
            row.last_error = ""
            sent += 1
        except Exception as exc:
            row.last_error = str(exc)[:500]
            if row.attempts >= row.max_attempts:
                row.status = "DEAD_LETTER"
                dead_lettered += 1
                await report_incident(
                    db,
                    tenant_id=row.tenant_id,
                    source="channel_outbox",
                    title=f"Outbound {row.channel} delivery failed after {row.attempts} attempts",
                    detail=row.last_error,
                    target_page="inbox",
                    severity="warning",
                    fingerprint_key=f"outbox:{row.channel}:{row.recipient}",
                )
            else:
                row.status = "RETRY"
                row.next_retry_at = datetime.now(UTC) + timedelta(seconds=30 * row.attempts)
                retried += 1

    await db.commit()
    return {"sent": sent, "retried": retried, "dead_lettered": dead_lettered}
