"""Unified Tool Registry & Execution Service.

Discovers and executes tools uniformly across all registered `ToolProvider`
implementations (Plugins, OpenAPI/REST, Native Builtins, MCP, Workflow Actions,
and custom providers) through `RegisteredToolBinding` and `ToolExecutionContext`.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.vault import decrypt_secret_dict
from app.database.models import (
    AgentScheduleConfig,
    AgentTool,
    ApiConnection,
    ApiTool,
    BusinessRule,
    CatalogItem,
    PaymentGatewayConfig,
    SecretVaultEntry,
    TenantPlugin,
)
from app.integrations.google_oauth import get_valid_google_credentials
from app.llm.base import ToolSpec
from app.payments.service import create_dynamic_payment_link
from app.plugins.registry import get_plugin
from app.tools.commerce_tools import COMMERCE_TOOL_SPECS, execute_commerce_tool
from app.tools.contracts import (
    RegisteredToolBinding,
    ToolExecutionContext,
    ToolProvider,
    clear_tool_providers,
    defaults_initialized,
    get_tool_provider,
    list_tool_providers,
    mark_defaults_initialized,
    register_tool_provider,
    unregister_tool_provider,
)
from app.tools.event_hooks import dispatch_api_event_hooks
from app.tools.executor import execute_api_tool
from app.tools.lifecycle_tools import LIFECYCLE_TOOL_SPECS, execute_lifecycle_tool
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


# ---------------------------------------------------------------------------
# Built-in ToolProvider Adapters (Plugin, OpenAPI, Payment, Lifecycle, Commerce)
# ---------------------------------------------------------------------------
class PluginToolProvider(ToolProvider):
    provider_kind = "plugin"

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
        eff_allowed = allowed_set or set()
        tp_res = await db.execute(
            select(TenantPlugin).where(
                TenantPlugin.tenant_id == tenant_id,
                TenantPlugin.is_enabled.is_(True),
            )
        )
        for tp in tp_res.scalars().all():
            plugin = get_plugin(tp.plugin_id)
            if plugin is None:
                continue
            tp_cfg = tp.config_json if isinstance(tp.config_json, dict) else {}
            tp_allowed_agents = tp_cfg.get("allowed_agents")
            if (
                isinstance(tp_allowed_agents, list)
                and tp_allowed_agents
                and str(agent_id) not in {str(x) for x in tp_allowed_agents}
            ):
                continue
            for t_def in plugin.manifest.tools:
                fq_name = f"{tp.plugin_id}__{t_def.name}"
                if respect_agent_allowlist and (
                    not eff_allowed
                    or (
                        fq_name not in eff_allowed
                        and t_def.name not in eff_allowed
                        and f"{tp.plugin_id}:*" not in eff_allowed
                    )
                ):
                    continue
                bindings[fq_name] = RegisteredToolBinding(
                    spec=ToolSpec(
                        name=fq_name,
                        description=f"[{plugin.manifest.name}] {t_def.description}",
                        parameters_schema=t_def.parameters_schema,
                    ),
                    kind="plugin",
                    plugin_id=tp.plugin_id,
                    raw_tool_name=t_def.name,
                    vault_entry_id=tp.vault_entry_id,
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
        from app.core.rbac import record_audit_event

        if not binding.plugin_id or not binding.vault_entry_id:
            return {"error": "Unsupported tool binding"}

        if ctx.agent_id is not None:
            allowed_set = await _fetch_agent_allowed_tools(db, tenant_id=ctx.tenant_id, agent_id=ctx.agent_id)
            if not allowed_set or (
                binding.spec.name not in allowed_set
                and binding.raw_tool_name not in allowed_set
                and f"{binding.plugin_id}:*" not in allowed_set
            ):
                return {
                    "is_error": True,
                    "error": f"Agent is not authorized to call plugin tool '{binding.raw_tool_name}'.",
                }
        tp = (
            await db.execute(
                select(TenantPlugin).where(
                    TenantPlugin.tenant_id == ctx.tenant_id,
                    TenantPlugin.plugin_id == binding.plugin_id,
                    TenantPlugin.is_enabled.is_(True),
                )
            )
        ).scalar_one_or_none()
        if tp is None:
            return {"error": f"Plugin '{binding.plugin_id}' is not enabled for tenant."}
        tp_cfg = tp.config_json if isinstance(tp.config_json, dict) else {}
        tp_allowed_agents = tp_cfg.get("allowed_agents")
        if (
            isinstance(tp_allowed_agents, list)
            and tp_allowed_agents
            and ctx.agent_id is not None
            and str(ctx.agent_id) not in {str(x) for x in tp_allowed_agents}
        ):
            return {
                "is_error": True,
                "error": f"Agent is not authorized to call plugin '{binding.plugin_id}'.",
            }

        plugin = get_plugin(binding.plugin_id)
        vault = await db.get(SecretVaultEntry, binding.vault_entry_id)
        if plugin is None or vault is None or vault.tenant_id != ctx.tenant_id:
            return {"error": "Plugin or credentials missing"}
        if binding.plugin_id in {"google-calendar", "gmail"}:
            creds = await get_valid_google_credentials(db, vault)
        else:
            creds = decrypt_secret_dict(vault.encrypted_blob)
        res = await plugin.execute_tool(binding.raw_tool_name, arguments, creds)
        await record_audit_event(
            db,
            tenant_id=ctx.tenant_id,
            actor_user_id=None,
            action="capability.plugin_executed",
            target_type="plugin",
            target_id=f"{binding.plugin_id}:{binding.raw_tool_name}",
        )
        return {"plugin_id": binding.plugin_id, "tool_name": binding.raw_tool_name, "result": res}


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


class BuiltinPaymentToolProvider(ToolProvider):
    provider_kind = "builtin_payment"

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
        pg_res = await db.execute(
            select(PaymentGatewayConfig.id)
            .where(
                PaymentGatewayConfig.scope == "tenant",
                PaymentGatewayConfig.tenant_id == tenant_id,
                PaymentGatewayConfig.is_active.is_(True),
            )
            .limit(1)
        )
        if pg_res.scalar_one_or_none() is None:
            return {}
        return {
            "create_dynamic_payment_link": RegisteredToolBinding(
                spec=ToolSpec(
                    name="create_dynamic_payment_link",
                    description="Generate a dynamic payment link for wallet recharge, booking, driver, or custom payment.",
                    parameters_schema={
                        "type": "object",
                        "properties": {
                            "amount_inr": {"type": "number"},
                            "purpose": {"type": "string", "enum": ["wallet_recharge", "booking", "driver", "custom"]},
                            "entity_type": {"type": "string", "enum": ["customer", "driver", "booking"]},
                            "entity_id": {"type": "string"},
                            "description": {"type": "string"},
                        },
                        "required": ["amount_inr", "purpose"],
                    },
                ),
                kind="builtin_payment",
                raw_tool_name="create_dynamic_payment_link",
            )
        }

    async def execute_tool(
        self,
        db: AsyncSession,
        *,
        ctx: ToolExecutionContext,
        binding: RegisteredToolBinding,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        from app.core.config import get_settings
        from app.database.models import CustomerProfile, PaymentLink

        raw_amount = arguments.get("amount_inr")
        if raw_amount is None or raw_amount == "":
            return {"error": "Payment amount_inr is required and must be greater than 0."}
        try:
            amount_inr = float(raw_amount)
        except (TypeError, ValueError):
            return {"error": "Payment amount_inr must be a valid positive number."}
        if amount_inr <= 0:
            return {"error": "Payment amount_inr must be greater than 0."}

        max_amount = float(getattr(get_settings(), "max_payment_amount_inr", 500000.0))
        if amount_inr > max_amount:
            return {"error": f"Payment amount_inr exceeds configured maximum ({max_amount})."}

        currency = str(arguments.get("currency") or "INR").strip().upper()
        if currency not in {"INR", "USD", "EUR", "GBP"}:
            return {"error": f"Unsupported payment currency '{currency}'."}

        purpose = str(arguments.get("purpose") or "custom").strip()
        entity_type = str(arguments.get("entity_type") or ("booking" if purpose == "booking" else "customer")).strip()
        entity_id = str(arguments.get("entity_id") or "").strip()

        if (purpose == "booking" or entity_type == "booking") and not entity_id:
            return {"error": "entity_id is required for booking payments."}
        if entity_type == "customer" and entity_id:
            cust: CustomerProfile | None = None
            try:
                cust_uuid = UUID(entity_id)
                cust = await db.get(CustomerProfile, cust_uuid)
                if cust is not None and cust.tenant_id != ctx.tenant_id:
                    cust = None
            except ValueError:
                cust = None
            if cust is None:
                cust = (
                    await db.execute(
                        select(CustomerProfile).where(
                            CustomerProfile.tenant_id == ctx.tenant_id,
                            CustomerProfile.external_user_id == entity_id,
                        )
                    )
                ).scalar_one_or_none()
            if cust is None:
                return {"error": f"Customer entity '{entity_id}' not found for tenant."}

        final_entity_id = entity_id or str(ctx.conversation_id)
        amount_minor = int(round(amount_inr * 100))

        existing_link = (
            await db.execute(
                select(PaymentLink).where(
                    PaymentLink.tenant_id == ctx.tenant_id,
                    PaymentLink.purpose == purpose,
                    PaymentLink.entity_type == entity_type,
                    PaymentLink.entity_id == final_entity_id,
                    PaymentLink.amount_minor == amount_minor,
                    PaymentLink.currency == currency,
                    PaymentLink.status.in_(["active", "pending"]),
                ).limit(1)
            )
        ).scalar_one_or_none()
        if existing_link is not None:
            return {
                "plugin_id": "payments",
                "tool_name": "create_payment_link",
                "deduplicated": True,
                "result": {
                    "short_code": existing_link.short_code,
                    "payment_link": f"/pay/{existing_link.short_code}",
                    "amount_inr": amount_inr,
                    "currency": currency,
                    "status": existing_link.status,
                },
            }

        link = await create_dynamic_payment_link(
            db,
            scope="tenant",
            tenant_id=ctx.tenant_id,
            purpose=purpose,
            entity_type=entity_type,
            entity_id=final_entity_id,
            amount_minor=amount_minor,
            currency=currency,
            description=str(arguments.get("description") or "AI Generated Payment Link"),
            created_by="ai_agent",
        )
        return {
            "plugin_id": "payments",
            "tool_name": "create_payment_link",
            "deduplicated": False,
            "result": {
                "short_code": link.short_code,
                "payment_link": f"/pay/{link.short_code}",
                "amount_inr": amount_inr,
                "currency": currency,
                "status": link.status,
            },
        }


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
        from app.core.rbac import record_audit_event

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


def ensure_default_tool_providers() -> None:
    """Composition-root helper registering all built-in and optional ToolProviders once."""
    if defaults_initialized():
        return
    mark_defaults_initialized(True)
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
        if extra not in ordered_kinds and extra != "workflow_action":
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
) -> dict[str, Any]:
    """Central authorization, rate-limit, approval, and audit boundary for ALL capability types."""
    from app.core.rate_limit import check_scoped_rate_limit
    from app.database.models import ApprovalRequest
    from app.tools.policy import compute_approval_payload_hash, evaluate_tool_policy

    ensure_default_tool_providers()

    if not check_scoped_rate_limit(
        scope="tool",
        identifier=f"{tenant_id}:{binding.raw_tool_name}",
        max_requests=120,
    ):
        return {"error": f"Rate limit exceeded for capability '{binding.raw_tool_name}'"}

    clean_args = {k: v for k, v in (arguments or {}).items() if k != "_confirmed"}
    effective_confirmed = bool(server_approved)
    if approval_request_id is not None:
        appr = (
            await db.execute(
                select(ApprovalRequest).where(
                    ApprovalRequest.id == approval_request_id,
                    ApprovalRequest.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if appr is None or appr.status != "approved":
            return {"error": "Approval request missing, already consumed, expired, rejected, or not approved"}
        if appr.action_type and appr.action_type != "tool_call":
            return {"error": f"Approval request action_type mismatch ('{appr.action_type}')"}
        appr_tool = (appr.payload_json or {}).get("tool_name")
        if appr_tool and appr_tool != binding.raw_tool_name:
            return {"error": f"Approval request tool_name mismatch ('{appr_tool}' != '{binding.raw_tool_name}')"}
        expected_hash = compute_approval_payload_hash(binding.raw_tool_name, clean_args)
        if appr.payload_hash != expected_hash:
            return {"error": "Approval payload hash mismatch"}
        appr.status = "consumed"
        await db.flush()
        effective_confirmed = True
        approval_payload_hash = appr.payload_hash

    http_method = (
        str(getattr(binding.api_tool, "http_method", "") or "").upper()
        if binding.api_tool is not None
        else ("POST" if binding.risk_level in {"write", "write_confirm", "sensitive", "restricted"} else "GET")
    )
    decision = evaluate_tool_policy(
        http_method=http_method,
        tool_name=binding.raw_tool_name,
        risk_level=binding.risk_level,
        requires_confirmation=binding.requires_confirmation,
        user_role=caller_role,
        approved=effective_confirmed,
    )
    if not decision.allowed and decision.category in {"restricted", "rbac_denied"}:
        return {"error": decision.reason}
    if (
        binding.requires_confirmation or (binding.api_tool is not None and decision.requires_confirmation)
    ) and not effective_confirmed:
        return {
            "confirmation_required": True,
            "tool_name": binding.raw_tool_name,
            "error": f"Capability '{binding.raw_tool_name}' requires server-verified approval",
        }

    if dry_run:
        schema = binding.spec.parameters_schema if getattr(binding, "spec", None) else None
        if isinstance(schema, dict) and schema.get("properties"):
            try:
                import jsonschema

                jsonschema.validate(instance=clean_args, schema=schema)
            except ImportError:
                pass
            except Exception as exc:
                return {"dry_run": True, "error": f"Schema validation failed: {exc}"}
        return {
            "dry_run": True,
            "simulated": True,
            "status": "simulated_ok",
            "tool_name": binding.raw_tool_name,
            "kind": binding.kind,
            "validated_arguments": clean_args,
        }

    provider = get_tool_provider(binding.kind)
    if provider is None:
        return {"error": f"Tool provider '{binding.kind}' is not registered or is disabled"}

    ctx = ToolExecutionContext(
        tenant_id=tenant_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        caller_role=caller_role,
        server_approved=effective_confirmed,
        approval_request_id=approval_request_id,
        approval_payload_hash=approval_payload_hash,
        idempotency_key=idempotency_key,
        dry_run=dry_run,
        transport=transport,
        respect_agent_allowlist=respect_agent_allowlist,
    )
    exec_args = arguments if binding.kind == "builtin_lifecycle" else clean_args
    return await provider.execute_tool(db, ctx=ctx, binding=binding, arguments=exec_args)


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
    )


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
    """Resolve a single tool binding across all registered ToolProviders (for Workflow / Runtime callers)."""
    ensure_default_tool_providers()
    clean_name = tool_name.split(":", 1)[1] if tool_name.startswith("mcp:") else tool_name

    # Check registered flow_action provider (e.g. 'commerce:*', 'growth:*')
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
    "BuiltinCommerceToolProvider",
    "BuiltinLifecycleToolProvider",
    "BuiltinPaymentToolProvider",
    "OpenAPIToolProvider",
    "PluginToolProvider",
    "RegisteredToolBinding",
    "ToolExecutionContext",
    "ToolProvider",
    "authorize_and_execute_capability",
    "clear_tool_providers",
    "collect_agent_tools",
    "ensure_default_tool_providers",
    "execute_unified_tool",
    "get_tool_provider",
    "list_tool_providers",
    "mcp_fq_tool_name",
    "register_tool_provider",
    "resolve_tool_for_execution",
    "resolve_tool_or_error",
    "unregister_tool_provider",
]
