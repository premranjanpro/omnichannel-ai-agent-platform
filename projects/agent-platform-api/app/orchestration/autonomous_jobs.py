"""Autonomous Background Workers & Event Hooks (cleanly separated from routers & runtime).

Handles:
1. Auto-reopening expired BroadcastOffer locks (`lock_expires_at < now`) so another partner can claim.
2. Idempotent 3-day post-delivery feedback & due LeadRecord `follow_up_at` outbox nudges.
3. Event-driven `payment.settled` workflow trigger hook (runs any tenant Flow tagged `on_payment_settled`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.database.models import AuditLog, BroadcastOffer, ChannelOutbox, Flow, LeadRecord
from app.growth.service import release_atomic_claim_lock
from app.orchestration.interfaces import register_event_hook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def reopen_expired_broadcast_offers(db: AsyncSession, *, limit: int = 50) -> int:
    """Reset expired `locked_pending_fee` BroadcastOffer rows back to `sent` and release their atomic locks."""
    now = datetime.now(UTC)
    rows = (
        await db.execute(
            select(BroadcastOffer)
            .where(
                BroadcastOffer.status == "locked_pending_fee",
                BroadcastOffer.lock_expires_at.is_not(None),
                BroadcastOffer.lock_expires_at <= now,
            )
            .limit(limit)
        )
    ).scalars().all()

    reopened = 0
    for offer in rows:
        offer.status = "sent"
        offer.lock_expires_at = None
        release_atomic_claim_lock(str(offer.lead_record_id), str(offer.id))
        db.add(
            AuditLog(
                tenant_id=offer.tenant_id,
                action="growth.broadcast_lock_expired_reopened",
                target_type="broadcast_offer",
                target_id=str(offer.id),
                details_json={"lead_record_id": str(offer.lead_record_id)},
            )
        )
        reopened += 1
    if reopened:
        await db.commit()
    return reopened


async def process_due_followups_and_feedback(db: AsyncSession, *, limit: int = 50) -> int:
    """Queue idempotent WhatsApp/Email nudges for due Lead follow-ups & 3-day post-delivery feedback."""
    now = datetime.now(UTC)
    leads = (
        await db.execute(
            select(LeadRecord)
            .where(LeadRecord.status.notin_(["closed_lost", "cancelled"]))
            .limit(limit * 4)
        )
    ).scalars().all()

    queued = 0
    for lead in leads:
        if queued >= limit:
            break
        recipient = (lead.contact_info or "").strip()
        if not recipient:
            continue
        meta = dict(lead.metadata_json or {})
        channel = "email" if "@" in recipient else "whatsapp"

        # 1. Check 3-day post-delivery feedback due timestamp
        fb_due_raw = meta.get("post_delivery_feedback_due_at")
        if fb_due_raw and not meta.get("feedback_nudge_queued"):
            try:
                fb_due = datetime.fromisoformat(str(fb_due_raw).replace("Z", "+00:00"))
                if fb_due.tzinfo is None:
                    fb_due = fb_due.replace(tzinfo=UTC)
            except Exception:
                fb_due = None
            if fb_due is not None and fb_due <= now:
                db.add(
                    ChannelOutbox(
                        tenant_id=lead.tenant_id,
                        channel=channel,
                        recipient=recipient,
                        payload_json={
                            "lead_record_id": str(lead.id),
                            "nudge_type": "post_delivery_feedback",
                            "message": (
                                f"Hi {lead.customer_name or 'there'}! We hope everything went smoothly. "
                                "Could you share a quick 1–5 star rating and feedback on your experience?"
                            ),
                        },
                        status="PENDING",
                    )
                )
                meta["feedback_nudge_queued"] = True
                meta["feedback_nudge_queued_at"] = now.isoformat()
                lead.metadata_json = meta
                queued += 1
                continue

        # 2. Check scheduled LeadRecord.follow_up_at
        if lead.follow_up_at is not None and not meta.get("followup_nudge_queued"):
            fu = lead.follow_up_at if lead.follow_up_at.tzinfo else lead.follow_up_at.replace(tzinfo=UTC)
            if fu <= now:
                db.add(
                    ChannelOutbox(
                        tenant_id=lead.tenant_id,
                        channel=channel,
                        recipient=recipient,
                        payload_json={
                            "lead_record_id": str(lead.id),
                            "nudge_type": "scheduled_followup",
                            "message": (
                                f"Hi {lead.customer_name or 'there'}! Following up on your inquiry — "
                                "reply anytime if you'd like an updated quote or instant payment link."
                            ),
                        },
                        status="PENDING",
                    )
                )
                meta["followup_nudge_queued"] = True
                meta["followup_nudge_queued_at"] = now.isoformat()
                lead.metadata_json = meta
                queued += 1

    if queued:
        await db.commit()
    return queued


async def _on_payment_settled_trigger_workflows(
    *,
    db: AsyncSession,
    tenant_id: UUID,
    lead_id: str | None = None,
    quotation_id: str | None = None,
    invoice_number: str | None = None,
    amount_minor: int = 0,
    **_extra: Any,
) -> dict[str, Any]:
    """Trigger any tenant Flow tagged with `on_payment_settled` in its description/name."""
    from app.workflows.flow_engine import execute_flow_graph

    flows = (
        await db.execute(select(Flow).where(Flow.tenant_id == tenant_id))
    ).scalars().all()
    triggered: list[str] = []
    for fl in flows:
        marker = f"{fl.name} {fl.description}".lower()
        if "on_payment_settled" in marker:
            run = await execute_flow_graph(
                db,
                flow=fl,
                initial_state={
                    "event": "payment.settled",
                    "lead_record_id": lead_id,
                    "quotation_id": quotation_id,
                    "invoice_number": invoice_number,
                    "amount_minor": amount_minor,
                },
            )
            triggered.append(str(run.id))
    return {"triggered_runs": triggered}


register_event_hook("payment.settled", _on_payment_settled_trigger_workflows)
