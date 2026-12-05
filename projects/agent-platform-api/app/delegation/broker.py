from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing_cost.ledger import record_cost_entry
from app.database.models import Agent, AgentDelegationRule, AuditLog
from app.llm.base import ChatMessage
from app.llm.factory import resolve_llm_from_config


async def delegate_task_to_specialist(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    source_agent_id: UUID,
    target_slug: str,
    task_brief: str,
    customer_context: str = "",
    depth: int = 0,
) -> dict[str, Any]:
    """Delegate a complex sub-task from Public Agent to an internal specialist agent with depth guard."""
    if depth >= 2:
        return {
            "delegated": False,
            "error": "Maximum delegation depth (2) reached to prevent agent loops.",
        }

    target = (
        await db.execute(
            select(Agent).where(
                Agent.tenant_id == tenant_id,
                Agent.slug == target_slug,
                Agent.status == "active",
            )
        )
    ).scalar_one_or_none()
    if target is None:
        return {
            "delegated": False,
            "error": f"Specialist agent '{target_slug}' not found or inactive in this tenant.",
        }

    rule = (
        await db.execute(
            select(AgentDelegationRule).where(
                AgentDelegationRule.tenant_id == tenant_id,
                AgentDelegationRule.source_agent_id == source_agent_id,
                AgentDelegationRule.target_agent_id == target.id,
            )
        )
    ).scalar_one_or_none()
    if rule is not None and not rule.is_active:
        return {"delegated": False, "error": f"Delegation to '{target.name}' is currently disabled."}
    if rule is not None and depth >= rule.max_depth:
        return {"delegated": False, "error": f"Depth limit ({rule.max_depth}) reached for '{target.name}'."}

    provider, resolved_model, _scope = await resolve_llm_from_config(
        db,
        model_config_id=target.model_config_id,
        fallback_provider=target.llm_provider,
        fallback_model=target.llm_model,
    )
    messages = [
        ChatMessage(
            role="system",
            content=(
                f"{target.system_prompt}\n"
                f"You are executing a delegated internal sub-task for the customer-facing agent. "
                f"Return a concise, actionable result."
            ),
        ),
        ChatMessage(
            role="user",
            content=f"Task Brief: {task_brief}\nCustomer Context: {customer_context or 'N/A'}",
        ),
    ]
    res = await provider.generate_with_tools(
        messages, model=resolved_model, tools=[], temperature=target.temperature
    )
    await record_cost_entry(
        db,
        tenant_id=tenant_id,
        agent_id=target.id,
        model_tier="deep",
        model_id=resolved_model,
        input_tokens=res.input_tokens,
        output_tokens=res.output_tokens,
    )
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=None,
            action="agent.task_delegated",
            target_type="agent",
            target_id=str(target.id),
            details_json={"source_agent_id": str(source_agent_id), "target_slug": target_slug, "depth": depth + 1},
        )
    )
    await db.flush()
    return {
        "delegated": True,
        "specialist_name": target.name,
        "specialist_slug": target.slug,
        "depth": depth + 1,
        "result": res.content,
    }
