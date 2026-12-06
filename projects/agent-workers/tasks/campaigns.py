"""Background WhatsApp template broadcast campaign worker."""

from uuid import UUID

from app.channels.whatsapp.client import send_whatsapp_template
from app.core.vault import decrypt_secret_dict
from app.database.models import (
    AuditLog,
    BroadcastCampaign,
    SecretVaultEntry,
    WhatsAppChannel,
    WhatsAppTemplate,
)
from app.database.session import AsyncSessionLocal, set_tenant_rls_context


async def process_whatsapp_campaign(ctx: dict, campaign_id_str: str) -> dict[str, int | str]:
    """Dispatch a queued BroadcastCampaign batch via Meta Cloud API."""
    session_factory = ctx.get("session_factory") or AsyncSessionLocal
    sender_fn = ctx.get("send_whatsapp_template_fn") or send_whatsapp_template

    async with session_factory() as db:
        await set_tenant_rls_context(db, tenant_id=None, is_superadmin=True)
        campaign = await db.get(BroadcastCampaign, UUID(campaign_id_str))
        if campaign is None:
            raise ValueError(f"BroadcastCampaign {campaign_id_str} not found")
        await set_tenant_rls_context(db, tenant_id=campaign.tenant_id)

        tpl = await db.get(WhatsAppTemplate, campaign.template_id) if campaign.template_id else None
        channel = await db.get(WhatsAppChannel, tpl.channel_id) if tpl else None
        vault = await db.get(SecretVaultEntry, channel.vault_entry_id) if channel else None
        if tpl is None or channel is None or vault is None:
            campaign.status = "failed"
            await db.commit()
            return {"campaign_id": str(campaign.id), "status": "failed", "sent": 0}

        access_token = decrypt_secret_dict(vault.encrypted_blob)["access_token"]
        sent = 0
        failed = 0
        errors: list[str] = []
        for rec in campaign.recipients_json or []:
            phone = str(rec.get("phone") or "").strip()
            if not phone:
                failed += 1
                errors.append("missing_phone")
                continue
            try:
                await sender_fn(
                    phone_number_id=channel.phone_number_id,
                    access_token=access_token,
                    to_wa_id=phone,
                    template_name=tpl.name,
                    language_code=tpl.language,
                    components=rec.get("components") or tpl.components_json or None,
                )
                sent += 1
            except Exception as exc:
                failed += 1
                if len(errors) < 10:
                    errors.append(f"{phone}: {str(exc)[:120]}")

        campaign.sent_count = sent
        campaign.failed_count = failed
        if sent == 0 and failed > 0:
            campaign.status = "failed"
        elif failed > 0:
            campaign.status = "partial"
        else:
            campaign.status = "completed"
        db.add(
            AuditLog(
                tenant_id=campaign.tenant_id,
                action="worker.whatsapp_campaign_completed",
                target_type="broadcast_campaign",
                target_id=str(campaign.id),
                details_json={"status": campaign.status, "sent": sent, "failed": failed, "sample_errors": errors},
            )
        )
        await db.commit()
        return {"campaign_id": str(campaign.id), "status": campaign.status, "sent": sent, "failed": failed}
