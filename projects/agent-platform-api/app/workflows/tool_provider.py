"""Workflow Action ToolProvider adapter.

Exposes active tenant Flows as tools through the common `ToolProvider` contract
without creating a static dependency from `app.tools` to `app.workflows`.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.rbac import record_audit_event
from app.database.models import Flow, FlowRun
from app.llm.base import ToolSpec
from app.tools.contracts import RegisteredToolBinding, ToolExecutionContext, ToolProvider
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class WorkflowActionToolProvider(ToolProvider):
    """ToolProvider adapter that exposes active tenant workflows as callable tools."""

    provider_kind = "workflow_action"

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
        flow_res = await db.execute(
            select(Flow).where(
                Flow.tenant_id == tenant_id,
                Flow.is_active.is_(True),
                Flow.audience_role.in_(["all", audience_role]),
            )
        )
        for fl in flow_res.scalars().all():
            wf_name = f"workflow__{fl.id.hex[:8]}"
            bindings[wf_name] = RegisteredToolBinding(
                spec=ToolSpec(
                    name=wf_name,
                    description=f"[Workflow] {fl.name}: {fl.description}".strip(),
                    parameters_schema={
                        "type": "object",
                        "properties": {"input_text": {"type": "string"}},
                        "required": [],
                    },
                ),
                kind="workflow_action",
                raw_tool_name=fl.name,
                flow_id=fl.id,
                risk_level="write",
                timeout_sec=30.0,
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
        from app.workflows.flow_engine import execute_flow_graph, resume_flow_run

        if not binding.flow_id:
            return {"error": "Workflow binding missing flow_id"}

        flow = await db.get(Flow, binding.flow_id)
        if flow is None or flow.tenant_id != ctx.tenant_id or not flow.is_active:
            return {"error": f"Workflow '{binding.raw_tool_name}' not found or inactive for tenant"}

        resume_id = arguments.get("resume_flow_run_id")
        if resume_id:
            existing_run = await db.get(FlowRun, UUID(str(resume_id)))
            if existing_run is None or existing_run.tenant_id != ctx.tenant_id or existing_run.flow_id != flow.id:
                return {"error": "FlowRun not found for resume"}
            flow_run = await resume_flow_run(db, flow=flow, run=existing_run, override_state=arguments)
        else:
            flow_run = await execute_flow_graph(db, flow=flow, initial_state=dict(arguments))

        await record_audit_event(
            db,
            tenant_id=ctx.tenant_id,
            actor_user_id=None,
            action="capability.workflow_executed",
            target_type="flow_run",
            target_id=str(flow_run.id),
            details={"flow_id": str(flow.id), "status": flow_run.status},
        )
        return {
            "status": flow_run.status,
            "flow_id": str(flow.id),
            "flow_run_id": str(flow_run.id),
            "flow_name": binding.raw_tool_name,
            "current_node_id": flow_run.current_node_id,
            "state": flow_run.state_json,
            "steps_executed": len(flow_run.steps_trace_json or []),
            "waiting_approval": flow_run.status == "waiting_approval",
        }


class RegisteredFlowActionToolProvider(ToolProvider):
    """ToolProvider adapter exposing registered workflow actions (commerce:*, growth:*, custom)."""

    provider_kind = "flow_action"

    def matches_action(self, tool_name: str) -> bool:
        from app.workflows.action_registry import list_registered_flow_actions

        reg = list_registered_flow_actions()
        low = (tool_name or "").strip().lower()
        return low in reg.get("exact", []) or any(low.startswith(p) for p in reg.get("prefixes", []))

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
        from app.workflows.action_registry import list_registered_flow_actions

        actions = list_registered_flow_actions()
        bindings: dict[str, RegisteredToolBinding] = {}
        for name in actions.get("exact", []):
            bindings[name] = RegisteredToolBinding(
                spec=ToolSpec(name=name, description=f"Registered flow action '{name}'", parameters_schema={}),
                kind="flow_action",
                raw_tool_name=name,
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
        from app.workflows.action_registry import dispatch_registered_flow_action

        out = await dispatch_registered_flow_action(
            db,
            tenant_id=ctx.tenant_id,
            action_name=binding.raw_tool_name,
            arguments=arguments,
        )
        if out is None:
            return {"error": f"Registered flow action '{binding.raw_tool_name}' not found"}
        return {"tool_name": binding.raw_tool_name, "source": "action_registry", "status": "success", "result": out}
