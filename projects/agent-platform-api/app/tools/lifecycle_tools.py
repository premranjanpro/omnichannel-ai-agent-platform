from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.database.models import AuditLog, LeadRecord
from app.llm.base import ToolSpec
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

LIFECYCLE_TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="capture_and_analyze_lead",
        description=(
            "Capture a customer lead, appointment, service request, or product inquiry and record "
            "AI lead score (hot/warm/cold), budget/value, and analysis summary."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "customer_name": {"type": "string"},
                "contact_info": {"type": "string", "description": "Phone or email"},
                "intent_type": {
                    "type": "string",
                    "enum": ["lead", "appointment", "service", "product_order", "payment"],
                },
                "ai_score": {"type": "string", "enum": ["hot", "warm", "cold"]},
                "ai_analysis_summary": {"type": "string"},
                "budget_or_value": {"type": "string"},
            },
            "required": ["ai_score", "ai_analysis_summary"],
        },
    ),
    ToolSpec(
        name="schedule_followup",
        description="Schedule an automated Email, SMS, or WhatsApp follow-up for a customer lead.",
        parameters_schema={
            "type": "object",
            "properties": {
                "customer_name": {"type": "string"},
                "contact_info": {"type": "string"},
                "follow_up_channel": {"type": "string", "enum": ["whatsapp", "email", "sms"]},
                "hours_from_now": {"type": "integer", "default": 24},
                "note": {"type": "string"},
            },
            "required": ["follow_up_channel", "note"],
        },
    ),
    ToolSpec(
        name="book_appointment_or_service",
        description="Confirm an appointment, service slot, site visit, or product order for a customer.",
        parameters_schema={
            "type": "object",
            "properties": {
                "customer_name": {"type": "string"},
                "contact_info": {"type": "string"},
                "service_or_product": {"type": "string"},
                "preferred_slot": {"type": "string"},
                "amount_inr": {"type": "number"},
            },
            "required": ["service_or_product"],
        },
    ),
]

LifecycleHandler = Callable[
    [AsyncSession, UUID, UUID, UUID, dict[str, Any]],
    Awaitable[dict[str, Any]],
]
LIFECYCLE_HANDLERS: dict[str, LifecycleHandler] = {}


def register_lifecycle_tool(name: str):
    def _dec(fn: LifecycleHandler) -> LifecycleHandler:
        LIFECYCLE_HANDLERS[name] = fn
        return fn

    return _dec


async def _get_or_create_lead(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    conversation_id: UUID,
    args: dict[str, Any],
) -> LeadRecord:
    res = await db.execute(
        select(LeadRecord)
        .where(LeadRecord.tenant_id == tenant_id, LeadRecord.conversation_id == conversation_id)
        .order_by(desc(LeadRecord.created_at))
        .limit(1)
    )
    lead = res.scalar_one_or_none()
    if lead is None:
        lead = LeadRecord(
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            customer_name=str(args.get("customer_name") or ""),
            contact_info=str(args.get("contact_info") or ""),
        )
        db.add(lead)
        await db.flush()
    return lead


@register_lifecycle_tool("capture_and_analyze_lead")
async def _handle_capture_lead(
    db: AsyncSession, tenant_id: UUID, agent_id: UUID, conversation_id: UUID, args: dict[str, Any]
) -> dict[str, Any]:
    lead = await _get_or_create_lead(
        db, tenant_id=tenant_id, agent_id=agent_id, conversation_id=conversation_id, args=args
    )
    if args.get("customer_name"):
        lead.customer_name = str(args["customer_name"])
    if args.get("contact_info"):
        lead.contact_info = str(args["contact_info"])
    lead.intent_type = str(args.get("intent_type") or lead.intent_type or "lead")
    lead.ai_score = str(args.get("ai_score") or "warm")
    lead.ai_analysis_summary = str(args.get("ai_analysis_summary") or "")
    lead.budget_or_value = str(args.get("budget_or_value") or "")
    lead.status = "qualified"
    await db.flush()
    return {
        "lead_id": str(lead.id),
        "ai_score": lead.ai_score,
        "intent_type": lead.intent_type,
        "status": lead.status,
    }


@register_lifecycle_tool("schedule_followup")
async def _handle_schedule_followup(
    db: AsyncSession, tenant_id: UUID, agent_id: UUID, conversation_id: UUID, args: dict[str, Any]
) -> dict[str, Any]:
    lead = await _get_or_create_lead(
        db, tenant_id=tenant_id, agent_id=agent_id, conversation_id=conversation_id, args=args
    )
    hours = max(1, int(args.get("hours_from_now") or 24))
    lead.follow_up_at = datetime.now(UTC) + timedelta(hours=hours)
    lead.follow_up_channel = str(args.get("follow_up_channel") or "whatsapp")
    if args.get("note"):
        lead.ai_analysis_summary = (
            f"{lead.ai_analysis_summary} | Follow-up: {args['note']}".strip(" |")
        )
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            action="lead.followup_scheduled",
            target_type="lead_record",
            target_id=str(lead.id),
            details_json={"channel": lead.follow_up_channel, "follow_up_at": lead.follow_up_at.isoformat()},
        )
    )
    await db.flush()
    return {
        "lead_id": str(lead.id),
        "follow_up_channel": lead.follow_up_channel,
        "follow_up_at": lead.follow_up_at.isoformat(),
    }


@register_lifecycle_tool("book_appointment_or_service")
async def _handle_book_service(
    db: AsyncSession, tenant_id: UUID, agent_id: UUID, conversation_id: UUID, args: dict[str, Any]
) -> dict[str, Any]:
    from app.email.dispatcher import (
        dispatch_tenant_email,
        resolve_active_default_email_config,
        resolve_customer_contact_for_conversation,
    )

    lead = await _get_or_create_lead(
        db, tenant_id=tenant_id, agent_id=agent_id, conversation_id=conversation_id, args=args
    )
    prof_contact = await resolve_customer_contact_for_conversation(
        db, tenant_id=tenant_id, conversation_id=conversation_id
    )
    if args.get("customer_name"):
        lead.customer_name = str(args["customer_name"])
    elif not lead.customer_name and prof_contact.get("name"):
        lead.customer_name = prof_contact["name"]

    raw_contact = str(args.get("contact_info") or "").strip()
    if raw_contact and not lead.contact_info:
        lead.contact_info = raw_contact
    elif not lead.contact_info:
        lead.contact_info = prof_contact.get("email") or prof_contact.get("phone") or ""

    lead.intent_type = "appointment"
    lead.status = "scheduled"
    service = str(args.get("service_or_product") or "Service")
    slot = str(args.get("preferred_slot") or "Next available slot")
    ref_code = str(lead.id)[:8].upper()
    lead.metadata_json = {
        **(lead.metadata_json or {}),
        "service_or_product": service,
        "preferred_slot": slot,
        "amount_inr": args.get("amount_inr"),
    }
    await db.flush()

    customer_email = ""
    if "@" in raw_contact:
        customer_email = raw_contact
    elif "@" in (lead.contact_info or ""):
        customer_email = lead.contact_info
    elif prof_contact.get("email"):
        customer_email = prof_contact["email"]

    email_res: dict[str, Any] = {"sent": False, "status": "no_customer_email", "setup_required": False}
    if customer_email:
        subj = f"Request Received: {service} ({ref_code})"
        text_body = (
            f"Hi {lead.customer_name or 'there'},\n\n"
            f"We have logged your request for {service} (Preferred slot: {slot}).\n"
            f"Reference ID: {ref_code}\n"
            "Our team will review and confirm shortly."
        )
        email_res = await dispatch_tenant_email(
            db,
            tenant_id=tenant_id,
            to_email=customer_email,
            subject=subj,
            text_body=text_body,
            html_body=f"<p>{text_body.replace(chr(10), '<br/>')}</p>",
            event_type="booking.requested",
            recipient_role="customer",
            conversation_id=conversation_id,
            idempotency_key=f"rag-book:{tenant_id}:{ref_code}:{customer_email}",
        )

    # Notify tenant team/admin alert list if configured & active default email exists
    cfg = await resolve_active_default_email_config(db, tenant_id=tenant_id)
    if cfg is not None and cfg.admin_alert_emails_json:
        for alert_addr in cfg.admin_alert_emails_json[:5]:
            if "@" in str(alert_addr):
                await dispatch_tenant_email(
                    db,
                    tenant_id=tenant_id,
                    to_email=str(alert_addr),
                    subject=f"[New Request #{ref_code}] {service}",
                    text_body=(
                        f"Customer: {lead.customer_name or 'Guest'} ({lead.contact_info or customer_email or 'N/A'})\n"
                        f"Service: {service}\nPreferred Slot: {slot}\nRef: {ref_code}"
                    ),
                    event_type="booking.requested.admin_alert",
                    recipient_role="admin",
                    conversation_id=conversation_id,
                    idempotency_key=f"rag-book-alert:{tenant_id}:{ref_code}:{alert_addr}",
                    config_override=cfg,
                )

    return {
        "booking_id": ref_code,
        "service_or_product": service,
        "preferred_slot": slot,
        "status": "scheduled",
        "customer_email": customer_email,
        "email_status": email_res.get("status"),
        "email_sent": bool(email_res.get("sent")),
        "email_setup_required": bool(email_res.get("setup_required")),
        "email_notice": email_res.get("message", ""),
    }


async def execute_lifecycle_tool(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    conversation_id: UUID,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    handler = LIFECYCLE_HANDLERS.get(tool_name)
    if handler is None:
        return {"error": f"Unknown lifecycle tool: {tool_name}"}
    res = await handler(db, tenant_id, agent_id, conversation_id, arguments)
    return {"plugin_id": "ai_lifecycle", "tool_name": tool_name, "result": res}
