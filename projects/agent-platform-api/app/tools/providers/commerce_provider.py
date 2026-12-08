"""Built-in Commerce & Rules ToolProvider adapter."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.rbac import record_audit_event
from app.database.models import BusinessRule, CatalogItem
from app.tools.commerce_tools import COMMERCE_TOOL_SPECS, execute_commerce_tool
from app.tools.contracts import RegisteredToolBinding, ToolExecutionContext, ToolProvider
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class BuiltinCommerceToolProvider(ToolProvider):
    provider_kind = "builtin_commerce"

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
        has_commerce = (
            (
                await db.execute(
                    select(CatalogItem.id).where(CatalogItem.tenant_id == tenant_id, CatalogItem.is_active.is_(True)).limit(1)
                )
            ).scalar_one_or_none()
            is not None
            or (
                await db.execute(
                    select(BusinessRule.id).where(BusinessRule.tenant_id == tenant_id, BusinessRule.is_active.is_(True)).limit(1)
                )
            ).scalar_one_or_none()
            is not None
        )
        if has_commerce:
            for c_spec in COMMERCE_TOOL_SPECS:
                if c_spec.name not in existing:
                    bindings[c_spec.name] = RegisteredToolBinding(
                        spec=c_spec,
                        kind="builtin_commerce",
                        raw_tool_name=c_spec.name,
                        risk_level="write" if c_spec.name == "create_and_send_quotation" else "read",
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
        res = await execute_commerce_tool(
            db,
            tenant_id=ctx.tenant_id,
            tool_name=binding.raw_tool_name,
            arguments=arguments,
        )
        await record_audit_event(
            db,
            tenant_id=ctx.tenant_id,
            actor_user_id=None,
            action="capability.commerce_executed",
            target_type="commerce_tool",
            target_id=binding.raw_tool_name,
            details={"caller_role": ctx.caller_role, "blocked": bool(res.get("blocked"))},
        )
        return res
