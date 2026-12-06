import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing_cost.ledger import get_today_cost_inr, record_cost_entry
from app.database.models import Agent, AgentDelegationRule, AgentScheduleConfig, AuditLog
from app.llm.base import ChatMessage
from app.llm.factory import resolve_llm_from_config
from app.tools.discovery import discover_relevant_tools
from app.tools.unified_registry import collect_agent_tools, execute_unified_tool


@dataclass(frozen=True)
class SpecialistContract:
    """Formal governance contract for a specialist agent."""

    purpose: str
    allowed_tools: list[str] = field(default_factory=list)
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    max_cost_inr: float = 50.0
    escalation_rule: str = "escalate_to_human_on_failure"


async def delegate_task_to_specialist(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    source_agent_id: UUID,
    target_slug: str,
    task_brief: str,
    customer_context: str = "",
    conversation_id: UUID | None = None,
    depth: int = 0,
    contract: SpecialistContract | None = None,
) -> dict[str, Any]:
    """Delegate a sub-task to a specialist agent with contract, role-scoped tools, budget, and depth guard."""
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

    sched_cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == target.id))
    ).scalar_one_or_none()
    if contract is not None:
        spent_today = await get_today_cost_inr(db, tenant_id=tenant_id, agent_id=target.id)
        if spent_today >= contract.max_cost_inr:
            return {
                "delegated": False,
                "error": f"Specialist '{target.name}' daily budget ({contract.max_cost_inr} INR) exceeded.",
                "escalation_rule": contract.escalation_rule,
            }
    max_steps = min(4, sched_cfg.max_actions_per_run if sched_cfg and sched_cfg.max_actions_per_run else 3)

    # Gather ONLY the specialist agent's own allowed tools (strict boundary enforcement)
    bindings = await collect_agent_tools(
        db, tenant_id=tenant_id, agent_id=target.id, audience_role="all"
    )
    if sched_cfg and sched_cfg.allowed_tool_names_json:
        allowed = set(sched_cfg.allowed_tool_names_json)
        bindings = {k: v for k, v in bindings.items() if k in allowed}
    tool_specs = discover_relevant_tools(task_brief, bindings, top_k=8)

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
                f"You are executing a delegated internal sub-task for the coordinator agent. "
                f"Use your assigned tools if needed and return a concise, factual result."
            ),
        ),
        ChatMessage(
            role="user",
            content=f"Task Brief: {task_brief}\nCustomer Context: {customer_context or 'N/A'}",
        ),
    ]

    total_in = 0
    total_out = 0
    final_content = ""
    actions_taken: list[dict[str, Any]] = []

    for _ in range(max_steps):
        res = await provider.generate_with_tools(
            messages, model=resolved_model, tools=tool_specs, temperature=target.temperature
        )
        total_in += res.input_tokens
        total_out += res.output_tokens
        if not res.tool_calls:
            final_content = res.content
            break
        for tc in res.tool_calls:
            binding = bindings.get(tc.name)
            if binding is None:
                t_out: dict[str, Any] = {"error": f"Specialist '{target.slug}' is not permitted to use '{tc.name}'"}
            else:
                t_out = await execute_unified_tool(
                    db,
                    tenant_id=tenant_id,
                    agent_id=target.id,
                    conversation_id=conversation_id or target.id,
                    binding=binding,
                    arguments=tc.arguments or {},
                )
            actions_taken.append({"tool_name": tc.name, "result": t_out})
            messages.append(
                ChatMessage(
                    role="tool",
                    tool_call_id=tc.id,
                    name=tc.name,
                    content=json.dumps(t_out, default=str),
                )
            )
    else:
        final_content = "Specialist completed delegated tool steps."

    await record_cost_entry(
        db,
        tenant_id=tenant_id,
        agent_id=target.id,
        model_tier="deep",
        model_id=res.model,
        input_tokens=total_in,
        output_tokens=total_out,
    )
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            action="agent.task_delegated",
            target_type="agent",
            target_id=str(target.id),
            details_json={
                "source_agent_id": str(source_agent_id),
                "target_slug": target.slug,
                "task_brief": task_brief[:240],
                "tools_used": [a["tool_name"] for a in actions_taken],
            },
        )
    )
    await db.commit()

    return {
        "delegated": True,
        "specialist_name": target.name,
        "specialist_slug": target.slug,
        "model_used": res.model,
        "actions_taken": actions_taken,
        "result": final_content,
    }
