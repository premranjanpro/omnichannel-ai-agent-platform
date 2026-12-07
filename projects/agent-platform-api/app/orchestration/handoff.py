from enum import Enum
from typing import Any
from uuid import UUID

from app.database.models import ApiTool, AuditLog, Conversation
from app.tools.effects import ToolStatus
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class HandoffReason(str, Enum):
    LOW_CONFIDENCE = "low_confidence"
    TOOL_FAILED = "tool_failed"
    POLICY_BLOCK = "policy_block"
    OWNER_REQUESTED = "owner_requested"
    COMPLAINT = "complaint"
    UNAVAILABLE_CAPABILITY = "unavailable_capability"


_REASON_TARGET_ROLE: dict[HandoffReason, str] = {
    HandoffReason.COMPLAINT: "manager",
    HandoffReason.POLICY_BLOCK: "admin",
    HandoffReason.TOOL_FAILED: "operator",
    HandoffReason.LOW_CONFIDENCE: "operator",
    HandoffReason.OWNER_REQUESTED: "operator",
    HandoffReason.UNAVAILABLE_CAPABILITY: "operator",
}


async def trigger_human_handoff(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    conversation: Conversation,
    reason: HandoffReason,
    summary: str,
    attempted_steps: list[dict[str, Any]] | None = None,
    user_role: str = "customer",
) -> dict[str, Any]:
    """Transition a conversation to human_handoff with structured routing and audit trail."""
    target_role = _REASON_TARGET_ROLE.get(reason, "operator")
    conversation.status = "human_handoff"
    payload = {
        "conversation_id": str(conversation.id),
        "reason": reason.value,
        "target_role": target_role,
        "user_role": user_role,
        "summary": summary[:600],
        "attempted_steps": list(attempted_steps or [])[:10],
    }
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=None,
            action="orchestration.human_handoff",
            target_type="conversation",
            target_id=str(conversation.id),
            details_json=payload,
        )
    )
    await db.flush()
    return payload


async def resolve_human_handoff(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    conversation: Conversation,
    actor_user_id: UUID | None,
    resolution_note: str,
    resume_ai: bool = True,
    approved_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record a human operator's resolution checkpoint and safely resume AI or close the handoff."""
    from app.database.models import Message

    next_status = "ai_active" if resume_ai else "resolved"
    conversation.status = next_status
    overrides = dict(approved_overrides or {})
    checkpoint_text = (
        f"[Human Resolution Checkpoint] Operator Note: {resolution_note.strip()}"
        + (f" | Approved Overrides: {overrides}" if overrides else "")
    )
    checkpoint_msg = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        role="system",
        content=checkpoint_text,
        provider="human_resolution",
        model="checkpoint",
        metadata_json={"resolution_note": resolution_note.strip(), "approved_overrides": overrides, "resume_ai": resume_ai},
    )
    db.add(checkpoint_msg)
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="orchestration.handoff_resolved",
            target_type="conversation",
            target_id=str(conversation.id),
            details_json={"next_status": next_status, "resolution_note": resolution_note[:400], "approved_overrides": overrides},
        )
    )
    await db.flush()
    return {
        "conversation_id": str(conversation.id),
        "status": next_status,
        "checkpoint_message_id": str(checkpoint_msg.id),
        "resume_ai": resume_ai,
        "approved_overrides": overrides,
    }


async def find_alternative_capability(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    failed_tool_name: str,
    capability_group: str,
) -> ApiTool | None:
    """Find an alternative approved ApiTool in the same capability_group after a tool failure."""
    if not capability_group or capability_group == "general":
        return None
    row = (
        await db.execute(
            select(ApiTool)
            .where(
                ApiTool.tenant_id == tenant_id,
                ApiTool.capability_group == capability_group,
                ApiTool.status == ToolStatus.APPROVED.value,
                ApiTool.name != failed_tool_name,
            )
            .order_by(ApiTool.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return row
