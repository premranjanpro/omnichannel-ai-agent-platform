"""Central Tool Execution Service.

Coordinates capability authorization (`app.tools.authorization`) and provider
execution (`ToolProviderRegistry`) behind one uniform contract.
"""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from app.tools.authorization import authorize_capability_execution
from app.tools.contracts import (
    RegisteredToolBinding,
    ToolExecutionContext,
    normalize_tool_execution_result,
)
from app.tools.registry import ensure_default_tool_providers, get_tool_provider
from sqlalchemy.ext.asyncio import AsyncSession


async def authorize_and_execute_capability(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID | None,
    conversation_id: UUID | None,
    binding: RegisteredToolBinding,
    arguments: dict[str, Any],
    caller_role: str = "operator",
    server_approved: bool = False,
    approval_request_id: UUID | None = None,
    approval_payload_hash: str | None = None,
    idempotency_key: str | None = None,
    dry_run: bool = False,
    transport: Any | None = None,
    respect_agent_allowlist: bool = True,
    execution_scope: str = "agent",
    agent_allowed_tools: set[str] | None = None,
    workflow_allowed_capabilities: set[str] | None = None,
) -> dict[str, Any]:
    """Central authorization, rate-limit, approval, and execution boundary for ALL capability types."""
    ensure_default_tool_providers()

    clean_args = {k: v for k, v in (arguments or {}).items() if k != "_confirmed"}
    auth_out = await authorize_capability_execution(
        db,
        tenant_id=tenant_id,
        binding=binding,
        clean_args=clean_args,
        caller_role=caller_role,
        server_approved=server_approved,
        approval_request_id=approval_request_id,
        approval_payload_hash=approval_payload_hash,
        dry_run=dry_run,
        execution_scope=execution_scope,
        agent_allowed_tools=agent_allowed_tools,
        workflow_allowed_capabilities=workflow_allowed_capabilities,
    )
    if not auth_out.allowed:
        return normalize_tool_execution_result(
            auth_out.early_response or {"error": "Capability authorization denied"},
            provider_kind=binding.kind,
            tool_name=binding.spec.name,
        )

    provider = get_tool_provider(binding.kind)
    if provider is None:
        return normalize_tool_execution_result(
            {"error": f"Tool provider '{binding.kind}' is not registered or is disabled"},
            provider_kind=binding.kind,
            tool_name=binding.spec.name,
        )

    ctx = ToolExecutionContext(
        tenant_id=tenant_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        caller_role=caller_role,
        server_approved=auth_out.effective_confirmed,
        approval_request_id=approval_request_id,
        approval_payload_hash=auth_out.approval_payload_hash,
        idempotency_key=idempotency_key,
        dry_run=dry_run,
        transport=transport,
        respect_agent_allowlist=respect_agent_allowlist,
        execution_scope=execution_scope,
        workflow_allowed_capabilities=workflow_allowed_capabilities,
    )
    exec_args = arguments if binding.kind == "builtin_lifecycle" else clean_args
    t0 = time.monotonic()
    raw_result = await provider.execute_tool(db, ctx=ctx, binding=binding, arguments=exec_args)
    duration_ms = int((time.monotonic() - t0) * 1000)
    return normalize_tool_execution_result(
        raw_result,
        provider_kind=binding.kind,
        tool_name=binding.spec.name,
        duration_ms=duration_ms,
    )


async def execute_unified_tool(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID | None,
    conversation_id: UUID | None,
    binding: RegisteredToolBinding,
    arguments: dict[str, Any],
    caller_role: str = "operator",
    server_approved: bool = False,
    approval_request_id: UUID | None = None,
    approval_payload_hash: str | None = None,
    idempotency_key: str | None = None,
    dry_run: bool = False,
    transport: Any | None = None,
    respect_agent_allowlist: bool = True,
    execution_scope: str = "agent",
    agent_allowed_tools: set[str] | None = None,
    workflow_allowed_capabilities: set[str] | None = None,
) -> dict[str, Any]:
    """Execute any capability through the central authorize_and_execute_capability boundary."""
    return await authorize_and_execute_capability(
        db,
        tenant_id=tenant_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        binding=binding,
        arguments=arguments,
        caller_role=caller_role,
        server_approved=server_approved,
        approval_request_id=approval_request_id,
        approval_payload_hash=approval_payload_hash,
        idempotency_key=idempotency_key,
        dry_run=dry_run,
        transport=transport,
        respect_agent_allowlist=respect_agent_allowlist,
        execution_scope=execution_scope,
        agent_allowed_tools=agent_allowed_tools,
        workflow_allowed_capabilities=workflow_allowed_capabilities,
    )


__all__ = ["authorize_and_execute_capability", "execute_unified_tool"]
