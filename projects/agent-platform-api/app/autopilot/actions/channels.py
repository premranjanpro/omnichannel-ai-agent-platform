"""Reversible channel onboarding action (`prepare_channel`) for Web Chat, WhatsApp, and Voice."""

from typing import Any, Literal
from uuid import UUID, uuid4

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.core.vault import encrypt_secret_dict
from app.database.models import Agent, SecretVaultEntry, VoiceChannel, WhatsAppChannel
from app.tools.effects import EffectClass
from pydantic import BaseModel, Field
from sqlalchemy import select


class PrepareChannelPayload(BaseModel):
    channel: Literal["web_public", "web_chat", "whatsapp", "voice"]
    agent_slug: str = Field(min_length=2, max_length=120)
    vault_entry_id: UUID | None = None


async def _undo_prepare_channel(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    channel = str(undo.get("channel") or "")
    removed = False
    if channel == "whatsapp" and undo.get("channel_id"):
        ch = await ctx.db.get(WhatsAppChannel, UUID(str(undo["channel_id"])))
        if ch is not None and ch.tenant_id == ctx.tenant_id:
            await ctx.db.delete(ch)
            removed = True
        if undo.get("created_vault_id"):
            ve = await ctx.db.get(SecretVaultEntry, UUID(str(undo["created_vault_id"])))
            if ve is not None and ve.tenant_id == ctx.tenant_id:
                await ctx.db.delete(ve)
    elif channel == "voice" and undo.get("channel_id"):
        vc = await ctx.db.get(VoiceChannel, UUID(str(undo["channel_id"])))
        if vc is not None and vc.tenant_id == ctx.tenant_id:
            await ctx.db.delete(vc)
            removed = True
    await ctx.db.flush()
    return {"reverted": removed or channel in {"web_public", "web_chat"}, "channel": channel}


@register_action(
    "prepare_channel",
    schema=PrepareChannelPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_prepare_channel,
)
async def prepare_channel_action(ctx: ActionContext, p: PrepareChannelPayload) -> ActionResult:
    agent = (
        await ctx.db.execute(
            select(Agent).where(
                Agent.tenant_id == ctx.tenant_id,
                Agent.slug == p.agent_slug.strip().lower(),
            )
        )
    ).scalar_one_or_none()

    norm_channel = "web_public" if p.channel in {"web_public", "web_chat"} else p.channel
    diff = {"channel": norm_channel, "agent_slug": p.agent_slug}

    if ctx.dry_run:
        return ActionResult(
            action_type="prepare_channel",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if agent is None:
        return ActionResult(
            action_type="prepare_channel",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            error=f"Agent '{p.agent_slug}' not found",
        )

    if norm_channel == "web_public":
        embed_path = f"/?agent={agent.public_slug}"
        return ActionResult(
            action_type="prepare_channel",
            status="applied",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff={**diff, "embed_path": embed_path},
            applied={"channel": "web_public", "agent_id": str(agent.id), "embed_path": embed_path},
            undo={"channel": "web_public"},
        )

    if norm_channel == "whatsapp":
        existing = (
            await ctx.db.execute(
                select(WhatsAppChannel).where(
                    WhatsAppChannel.tenant_id == ctx.tenant_id,
                    WhatsAppChannel.agent_id == agent.id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return ActionResult(
                action_type="prepare_channel",
                status="skipped",
                reversibility=Reversibility.REVERSIBLE,
                effect_class=EffectClass.WRITE,
                diff={**diff, "already_exists": True},
                applied={"channel": "whatsapp", "channel_id": str(existing.id)},
                undo=None,
            )

        created_vault_id: UUID | None = None
        vault_id = p.vault_entry_id
        if vault_id is None:
            ve = SecretVaultEntry(
                tenant_id=ctx.tenant_id,
                scope="whatsapp_channel",
                name=f"wa-pending-{uuid4().hex[:8]}",
                encrypted_blob=encrypt_secret_dict({"status": "pending_credentials"}),
            )
            ctx.db.add(ve)
            await ctx.db.flush()
            vault_id = ve.id
            created_vault_id = ve.id

        wa = WhatsAppChannel(
            tenant_id=ctx.tenant_id,
            agent_id=agent.id,
            waba_id=f"pending-waba-{str(ctx.tenant_id)[:8]}",
            phone_number_id=f"pending-phone-{uuid4().hex[:10]}",
            display_phone_number="",
            verify_token=f"verify_{uuid4().hex[:12]}",
            vault_entry_id=vault_id,
            status="pending_credentials",
        )
        ctx.db.add(wa)
        await ctx.db.flush()
        return ActionResult(
            action_type="prepare_channel",
            status="applied",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff={**diff, "status": "pending_credentials"},
            applied={"channel": "whatsapp", "channel_id": str(wa.id), "status": wa.status},
            undo={
                "channel": "whatsapp",
                "channel_id": str(wa.id),
                "created_vault_id": str(created_vault_id) if created_vault_id else None,
            },
        )

    # Voice channel
    existing_v = (
        await ctx.db.execute(
            select(VoiceChannel).where(
                VoiceChannel.tenant_id == ctx.tenant_id,
                VoiceChannel.agent_id == agent.id,
            )
        )
    ).scalar_one_or_none()
    if existing_v is not None:
        return ActionResult(
            action_type="prepare_channel",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff={**diff, "already_exists": True},
            applied={"channel": "voice", "channel_id": str(existing_v.id)},
            undo=None,
        )

    vc = VoiceChannel(
        tenant_id=ctx.tenant_id,
        agent_id=agent.id,
        provider="livekit",
        status="pending_credentials",
    )
    ctx.db.add(vc)
    await ctx.db.flush()
    return ActionResult(
        action_type="prepare_channel",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff={**diff, "status": "pending_credentials"},
        applied={"channel": "voice", "channel_id": str(vc.id), "status": vc.status},
        undo={"channel": "voice", "channel_id": str(vc.id)},
    )
