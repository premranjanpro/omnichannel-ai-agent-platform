from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AuditLog, LeadRecord
from app.llm.base import ToolSpec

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
    lead = await _get_or_create_lead(
        db, tenant_id=tenant_id, agent_id=agent_id, conversation_id=conversation_id, args=args
    )
    lead.intent_type = "appointment"
    lead.status = "scheduled"
    service = str(args.get("service_or_product") or "Service")
    slot = str(args.get("preferred_slot") or "Next available slot")
    lead.metadata_json = {
        **(lead.metadata_json or {}),
        "service_or_product": service,
        "preferred_slot": slot,
        "amount_inr": args.get("amount_inr"),
    }
    await db.flush()
    return {
        "booking_id": str(lead.id)[:8].upper(),
        "service_or_product": service,
        "preferred_slot": slot,
        "status": "scheduled",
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
