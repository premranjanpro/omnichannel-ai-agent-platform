"""Structured per-conversation Working Memory (collected slots, active quote/lead, pending goal).

Keeps multi-turn business conversations sharp across 15+ turns without relying solely on raw
chat history. Stored cleanly as a lightweight system checkpoint / state dict so ANY pluggable
Brain engine can read and update it without schema lock-in.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.database.models import Message
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

_MEMORY_TAG = "__working_memory__"


def empty_working_memory() -> dict[str, Any]:
    return {
        "collected_slots": {},
        "active_lead_id": None,
        "active_quotation_id": None,
        "active_quote_number": None,
        "campaign_code": None,
        "pending_goal": "",
        "updated_at": datetime.now(UTC).isoformat(),
    }


def merge_working_memory(
    current: dict[str, Any] | None,
    *,
    slots: dict[str, Any] | None = None,
    active_lead_id: str | None = None,
    active_quotation_id: str | None = None,
    active_quote_number: str | None = None,
    campaign_code: str | None = None,
    pending_goal: str | None = None,
) -> dict[str, Any]:
    """Deterministically merge newly extracted slots & business IDs into working memory."""
    mem = empty_working_memory()
    if isinstance(current, dict):
        mem.update({k: v for k, v in current.items() if k in mem})
        if isinstance(current.get("collected_slots"), dict):
            mem["collected_slots"] = dict(current["collected_slots"])

    if isinstance(slots, dict):
        for k, v in slots.items():
            if v is not None and v != "":
                mem["collected_slots"][str(k)] = v

    if active_lead_id:
        mem["active_lead_id"] = str(active_lead_id)
    if active_quotation_id:
        mem["active_quotation_id"] = str(active_quotation_id)
    if active_quote_number:
        mem["active_quote_number"] = str(active_quote_number)
    if campaign_code:
        mem["campaign_code"] = str(campaign_code)
    if pending_goal is not None and pending_goal.strip():
        mem["pending_goal"] = pending_goal.strip()[:240]

    mem["updated_at"] = datetime.now(UTC).isoformat()
    return mem


async def load_conversation_working_memory(
    db: AsyncSession,
    *,
    conversation_id: UUID,
) -> dict[str, Any]:
    """Load the latest structured working memory snapshot for a conversation."""
    row = (
        await db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.role == "system",
                Message.content == _MEMORY_TAG,
            )
            .order_by(desc(Message.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None or not isinstance(row.metadata_json, dict):
        return empty_working_memory()
    return merge_working_memory(row.metadata_json.get("working_memory"))


async def save_conversation_working_memory(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    conversation_id: UUID,
    memory: dict[str, Any],
) -> dict[str, Any]:
    """Upsert the structured working memory checkpoint for a conversation."""
    existing = (
        await db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.role == "system",
                Message.content == _MEMORY_TAG,
            )
            .order_by(desc(Message.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        meta = dict(existing.metadata_json or {})
        meta["working_memory"] = memory
        existing.metadata_json = meta
    else:
        db.add(
            Message(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                role="system",
                content=_MEMORY_TAG,
                metadata_json={"working_memory": memory, "hidden_from_user": True},
            )
        )
    await db.flush()
    return memory


def format_working_memory_prompt(memory: dict[str, Any] | None) -> str:
    """Render concise structured working memory block for injection into any Brain's system prompt."""
    if not isinstance(memory, dict):
        return ""
    lines: list[str] = []
    slots = memory.get("collected_slots") or {}
    if isinstance(slots, dict) and slots:
        kv = ", ".join(f"{k}={v}" for k, v in list(slots.items())[:12])
        lines.append(f"- Collected Slots: {kv}")
    if memory.get("active_quote_number"):
        lines.append(f"- Active Quotation: {memory['active_quote_number']} (id={memory.get('active_quotation_id')})")
    if memory.get("active_lead_id"):
        lines.append(f"- Active Record/Lead ID: {memory['active_lead_id']}")
    if memory.get("campaign_code"):
        lines.append(f"- Attribution Campaign: {memory['campaign_code']}")
    if memory.get("pending_goal"):
        lines.append(f"- Pending Goal: {memory['pending_goal']}")
    if not lines:
        return ""
    return "[Structured Working Memory — Already Verified In This Session]\n" + "\n".join(lines)
