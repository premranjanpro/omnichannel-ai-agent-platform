"""Tool Provider Registry & Discovery Facade.

Registers, discovers, and resolves ToolProvider implementations without
containing any provider-specific business execution logic.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.database.models import AgentScheduleConfig
from app.llm.base import ToolSpec
from app.tools.commerce_tools import COMMERCE_TOOL_SPECS
from app.tools.contracts import (
    RegisteredToolBinding,
    clear_tool_providers,
    defaults_initialized,
    get_tool_provider,
    list_tool_providers,
    mark_defaults_initialized,
    register_tool_provider,
    unregister_tool_provider,
)
from app.tools.lifecycle_tools import LIFECYCLE_TOOL_SPECS
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _fetch_agent_allowed_tools(
    db: AsyncSession, *, tenant_id: UUID, agent_id: UUID
) -> set[str]:
    """Return the explicit tool allowlist for an agent (empty set = deny-by-default for restricted capabilities)."""
    allowed_raw = (
        await db.execute(
            select(AgentScheduleConfig.allowed_tool_names_json).where(
                AgentScheduleConfig.agent_id == agent_id,
                AgentScheduleConfig.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    return {str(x) for x in (allowed_raw or []) if x}


def ensure_default_tool_providers() -> None:
    """Composition-root helper registering all built-in and optional ToolProviders once."""
    if defaults_initialized():
        return
    mark_defaults_initialized(True)

    from app.tools.providers.commerce_provider import BuiltinCommerceToolProvider
    from app.tools.providers.lifecycle_provider import BuiltinLifecycleToolProvider
    from app.tools.providers.openapi_provider import OpenAPIToolProvider
    from app.tools.providers.payment_provider import BuiltinPaymentToolProvider
    from app.tools.providers.plugins_provider import PluginToolProvider

    for prov in (
        PluginToolProvider(),
        OpenAPIToolProvider(),
        BuiltinPaymentToolProvider(),
        BuiltinLifecycleToolProvider(),
        BuiltinCommerceToolProvider(),
    ):
        if get_tool_provider(prov.provider_kind) is None:
            register_tool_provider(prov)

    # Optional external providers register themselves via composition root
    try:
        from app.mcp.tool_provider import McpToolProvider

        if get_tool_provider("mcp") is None:
            register_tool_provider(McpToolProvider())
    except ImportError:
        pass

    try:
        from app.workflows.tool_provider import RegisteredFlowActionToolProvider, WorkflowActionToolProvider

        if get_tool_provider("workflow_action") is None:
            register_tool_provider(WorkflowActionToolProvider())
        if get_tool_provider("flow_action") is None:
            register_tool_provider(RegisteredFlowActionToolProvider())
    except ImportError:
        pass


async def collect_agent_tools(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    audience_role: str = "all",
    include_workflows: bool = False,
    respect_agent_allowlist: bool = True,
    role_limits: dict[str, Any] | None = None,
) -> dict[str, RegisteredToolBinding]:
    """Gather all enabled tools across registered ToolProviders for an agent."""
    ensure_default_tool_providers()
    bindings: dict[str, RegisteredToolBinding] = {}
    allowed_set = await _fetch_agent_allowed_tools(db, tenant_id=tenant_id, agent_id=agent_id)

    ordered_kinds = [
        "plugin",
        "openapi",
        "mcp",
        "builtin_payment",
        "builtin_lifecycle",
        "builtin_commerce",
    ]
    if include_workflows:
        ordered_kinds.append("workflow_action")
    for extra in list_tool_providers():
        if extra not in ordered_kinds and extra not in {"workflow_action", "flow_action"}:
            ordered_kinds.append(extra)

    for kind in ordered_kinds:
        provider = get_tool_provider(kind)
        if provider is None:
            continue
        discovered = await provider.discover_tools(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            audience_role=audience_role,
            allowed_set=allowed_set,
            respect_agent_allowlist=respect_agent_allowlist,
            existing_bindings=bindings,
        )
        for name, binding in discovered.items():
            if name not in bindings:
                bindings[name] = binding

    if respect_agent_allowlist and allowed_set:
        lifecycle_names = {s.name for s in LIFECYCLE_TOOL_SPECS}
        commerce_names = {s.name for s in COMMERCE_TOOL_SPECS}
        explicit_lifecycle_filter = bool(allowed_set & lifecycle_names)
        explicit_commerce_filter = bool(allowed_set & commerce_names)
        bindings = {
            name: b
            for name, b in bindings.items()
            if (b.kind == "builtin_lifecycle" and not explicit_lifecycle_filter)
            or (b.kind == "builtin_commerce" and not explicit_commerce_filter)
            or name in allowed_set
            or (b.raw_tool_name and b.raw_tool_name in allowed_set)
            or (b.kind == "plugin" and b.plugin_id and f"{b.plugin_id}:*" in allowed_set)
        }

    # Enforce active TenantRole limits strictly on chat/runtime tool discovery
    if role_limits:
        can_delete = role_limits.get("can_delete_records", False)
        allowed_risks = {str(r).lower() for r in (role_limits.get("allowed_tool_risk_levels") or ["read", "write"])}
        max_pay = role_limits.get("max_payment_inr")
        filtered: dict[str, RegisteredToolBinding] = {}
        for name, b in bindings.items():
            r_lvl = (b.risk_level or "read").lower()
            if not can_delete and (r_lvl in {"destructive", "delete"} or "delete" in (b.raw_tool_name or name).lower()):
                continue
            if r_lvl in {"destructive", "high", "admin"} and "admin" not in allowed_risks and "destructive" not in allowed_risks:
                continue
            if r_lvl in {"write", "medium"} and not ({"write", "admin"} & allowed_risks):
                continue
            if b.kind == "builtin_payment" and max_pay == 0:
                continue
            filtered[name] = b
        bindings = filtered

    return bindings


def mcp_fq_tool_name(server_id: UUID | str, tool_name: str) -> str:
    """Collision-free federated tool identifier format (kept for backward compatibility)."""
    short_id = str(server_id).replace("-", "")[:8]
    return f"mcp__{short_id}__{tool_name}"


async def resolve_tool_for_execution(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID | None,
    tool_name: str,
    tool_source: str = "",
    audience_role: str = "all",
    respect_agent_allowlist: bool = False,
) -> RegisteredToolBinding | None:
    """Resolve a single tool binding across all registered ToolProviders."""
    ensure_default_tool_providers()
    clean_name = tool_name.split(":", 1)[1] if tool_name.startswith("mcp:") else tool_name

    flow_action_prov = get_tool_provider("flow_action")
    if (
        (not tool_source or tool_source == "flow_action")
        and flow_action_prov is not None
        and getattr(flow_action_prov, "matches_action", lambda _n: False)(tool_name)
    ):
        return RegisteredToolBinding(
            spec=ToolSpec(name=tool_name, description=f"Registered flow action '{tool_name}'", parameters_schema={}),
            kind="flow_action",
            raw_tool_name=tool_name,
        )

    if agent_id is None:
        return None

    all_bindings = await collect_agent_tools(
        db,
        tenant_id=tenant_id,
        agent_id=agent_id,
        audience_role=audience_role,
        respect_agent_allowlist=respect_agent_allowlist,
    )
    src = tool_source.strip().lower()
    return next(
        (
            b
            for b_key, b in all_bindings.items()
            if (not src or b.kind == src)
            and (
                b_key == tool_name
                or b_key == clean_name
                or b.raw_tool_name == tool_name
                or b.raw_tool_name == clean_name
            )
        ),
        None,
    )


async def resolve_tool_or_error(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID | None,
    tool_name: str,
    tool_source: str = "",
    audience_role: str = "all",
    respect_agent_allowlist: bool = False,
) -> tuple[RegisteredToolBinding | None, str | None]:
    """Resolve a tool binding or return a diagnostic error reason from registered ToolProviders."""
    binding = await resolve_tool_for_execution(
        db,
        tenant_id=tenant_id,
        agent_id=agent_id,
        tool_name=tool_name,
        tool_source=tool_source,
        audience_role=audience_role,
        respect_agent_allowlist=respect_agent_allowlist,
    )
    if binding is not None:
        return binding, None

    src = tool_source.strip().lower()
    if not src or src == "openapi":
        oa_prov = get_tool_provider("openapi")
        diag = getattr(oa_prov, "diagnose_unavailable", None)
        if diag is not None:
            reason = await diag(
                db,
                tenant_id=tenant_id,
                agent_id=agent_id,
                tool_name=tool_name,
                audience_role=audience_role,
            )
            if reason:
                return None, reason

    return None, "Approved tool not found"


__all__ = [
    "clear_tool_providers",
    "collect_agent_tools",
    "ensure_default_tool_providers",
    "get_tool_provider",
    "list_tool_providers",
    "mcp_fq_tool_name",
    "register_tool_provider",
    "resolve_tool_for_execution",
    "resolve_tool_or_error",
    "unregister_tool_provider",
]
