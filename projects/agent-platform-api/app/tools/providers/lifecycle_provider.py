"""Built-in AI Lifecycle ToolProvider adapter."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.tools.contracts import RegisteredToolBinding, ToolExecutionContext, ToolProvider
from app.tools.lifecycle_tools import LIFECYCLE_TOOL_SPECS, execute_lifecycle_tool
from sqlalchemy.ext.asyncio import AsyncSession


class BuiltinLifecycleToolProvider(ToolProvider):
    provider_kind = "builtin_lifecycle"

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
        existing = existing_bindings or {}
        has_openapi_booking = any(
            b.kind == "openapi"
            and any(k in b.raw_tool_name.lower() for k in ("book", "appointment", "order", "reserve"))
            for b in existing.values()
        )
        is_admin_audience = audience_role.lower() in {"admin", "operator"}
        for spec in LIFECYCLE_TOOL_SPECS:
            if spec.name == "book_appointment_or_service" and (has_openapi_booking or is_admin_audience):
                continue
            if spec.name not in existing:
                bindings[spec.name] = RegisteredToolBinding(
                    spec=spec,
                    kind="builtin_lifecycle",
                    raw_tool_name=spec.name,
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
        return await execute_lifecycle_tool(
            db,
            tenant_id=ctx.tenant_id,
            agent_id=ctx.agent_id,
            conversation_id=ctx.conversation_id,
            tool_name=binding.raw_tool_name,
            arguments=arguments,
        )
