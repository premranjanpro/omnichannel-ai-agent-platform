from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.vault import decrypt_secret_dict
from app.database.models import (
    AgentTool,
    ApiConnection,
    ApiTool,
    Flow,
    McpConnection,
    PaymentGatewayConfig,
    SecretVaultEntry,
    TenantPlugin,
)
from app.integrations.google_oauth import get_valid_google_credentials
from app.llm.base import ToolSpec
from app.mcp.hub import invoke_mcp_with_governance, mcp_fq_tool_name
from app.payments.service import create_dynamic_payment_link
from app.plugins.registry import get_plugin
from app.tools.commerce_tools import COMMERCE_TOOL_SPECS, execute_commerce_tool
from app.tools.event_hooks import dispatch_api_event_hooks
from app.tools.executor import execute_api_tool
from app.tools.lifecycle_tools import LIFECYCLE_TOOL_SPECS, execute_lifecycle_tool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class RegisteredToolBinding:
    spec: ToolSpec
    kind: str  # "plugin" | "openapi" | "mcp" | "builtin_payment" | "builtin_lifecycle" | "workflow_action"
    plugin_id: str | None = None
    raw_tool_name: str = ""
    vault_entry_id: UUID | None = None
    api_tool: ApiTool | None = None
    api_conn: ApiConnection | None = None
    mcp_conn: McpConnection | None = None
    flow_id: UUID | None = None
    output_schema: dict[str, Any] | None = None
    risk_level: str = "read"
    requires_confirmation: bool = False
    timeout_sec: float = 15.0
    retry_policy: str = "none"
    idempotent: bool = False
    cost_estimate_inr: float = 0.0


async def _fetch_agent_allowed_tools(
    db: AsyncSession, *, tenant_id: UUID, agent_id: UUID
) -> set[str]:
    """Return the explicit tool allowlist for an agent (empty set = deny-by-default for restricted capabilities)."""
    from app.database.models import AgentScheduleConfig

    allowed_raw = (
        await db.execute(
            select(AgentScheduleConfig.allowed_tool_names_json).where(
                AgentScheduleConfig.agent_id == agent_id,
                AgentScheduleConfig.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    return {str(x) for x in (allowed_raw or []) if x}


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
    """Gather all enabled plugins, approved OpenAPI tools, and MCP tools for an agent."""
    bindings: dict[str, RegisteredToolBinding] = {}

    # 0. Load per-agent tool allowlist (deny-by-default for MCP and Plugins)
    allowed_set = await _fetch_agent_allowed_tools(db, tenant_id=tenant_id, agent_id=agent_id)

    # 1. Tenant's enabled Marketplace Plugins (Calendar, Gmail, Razorpay, Webhook, etc.)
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
                not allowed_set
                or (
                    fq_name not in allowed_set
                    and t_def.name not in allowed_set
                    and f"{tp.plugin_id}:*" not in allowed_set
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

    # 2. Approved OpenAPI Tools attached to this agent
    api_res = await db.execute(
        select(ApiTool, ApiConnection)
        .join(AgentTool, AgentTool.tool_id == ApiTool.id)
        .join(ApiConnection, ApiConnection.id == ApiTool.connection_id)
        .where(
            AgentTool.agent_id == agent_id,
            ApiTool.tenant_id == tenant_id,
            ApiTool.status == "approved",
            ApiTool.audience_role.in_(["all", audience_role]),
        )
    )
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

    # 3. Tenant's active MCP connections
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
                not allowed_set or (fq_name not in allowed_set and t_name not in allowed_set)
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

    # 4. Built-in Dynamic Payment Link tool (auto-enabled when tenant has active payment gateway)
    pg_res = await db.execute(
        select(PaymentGatewayConfig.id)
        .where(
            PaymentGatewayConfig.scope == "tenant",
            PaymentGatewayConfig.tenant_id == tenant_id,
            PaymentGatewayConfig.is_active.is_(True),
        )
        .limit(1)
    )
    if pg_res.scalar_one_or_none() is not None:
        bindings["create_dynamic_payment_link"] = RegisteredToolBinding(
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

    # 5. Universal AI Lifecycle Tools (Lead Capture/Analysis, Follow-Up, RAG Booking Fallback)
    has_openapi_booking = any(
        b.kind == "openapi"
        and any(k in b.raw_tool_name.lower() for k in ("book", "appointment", "order", "reserve"))
        for b in bindings.values()
    )
    is_admin_audience = audience_role.lower() in {"admin", "operator"}
    for spec in LIFECYCLE_TOOL_SPECS:
        if spec.name == "book_appointment_or_service" and (has_openapi_booking or is_admin_audience):
            # Avoid tool collision when tenant already has a dedicated OpenAPI booking/appointment tool
            continue
        if spec.name not in bindings:
            bindings[spec.name] = RegisteredToolBinding(
                spec=spec,
                kind="builtin_lifecycle",
                raw_tool_name=spec.name,
            )

    # 5b. Universal Commerce & Brain Tools (auto-enabled when tenant has CatalogItem or BusinessRule)
    from app.database.models import BusinessRule, CatalogItem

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
            if c_spec.name not in bindings:
                bindings[c_spec.name] = RegisteredToolBinding(
                    spec=c_spec,
                    kind="builtin_commerce",
                    raw_tool_name=c_spec.name,
                    risk_level="write" if c_spec.name == "create_and_send_quotation" else "read",
                )

    # 6. Active Workflow Actions (Flows) attached to this tenant (opt-in for planner/capability registry)
    if include_workflows:
        flow_res = await db.execute(
            select(Flow).where(
                Flow.tenant_id == tenant_id,
                Flow.is_active.is_(True),
                Flow.audience_role.in_(["all", audience_role]),
            )
        )
        for fl in flow_res.scalars().all():
            wf_name = f"workflow__{fl.id.hex[:8]}"
            if wf_name not in bindings:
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
    agent_id: UUID,
    conversation_id: UUID,
    binding: RegisteredToolBinding,
    arguments: dict[str, Any],
    caller_role: str = "operator",
    server_approved: bool = False,
    approval_request_id: UUID | None = None,
    idempotency_key: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Central authorization, rate-limit, approval, and audit boundary for ALL capability types."""
    from app.core.rate_limit import check_scoped_rate_limit
    from app.core.rbac import record_audit_event
    from app.database.models import ApprovalRequest
    from app.tools.policy import compute_approval_payload_hash, evaluate_tool_policy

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
            return {"error": "Approval request missing, already consumed, or not approved"}
        expected_hash = compute_approval_payload_hash(binding.raw_tool_name, clean_args)
        if appr.payload_hash != expected_hash:
            return {"error": "Approval payload hash mismatch"}
        appr.status = "consumed"
        await db.flush()
        effective_confirmed = True

    if binding.kind != "openapi":
        inferred_method = "POST" if binding.risk_level in {"write", "write_confirm", "sensitive", "restricted"} else "GET"
        decision = evaluate_tool_policy(
            http_method=inferred_method,
            tool_name=binding.raw_tool_name,
            risk_level=binding.risk_level,
            requires_confirmation=binding.requires_confirmation,
            user_role=caller_role,
            approved=effective_confirmed,
        )
        if not decision.allowed and decision.category in {"restricted", "rbac_denied"}:
            return {"error": decision.reason}
        if binding.requires_confirmation and not effective_confirmed:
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

    if binding.kind == "workflow_action" and binding.flow_id:
        from app.database.models import Flow, FlowRun
        from app.workflows.flow_engine import execute_flow_graph, resume_flow_run

        flow = await db.get(Flow, binding.flow_id)
        if flow is None or flow.tenant_id != tenant_id or not flow.is_active:
            return {"error": f"Workflow '{binding.raw_tool_name}' not found or inactive for tenant"}

        resume_id = clean_args.get("resume_flow_run_id")
        if resume_id:
            existing_run = await db.get(FlowRun, UUID(str(resume_id)))
            if existing_run is None or existing_run.tenant_id != tenant_id or existing_run.flow_id != flow.id:
                return {"error": "FlowRun not found for resume"}
            flow_run = await resume_flow_run(db, flow=flow, run=existing_run, override_state=clean_args)
        else:
            flow_run = await execute_flow_graph(db, flow=flow, initial_state=dict(clean_args))

        await record_audit_event(
            db,
            tenant_id=tenant_id,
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

    if binding.kind == "plugin" and binding.plugin_id and binding.vault_entry_id:
        allowed_set = await _fetch_agent_allowed_tools(db, tenant_id=tenant_id, agent_id=agent_id)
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
                    TenantPlugin.tenant_id == tenant_id,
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
            and str(agent_id) not in {str(x) for x in tp_allowed_agents}
        ):
            return {
                "is_error": True,
                "error": f"Agent is not authorized to call plugin '{binding.plugin_id}'.",
            }

        plugin = get_plugin(binding.plugin_id)
        vault = await db.get(SecretVaultEntry, binding.vault_entry_id)
        if plugin is None or vault is None or vault.tenant_id != tenant_id:
            return {"error": "Plugin or credentials missing"}
        if binding.plugin_id in {"google-calendar", "gmail"}:
            creds = await get_valid_google_credentials(db, vault)
        else:
            creds = decrypt_secret_dict(vault.encrypted_blob)
        res = await plugin.execute_tool(binding.raw_tool_name, clean_args, creds)
        await record_audit_event(
            db,
            tenant_id=tenant_id,
            actor_user_id=None,
            action="capability.plugin_executed",
            target_type="plugin",
            target_id=f"{binding.plugin_id}:{binding.raw_tool_name}",
        )
        return {"plugin_id": binding.plugin_id, "tool_name": binding.raw_tool_name, "result": res}

    if binding.kind == "openapi" and binding.api_tool and binding.api_conn:
        run = await execute_api_tool(
            db,
            tenant_id=tenant_id,
            tool=binding.api_tool,
            connection=binding.api_conn,
            arguments=clean_args,
            agent_id=agent_id,
            conversation_id=conversation_id,
            confirmed=effective_confirmed,
            idempotency_key=idempotency_key,
        )
        outcome_key = "on_success" if run.status == "success" else "on_failure"
        hook_ctx = {
            **arguments,
            "conversation_id": conversation_id,
            "status": run.status,
            "result": run.data if isinstance(run.data, dict) else {"value": run.data},
        }
        event_out = await dispatch_api_event_hooks(
            db,
            tenant_id=tenant_id,
            tool=binding.api_tool,
            outcome_key=outcome_key,
            context=hook_ctx,
        )
        return {
            "tool_name": binding.raw_tool_name,
            "status": run.status,
            "result": run.data,
            "event_notifications": event_out.get("dispatched", []),
            "ai_reaction_instruction": event_out.get("ai_reaction", ""),
        }

    if binding.kind == "builtin_lifecycle":
        return await execute_lifecycle_tool(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool_name=binding.raw_tool_name,
            arguments=arguments,
        )

    if binding.kind == "builtin_commerce":
        res = await execute_commerce_tool(
            db,
            tenant_id=tenant_id,
            tool_name=binding.raw_tool_name,
            arguments=clean_args,
        )
        await record_audit_event(
            db,
            tenant_id=tenant_id,
            actor_user_id=None,
            action="capability.commerce_executed",
            target_type="commerce_tool",
            target_id=binding.raw_tool_name,
            details={"caller_role": caller_role, "blocked": bool(res.get("blocked"))},
        )
        return res

    if binding.kind == "mcp" and binding.mcp_conn:

        if binding.mcp_conn.tenant_id is not None and binding.mcp_conn.tenant_id != tenant_id:
            return {"is_error": True, "error": "Cross-tenant MCP invocation denied."}
        pol = (binding.mcp_conn.tool_policies_json or {}).get(binding.raw_tool_name) or {}
        if pol.get("enabled") is False or pol.get("permission") == "restricted":
            return {"is_error": True, "error": f"MCP tool '{binding.raw_tool_name}' is disabled or restricted."}
        pol_agents = pol.get("allowed_agents")
        if isinstance(pol_agents, list) and pol_agents and str(agent_id) not in {str(x) for x in pol_agents}:
            return {"is_error": True, "error": f"Agent is not authorized to call MCP tool '{binding.raw_tool_name}'."}
        pol_roles = pol.get("allowed_roles")
        if (
            isinstance(pol_roles, list)
            and pol_roles
            and caller_role != "all"
            and caller_role not in {str(x) for x in pol_roles}
        ):
            return {"is_error": True, "error": f"Role '{caller_role}' is not authorized to call MCP tool '{binding.raw_tool_name}'."}

        allowed_set = await _fetch_agent_allowed_tools(db, tenant_id=tenant_id, agent_id=agent_id)
        if not allowed_set or (binding.spec.name not in allowed_set and binding.raw_tool_name not in allowed_set):
            return {"is_error": True, "error": f"Agent is not authorized to call MCP tool '{binding.raw_tool_name}'."}
        res = await invoke_mcp_with_governance(
            db,
            conn=binding.mcp_conn,
            kind="tool",
            target_name=binding.raw_tool_name,
            arguments=clean_args,
            confirmed=effective_confirmed,
            caller_role=caller_role,
            caller_tenant_id=tenant_id,
        )
        await record_audit_event(
            db,
            tenant_id=tenant_id,
            actor_user_id=None,
            action="capability.mcp_executed",
            target_type="mcp_connection",
            target_id=f"{binding.mcp_conn.id}:{binding.raw_tool_name}",
            details={"caller_role": caller_role, "is_error": bool(res.get("is_error"))},
        )
        return {"mcp_server": binding.mcp_conn.name, "tool_name": binding.raw_tool_name, "result": res}

    if binding.kind == "builtin_payment":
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
                if cust is not None and cust.tenant_id != tenant_id:
                    cust = None
            except ValueError:
                cust = None
            if cust is None:
                cust = (
                    await db.execute(
                        select(CustomerProfile).where(
                            CustomerProfile.tenant_id == tenant_id,
                            CustomerProfile.external_user_id == entity_id,
                        )
                    )
                ).scalar_one_or_none()
            if cust is None:
                return {"error": f"Customer entity '{entity_id}' not found for tenant."}

        final_entity_id = entity_id or str(conversation_id)
        amount_minor = int(round(amount_inr * 100))

        # Prevent duplicate active payment links for the same entity, purpose, and amount
        existing_link = (
            await db.execute(
                select(PaymentLink).where(
                    PaymentLink.tenant_id == tenant_id,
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
            tenant_id=tenant_id,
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

    return {"error": "Unsupported tool binding"}


async def execute_unified_tool(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    conversation_id: UUID,
    binding: RegisteredToolBinding,
    arguments: dict[str, Any],
    caller_role: str = "operator",
    server_approved: bool = False,
    approval_request_id: UUID | None = None,
    idempotency_key: str | None = None,
    dry_run: bool = False,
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
        idempotency_key=idempotency_key,
        dry_run=dry_run,
    )
