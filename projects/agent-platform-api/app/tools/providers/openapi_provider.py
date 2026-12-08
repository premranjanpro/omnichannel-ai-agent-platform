"""OpenAPI / REST ToolProvider adapter."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.database.models import AgentTool, ApiConnection, ApiTool
from app.llm.base import ToolSpec
from app.tools.contracts import RegisteredToolBinding, ToolExecutionContext, ToolProvider
from app.tools.event_hooks import dispatch_api_event_hooks
from app.tools.executor import execute_api_tool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class OpenAPIToolProvider(ToolProvider):
    provider_kind = "openapi"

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
        stmt = (
            select(ApiTool, ApiConnection)
            .join(ApiConnection, ApiConnection.id == ApiTool.connection_id)
            .where(
                ApiTool.tenant_id == tenant_id,
                ApiTool.status == "approved",
                ApiTool.audience_role.in_(["all", audience_role]),
            )
        )
        if respect_agent_allowlist:
            stmt = stmt.join(AgentTool, AgentTool.tool_id == ApiTool.id).where(AgentTool.agent_id == agent_id)
        else:
            assigned_ids = (
                await db.execute(select(AgentTool.tool_id).where(AgentTool.agent_id == agent_id))
            ).scalars().all()
            if assigned_ids:
                stmt = stmt.where(ApiTool.id.in_(set(assigned_ids)))
        api_res = await db.execute(stmt)
        for api_tool, api_conn in api_res.all():
            bindings[api_tool.name] = RegisteredToolBinding(
                spec=ToolSpec(
                    name=api_tool.name,
                    description=api_tool.description,
                    parameters_schema=api_tool.parameters_schema,
                ),
                kind="openapi",
                raw_tool_name=api_tool.name,
                api_tool=api_tool,
                api_conn=api_conn,
                output_schema=api_tool.example_output_json or None,
                risk_level=api_tool.risk_level,
                requires_confirmation=api_tool.requires_confirmation,
                timeout_sec=15.0,
                retry_policy="idempotent_get" if api_tool.http_method == "GET" else "none",
                idempotent=(api_tool.http_method == "GET"),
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
        if not binding.api_tool or not binding.api_conn:
            return {"error": "Unsupported tool binding"}
        run = await execute_api_tool(
            db,
            tenant_id=ctx.tenant_id,
            tool=binding.api_tool,
            connection=binding.api_conn,
            arguments=arguments,
            agent_id=ctx.agent_id,
            conversation_id=ctx.conversation_id,
            confirmed=ctx.server_approved,
            approval_payload_hash=ctx.approval_payload_hash,
            idempotency_key=ctx.idempotency_key,
            caller_role=ctx.caller_role,
            transport=ctx.transport,
        )
        outcome_key = "on_success" if run.status == "success" else "on_failure"
        hook_ctx = {
            **arguments,
            "conversation_id": ctx.conversation_id,
            "status": run.status,
            "result": run.data if isinstance(run.data, dict) else {"value": run.data},
        }
        event_out = await dispatch_api_event_hooks(
            db,
            tenant_id=ctx.tenant_id,
            tool=binding.api_tool,
            outcome_key=outcome_key,
            context=hook_ctx,
        )
        return {
            "tool_name": binding.raw_tool_name,
            "status": run.status,
            "http_status": run.http_status,
            "result": run.data,
            "event_notifications": event_out.get("dispatched", []),
            "ai_reaction_instruction": event_out.get("ai_reaction", ""),
        }

    async def diagnose_unavailable(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID | None,
        tool_name: str,
        audience_role: str = "all",
    ) -> str | None:
        """Return a specific permission/assignment reason if an approved OpenAPI tool exists but is unavailable to this agent."""
        api_tool = (
            await db.execute(
                select(ApiTool).where(
                    ApiTool.tenant_id == tenant_id,
                    ApiTool.name == tool_name,
                    ApiTool.status == "approved",
                )
            )
        ).scalar_one_or_none()
        if api_tool is None:
            return None
        if audience_role != "all" and api_tool.audience_role not in {"all", audience_role}:
            return f"Tool '{api_tool.name}' is not permitted for audience role '{audience_role}'"
        if agent_id is not None:
            assigned_ids = (
                await db.execute(select(AgentTool.tool_id).where(AgentTool.agent_id == agent_id))
            ).scalars().all()
            if assigned_ids and api_tool.id not in set(assigned_ids):
                return f"Tool '{api_tool.name}' is not assigned to this agent"
        return None
