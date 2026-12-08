"""Independent MCP ToolProvider adapter.

Wraps MCP discovery and governance invocation behind the platform's common
`ToolProvider` contract so Agent Runtime, Tool Registry, and Workflow Engine
never depend on MCP internals.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.rbac import record_audit_event
from app.database.models import AgentScheduleConfig, McpConnection
from app.llm.base import ToolSpec
from app.mcp.hub import invoke_mcp_with_governance, mcp_fq_tool_name
from app.tools.contracts import RegisteredToolBinding, ToolExecutionContext, ToolProvider
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _fetch_allowed_tools(db: AsyncSession, *, tenant_id: UUID, agent_id: UUID) -> set[str]:
    allowed_raw = (
        await db.execute(
            select(AgentScheduleConfig.allowed_tool_names_json).where(
                AgentScheduleConfig.agent_id == agent_id,
                AgentScheduleConfig.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    return {str(x) for x in (allowed_raw or []) if x}


class McpToolProvider(ToolProvider):
    """ToolProvider adapter exposing active tenant MCP server tools."""

    provider_kind = "mcp"

    async def discover_tools(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        audience_role: str = "all",
        allowed_set: set[str] | None = None,
        respect_agent_allowlist: bool = True,
        existing_bindings: dict[str, RegisteredToolBinding] | None = None,
    ) -> dict[str, RegisteredToolBinding]:
        bindings: dict[str, RegisteredToolBinding] = {}
        eff_allowed = allowed_set if allowed_set is not None else await _fetch_allowed_tools(
            db, tenant_id=tenant_id, agent_id=agent_id
        )

        mcp_res = await db.execute(
            select(McpConnection).where(
                McpConnection.tenant_id == tenant_id,
                McpConnection.status == "active",
            )
        )
        for mcp_conn in mcp_res.scalars().all():
            if mcp_conn.circuit_state == "open":
                continue
            policies = mcp_conn.tool_policies_json or {}
            for m_tool in mcp_conn.discovered_tools_json or []:
                t_name = str(m_tool.get("name", ""))
                if not t_name:
                    continue
                pol = policies.get(t_name) or {}
                if pol.get("enabled") is False or pol.get("permission") == "restricted":
                    continue
                if pol.get("status") in {"pending_review", "rejected", "disabled"}:
                    continue
                allowed_agents = pol.get("allowed_agents")
                if isinstance(allowed_agents, list) and allowed_agents and str(agent_id) not in {str(x) for x in allowed_agents}:
                    continue
                allowed_roles = pol.get("allowed_roles")
                if (
                    isinstance(allowed_roles, list)
                    and allowed_roles
                    and audience_role != "all"
                    and audience_role not in {str(x) for x in allowed_roles}
                ):
                    continue
                fq_name = mcp_fq_tool_name(mcp_conn.id, t_name)
                if respect_agent_allowlist and (
                    not eff_allowed or (fq_name not in eff_allowed and t_name not in eff_allowed)
                ):
                    continue
                bindings[fq_name] = RegisteredToolBinding(
                    spec=ToolSpec(
                        name=fq_name,
                        description=f"[{mcp_conn.name}] {m_tool.get('description', '')}".strip(),
                        parameters_schema=m_tool.get("input_schema") or {"type": "object", "properties": {}},
                    ),
                    kind="mcp",
                    raw_tool_name=t_name,
                    mcp_conn=mcp_conn,
                    risk_level=str(pol.get("permission") or "read"),
                    requires_confirmation=bool(pol.get("requires_confirmation", False)),
                    timeout_sec=15.0,
                    cost_estimate_inr=0.01,
                )
        return bindings

    async def execute_tool(
        self,
        db: AsyncSession,
        *,
        ctx: ToolExecutionContext,
        binding: RegisteredToolBinding,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        conn = binding.mcp_conn
        if conn is None:
            return {"is_error": True, "error": "Missing MCP connection for tool binding."}
        if conn.tenant_id is not None and conn.tenant_id != ctx.tenant_id:
            return {"is_error": True, "error": "Cross-tenant MCP invocation denied."}
        pol = (conn.tool_policies_json or {}).get(binding.raw_tool_name) or {}
        if pol.get("enabled") is False or pol.get("permission") == "restricted":
            return {"is_error": True, "error": f"MCP tool '{binding.raw_tool_name}' is disabled or restricted."}
        pol_agents = pol.get("allowed_agents")
        if isinstance(pol_agents, list) and pol_agents and ctx.agent_id and str(ctx.agent_id) not in {str(x) for x in pol_agents}:
            return {"is_error": True, "error": f"Agent is not authorized to call MCP tool '{binding.raw_tool_name}'."}
        pol_roles = pol.get("allowed_roles")
        if (
            isinstance(pol_roles, list)
            and pol_roles
            and ctx.caller_role != "all"
            and ctx.caller_role not in {str(x) for x in pol_roles}
        ):
            return {"is_error": True, "error": f"Role '{ctx.caller_role}' is not authorized to call MCP tool '{binding.raw_tool_name}'."}

        if ctx.respect_agent_allowlist and ctx.agent_id is not None:
            allowed_set = await _fetch_allowed_tools(db, tenant_id=ctx.tenant_id, agent_id=ctx.agent_id)
            if not allowed_set or (binding.spec.name not in allowed_set and binding.raw_tool_name not in allowed_set):
                return {"is_error": True, "error": f"Agent is not authorized to call MCP tool '{binding.raw_tool_name}'."}

        res = await invoke_mcp_with_governance(
            db,
            conn=conn,
            kind="tool",
            target_name=binding.raw_tool_name,
            arguments=arguments,
            confirmed=ctx.server_approved,
            caller_role=ctx.caller_role,
            caller_tenant_id=ctx.tenant_id,
        )
        await record_audit_event(
            db,
            tenant_id=ctx.tenant_id,
            actor_user_id=None,
            action="capability.mcp_executed",
            target_type="mcp_connection",
            target_id=f"{conn.id}:{binding.raw_tool_name}",
            details={"caller_role": ctx.caller_role, "is_error": bool(res.get("is_error"))},
        )
        return {"mcp_server": conn.name, "tool_name": binding.raw_tool_name, "result": res}
