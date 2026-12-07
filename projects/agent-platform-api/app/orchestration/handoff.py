from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ApiTool, AuditLog, Conversation
from app.tools.effects import ToolStatus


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
