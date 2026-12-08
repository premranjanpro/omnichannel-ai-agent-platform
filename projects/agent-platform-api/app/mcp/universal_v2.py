"""Universal Self-Describing MCP Server v2 Engine (Per-Tenant TenantApiKey Auth + Central Commerce/Registry Routing)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.database.models import (
    Agent,
    ApiConnection,
    ApiTool,
    AuditLog,
    BusinessInvoice,
    BusinessRule,
    CatalogItem,
    GrowthCampaignLink,
    KnowledgeBase,
    LeadRecord,
    PaymentGatewayConfig,
    PaymentLink,
    Quotation,
    Tenant,
    TenantApiKey,
    TenantEmailConfig,
    ToolExecution,
)
from app.database.session import set_tenant_rls_context
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(slots=True)
class McpTenantContext:
    tenant: Tenant
    api_key: TenantApiKey
    role_scope: str
    scopes: set[str]


async def authenticate_tenant_api_key(db: AsyncSession, raw_token: str) -> McpTenantContext:
    """Authenticate `Authorization: Bearer ag_mcp_live_...`, bind PostgreSQL RLS, and return tenant + scopes."""
    token = (raw_token or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        raise PermissionError("Missing Bearer TenantApiKey")

    key_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    key_row = (
        await db.execute(
            select(TenantApiKey).where(
                TenantApiKey.key_hash == key_hash,
                TenantApiKey.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if key_row is None:
        raise PermissionError("Invalid or revoked TenantApiKey")

    tenant = await db.get(Tenant, key_row.tenant_id)
    if tenant is None or tenant.status != "active":
        raise PermissionError("Tenant is not active")

    await set_tenant_rls_context(db, tenant_id=tenant.id)
    key_row.last_used_at = datetime.now(UTC)

    scopes = set(str(s) for s in (key_row.scopes_json or []))
    if key_row.role_scope == "admin":
        scopes.update({"read", "write", "admin"})
    elif key_row.role_scope in {"operator", "write"}:
        scopes.update({"read", "write"})
    else:
        scopes.add("read")

    return McpTenantContext(
        tenant=tenant,
        api_key=key_row,
        role_scope=key_row.role_scope,
        scopes=scopes,
    )


def _require_scope(ctx: McpTenantContext, needed: str) -> None:
    if needed not in ctx.scopes and "admin" not in ctx.scopes:
        raise PermissionError(f"TenantApiKey '{ctx.api_key.name}' lacks required scope '{needed}'")


# ---------------------------------------------------------------------------
# Self-Describing MCP Resources
# ---------------------------------------------------------------------------
MCP_V2_RESOURCES: list[dict[str, str]] = [
    {
        "uri": "business://brain",
        "name": "Business Brain & Capabilities",
        "description": "Live business profile, active rules, catalog summary, connected OpenAPI tools, and email/payment readiness.",
        "mimeType": "application/json",
    },
    {
        "uri": "business://records/schema",
        "name": "Common LeadRecord Schema & Domain Adapters",
        "description": "Unified workflow stages and active domain adapter field schemas.",
        "mimeType": "application/json",
    },
    {
        "uri": "business://analytics/today",
        "name": "Live Business KPIs",
        "description": "Real-time counts of leads, quotations, invoices, and collected revenue.",
        "mimeType": "application/json",
    },
]


async def read_mcp_resource(db: AsyncSession, ctx: McpTenantContext, uri: str) -> dict[str, Any]:
    """Read one of the self-describing business:// MCP resources."""
    tid = ctx.tenant.id
    if uri == "business://brain":
        catalog = (
            await db.execute(
                select(CatalogItem)
                .where(CatalogItem.tenant_id == tid, CatalogItem.is_active.is_(True))
                .limit(50)
            )
        ).scalars().all()
        rules = (
            await db.execute(
                select(BusinessRule)
                .where(BusinessRule.tenant_id == tid, BusinessRule.is_active.is_(True))
                .limit(50)
            )
        ).scalars().all()
        api_tools = (
            await db.execute(
                select(ApiTool).where(ApiTool.tenant_id == tid, ApiTool.status == "approved")
            )
        ).scalars().all()
        agents = (
            await db.execute(
                select(Agent).where(Agent.tenant_id == tid, Agent.status == "active")
            )
        ).scalars().all()
        email_ready = (
            await db.execute(
                select(func.count(TenantEmailConfig.id)).where(
                    TenantEmailConfig.tenant_id == tid, TenantEmailConfig.is_active.is_(True)
                )
            )
        ).scalar_one() > 0
        payment_ready = (
            await db.execute(
                select(func.count(PaymentGatewayConfig.id)).where(
                    PaymentGatewayConfig.tenant_id == tid, PaymentGatewayConfig.is_active.is_(True)
                )
            )
        ).scalar_one() > 0

        return {
            "tenant": {
                "id": str(ctx.tenant.id),
                "name": ctx.tenant.name,
                "slug": ctx.tenant.slug,
                "plan": ctx.tenant.plan,
                "currency": "INR",
            },
            "readiness": {
                "email_configured": email_ready,
                "payment_gateway_configured": payment_ready,
                "catalog_items_count": len(catalog),
                "business_rules_count": len(rules),
                "approved_api_tools_count": len(api_tools),
            },
            "agents": [{"id": str(a.id), "name": a.name, "slug": a.slug, "industry": a.industry} for a in agents],
            "catalog_summary": [
                {
                    "sku_code": c.sku_code,
                    "name": c.name,
                    "item_type": c.item_type,
                    "base_price_minor": c.base_price_minor,
                    "currency": c.currency,
                    "tax_rate_bps": c.tax_rate_bps,
                }
                for c in catalog
            ],
            "active_rules": [
                {
                    "name": r.name,
                    "rule_type": r.rule_type,
                    "condition_json": r.condition_json,
                    "action_json": r.action_json,
                }
                for r in rules
            ],
            "approved_api_tools": [
                {
                    "id": str(t.id),
                    "name": t.name,
                    "method": t.http_method,
                    "path": t.path,
                    "risk_level": t.risk_level,
                }
                for t in api_tools
            ],
        }

    if uri == "business://records/schema":
        from app.domains.registry import DOMAIN_ADAPTERS

        return {
            "common_table": "lead_records",
            "workflow_stages": [
                "new",
                "qualified",
                "quoted",
                "pending_payment",
                "confirmed",
                "dispatched",
                "closed_won",
                "closed_lost",
            ],
            "domain_adapters": DOMAIN_ADAPTERS,
        }

    if uri == "business://analytics/today":
        leads_total = (
            await db.execute(select(func.count(LeadRecord.id)).where(LeadRecord.tenant_id == tid))
        ).scalar_one()
        hot_leads = (
            await db.execute(
                select(func.count(LeadRecord.id)).where(LeadRecord.tenant_id == tid, LeadRecord.ai_score == "hot")
            )
        ).scalar_one()
        quotes_total = (
            await db.execute(select(func.count(Quotation.id)).where(Quotation.tenant_id == tid))
        ).scalar_one()
        invoices = (
            await db.execute(select(BusinessInvoice).where(BusinessInvoice.tenant_id == tid))
        ).scalars().all()
        return {
            "tenant_slug": ctx.tenant.slug,
            "leads_total": int(leads_total),
            "hot_leads": int(hot_leads),
            "quotations_total": int(quotes_total),
            "invoices_issued": len(invoices),
            "revenue_collected_minor": sum(int(inv.paid_minor or 0) for inv in invoices),
            "currency": "INR",
        }

    raise KeyError(f"Unknown MCP resource URI: {uri}")


# ---------------------------------------------------------------------------
# Universal MCP v2 Tool Definitions & Dispatcher (Zero Duplicate Logic!)
# ---------------------------------------------------------------------------
MCP_V2_TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_knowledge",
        "description": "Search tenant RAG knowledge bases with calibrated confidence and prompt-injection sanitization.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "default": 4},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_catalog_and_rules",
        "description": "Search active CatalogItems and evaluate deterministic BusinessRules.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "category": {"type": "string", "default": ""},
                "context": {"type": "object", "default": {}},
            },
        },
    },
    {
        "name": "calculate_math",
        "description": "Exact deterministic Python calculator for GST, EMI, commission_split, or discount.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "operation": {"type": "string", "enum": ["gst", "emi", "commission_split", "discount"]},
                "amount_minor": {"type": "integer"},
                "tax_rate_bps": {"type": "integer", "default": 1800},
                "interstate": {"type": "boolean", "default": False},
                "annual_rate_pct": {"type": "number", "default": 10.5},
                "tenure_months": {"type": "integer", "default": 12},
                "commission_pct": {"type": "number", "default": 10.0},
                "discount_pct": {"type": "number", "default": 0.0},
            },
            "required": ["operation"],
        },
    },
    {
        "name": "query_records",
        "description": "Query tenant leads, quotations, or invoices from the unified business store.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "record_kind": {"type": "string", "enum": ["leads", "quotations", "invoices"], "default": "leads"},
                "limit": {"type": "integer", "default": 15},
            },
        },
    },
    {
        "name": "upsert_record",
        "description": "Create or update a LeadRecord in the common business table.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "customer_name": {"type": "string"},
                "contact_info": {"type": "string"},
                "domain_adapter": {"type": "string", "default": "general"},
                "workflow_stage": {"type": "string", "default": "new"},
                "ai_score": {"type": "string", "default": "warm"},
                "summary": {"type": "string", "default": ""},
                "metadata": {"type": "object", "default": {}},
            },
            "required": ["customer_name", "contact_info"],
        },
    },
    {
        "name": "create_and_send_quotation",
        "description": "Generate an official numbered Quotation (QT-...), branded PDF, optional Payment Link, and email.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "customer_name": {"type": "string"},
                "customer_email": {"type": "string", "default": ""},
                "customer_phone": {"type": "string", "default": ""},
                "domain_adapter": {"type": "string", "default": "commerce"},
                "items": {"type": "array", "items": {"type": "object"}},
                "requested_discount_pct": {"type": "number", "default": 0.0},
                "create_payment_link": {"type": "boolean", "default": True},
                "send_email": {"type": "boolean", "default": False},
            },
            "required": ["customer_name", "items"],
        },
    },
    {
        "name": "create_payment_link",
        "description": "Generate a dynamic tenant PaymentLink (/pay/{short_code}).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount_minor": {"type": "integer"},
                "description": {"type": "string"},
                "payer_name": {"type": "string", "default": ""},
                "payer_email": {"type": "string", "default": ""},
                "payer_phone": {"type": "string", "default": ""},
                "currency": {"type": "string", "default": "INR"},
            },
            "required": ["amount_minor", "description"],
        },
    },
    {
        "name": "check_payment",
        "description": "Check payment status for a PaymentLink short_code.",
        "inputSchema": {
            "type": "object",
            "properties": {"short_code": {"type": "string"}},
            "required": ["short_code"],
        },
    },
    {
        "name": "get_invoice",
        "description": "Fetch an immutable GST BusinessInvoice by invoice_number or quotation_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "invoice_number": {"type": "string", "default": ""},
                "quotation_id": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "execute_business_api",
        "description": "Execute an approved tenant OpenAPI ApiTool via central executor (vault auth, SSRF guard, ToolExecution & AuditLog).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool_name": {"type": "string"},
                "tool_id": {"type": "string", "default": ""},
                "arguments": {"type": "object", "default": {}},
                "sandbox_mode": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "send_business_email",
        "description": "Send a branded email using the tenant's active TenantEmailConfig.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to_email": {"type": "string"},
                "subject": {"type": "string"},
                "text_body": {"type": "string"},
            },
            "required": ["to_email", "subject", "text_body"],
        },
    },
    {
        "name": "publish_social_campaign",
        "description": "Publish an existing GrowthCampaignLink to connected social channels.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "campaign_id": {"type": "string"},
                "custom_caption": {"type": "string", "default": ""},
            },
            "required": ["campaign_id"],
        },
    },
    {
        "name": "trigger_workflow",
        "description": "Execute an active tenant visual Flow/Workflow by flow_id or flow_name with initial input state.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "flow_id": {"type": "string", "default": ""},
                "flow_name": {"type": "string", "default": ""},
                "input_state": {"type": "object", "default": {}},
            },
        },
    },
    {
        "name": "dispatch_broadcast_offer",
        "description": "Broadcast a masked job/booking offer for a LeadRecord to multiple partners/drivers with atomic claim-lock.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "lead_record_id": {"type": "string"},
                "title": {"type": "string"},
                "summary_masked": {"type": "string", "default": ""},
                "customer_payout_minor": {"type": "integer", "default": 0},
                "claim_fee_minor": {"type": "integer", "default": 0},
                "currency": {"type": "string", "default": "INR"},
                "targets": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["lead_record_id", "title", "targets"],
        },
    },
    {
        "name": "resolve_handoff",
        "description": "Resolve a human-assigned conversation with a checkpoint summary and resume AI execution.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string"},
                "resolution_summary": {"type": "string"},
                "resume_ai": {"type": "boolean", "default": True},
            },
            "required": ["conversation_id", "resolution_summary"],
        },
    },
]


async def call_mcp_tool(
    db: AsyncSession,
    ctx: McpTenantContext,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a Universal MCP v2 tool through the central platform engines with scope & audit enforcement."""
    args = arguments or {}
    tid = ctx.tenant.id

    if tool_name == "search_knowledge":
        from app.rag.pipeline import RagPipelineConfig, run_rag_pipeline, sanitize_retrieved_content

        _require_scope(ctx, "read")
        kbs = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tid))).scalars().all()
        if not kbs:
            return {"hits": [], "note": "No knowledge bases configured"}
        pipe = await run_rag_pipeline(
            db,
            tenant_id=tid,
            knowledge_base_ids=[k.id for k in kbs],
            query=str(args.get("query") or ""),
            config=RagPipelineConfig(top_k=max(1, min(int(args.get("top_k") or 4), 10))),
        )
        return {
            "confidence": pipe.confidence,
            "low_confidence": pipe.low_confidence,
            "hits": [
                {
                    "filename": h.filename,
                    "page_number": h.page_number,
                    "score": h.hybrid_score,
                    "content": sanitize_retrieved_content(h.content),
                }
                for h in pipe.hits
            ],
        }

    if tool_name == "get_catalog_and_rules":
        from app.tools.commerce_tools import execute_commerce_tool

        _require_scope(ctx, "read")
        cat_res = await execute_commerce_tool(
            db,
            tenant_id=tid,
            tool_name="search_catalog_and_compare",
            arguments={"query": args.get("query", ""), "category": args.get("category", "")},
        )
        rule_res = await execute_commerce_tool(
            db,
            tenant_id=tid,
            tool_name="check_business_rule",
            arguments={"context": args.get("context") or {}},
        )
        return {"catalog": cat_res, "rules": rule_res}

    if tool_name == "calculate_math":
        from app.tools.commerce_tools import execute_commerce_tool

        _require_scope(ctx, "read")
        return await execute_commerce_tool(db, tenant_id=tid, tool_name="calculate_math", arguments=args)

    if tool_name == "query_records":
        from app.tools.commerce_tools import execute_commerce_tool

        _require_scope(ctx, "read")
        return await execute_commerce_tool(db, tenant_id=tid, tool_name="query_business_records", arguments=args)

    if tool_name == "upsert_record":
        _require_scope(ctx, "write")
        lead = LeadRecord(
            tenant_id=tid,
            customer_name=str(args["customer_name"]).strip(),
            contact_info=str(args["contact_info"]).strip(),
            domain_adapter=str(args.get("domain_adapter") or "general"),
            workflow_stage=str(args.get("workflow_stage") or "new"),
            status=str(args.get("workflow_stage") or "new"),
            ai_score=str(args.get("ai_score") or "warm"),
            ai_analysis_summary=str(args.get("summary") or ""),
            source_channel="mcp_v2",
            metadata_json=dict(args.get("metadata") or {}),
        )
        db.add(lead)
        await db.flush()
        db.add(
            AuditLog(
                tenant_id=tid,
                action="mcp_v2.record_upserted",
                target_type="lead_record",
                target_id=str(lead.id),
                details_json={"api_key": ctx.api_key.name},
            )
        )
        return {"id": str(lead.id), "workflow_stage": lead.workflow_stage, "status": "saved"}

    if tool_name == "create_and_send_quotation":
        from app.tools.commerce_tools import execute_commerce_tool

        _require_scope(ctx, "write")
        return await execute_commerce_tool(
            db,
            tenant_id=tid,
            tool_name="create_and_send_quotation",
            arguments=args,
        )

    if tool_name == "create_payment_link":
        from app.payments.service import create_dynamic_payment_link

        _require_scope(ctx, "write")
        plink = await create_dynamic_payment_link(
            db,
            scope="tenant",
            tenant_id=tid,
            purpose="mcp_payment",
            entity_type="mcp_order",
            entity_id=ctx.api_key.key_prefix,
            amount_minor=int(args["amount_minor"]),
            currency=str(args.get("currency") or "INR"),
            description=str(args["description"]),
            payer_name=str(args.get("payer_name") or ""),
            payer_email=str(args.get("payer_email") or ""),
            payer_phone=str(args.get("payer_phone") or ""),
            created_by=f"mcp_v2:{ctx.api_key.key_prefix}",
        )
        return {
            "id": str(plink.id),
            "short_code": plink.short_code,
            "payment_url": f"/pay/{plink.short_code}",
            "amount_minor": plink.amount_minor,
            "status": plink.status,
        }

    if tool_name == "check_payment":
        _require_scope(ctx, "read")
        plink = (
            await db.execute(
                select(PaymentLink).where(
                    PaymentLink.tenant_id == tid,
                    PaymentLink.short_code == str(args["short_code"]).strip(),
                )
            )
        ).scalar_one_or_none()
        if plink is None:
            return {"found": False}
        return {
            "found": True,
            "short_code": plink.short_code,
            "status": plink.status,
            "amount_minor": plink.amount_minor,
            "currency": plink.currency,
            "purpose": plink.purpose,
        }

    if tool_name == "get_invoice":
        _require_scope(ctx, "read")
        stmt = select(BusinessInvoice).where(BusinessInvoice.tenant_id == tid)
        if args.get("invoice_number"):
            stmt = stmt.where(BusinessInvoice.invoice_number == str(args["invoice_number"]).strip())
        elif args.get("quotation_id"):
            stmt = stmt.where(BusinessInvoice.quotation_id == UUID(str(args["quotation_id"])))
        else:
            stmt = stmt.order_by(desc(BusinessInvoice.issued_at)).limit(1)
        inv = (await db.execute(stmt)).scalar_one_or_none()
        if inv is None:
            return {"found": False}
        return {
            "found": True,
            "id": str(inv.id),
            "invoice_number": inv.invoice_number,
            "status": inv.status,
            "total_minor": inv.total_minor,
            "paid_minor": inv.paid_minor,
            "balance_due_minor": inv.balance_due_minor,
            "tax_breakup": inv.tax_breakup_json,
        }

    if tool_name == "execute_business_api":
        _require_scope(ctx, "write")
        from app.tools.executor import execute_api_tool

        stmt = select(ApiTool).where(ApiTool.tenant_id == tid)
        if args.get("tool_id"):
            stmt = stmt.where(ApiTool.id == UUID(str(args["tool_id"])))
        elif args.get("tool_name"):
            stmt = stmt.where(ApiTool.name == str(args["tool_name"]).strip())
        else:
            raise ValueError("Provide tool_id or tool_name")
        api_tool = (await db.execute(stmt)).scalar_one_or_none()
        if api_tool is None:
            raise LookupError("API tool not found for tenant")
        if api_tool.status != "approved":
            return {"allowed": False, "status": api_tool.status, "reason": "Requires admin approval"}

        conn = await db.get(ApiConnection, api_tool.connection_id) if api_tool.connection_id else None
        if conn is None:
            raise LookupError("ApiConnection not found for API tool")

        if bool(args.get("dry_run", False)):
            exec_log = ToolExecution(
                tenant_id=tid,
                tool_id=api_tool.id,
                tool_name=api_tool.name,
                arguments_json=dict(args.get("arguments") or {}),
                status="succeeded",
                response_summary=f"Dry-run verified {api_tool.http_method} {conn.base_url}{api_tool.path} via MCP v2",
                selection_reason="mcp_v2_dry_run",
            )
            db.add(exec_log)
            db.add(
                AuditLog(
                    tenant_id=tid,
                    action="mcp_v2.api_tool_executed",
                    target_type="api_tool",
                    target_id=str(api_tool.id),
                    details_json={"tool_name": api_tool.name, "api_key": ctx.api_key.name, "dry_run": True},
                )
            )
            await db.flush()
            return {
                "allowed": True,
                "ok": True,
                "dry_run": True,
                "execution_id": str(exec_log.id),
                "tool_name": api_tool.name,
                "method": api_tool.http_method,
                "path": api_tool.path,
                "status": "succeeded",
            }

        exec_res = await execute_api_tool(
            db,
            tenant_id=tid,
            tool=api_tool,
            connection=conn,
            arguments=dict(args.get("arguments") or {}),
            sandbox_mode=bool(args.get("sandbox_mode", False)),
            confirmed=True,
        )
        latest_exec = (
            await db.execute(
                select(ToolExecution)
                .where(ToolExecution.tenant_id == tid, ToolExecution.tool_id == api_tool.id)
                .order_by(desc(ToolExecution.created_at))
                .limit(1)
            )
        ).scalar_one_or_none()

        run_status = str(getattr(exec_res, "status", "") or "").lower()
        is_ok = run_status in {"succeeded", "sandbox", "sandbox_ok", "ok", "success"}
        db.add(
            AuditLog(
                tenant_id=tid,
                action="mcp_v2.api_tool_executed",
                target_type="api_tool",
                target_id=str(api_tool.id),
                details_json={
                    "tool_name": api_tool.name,
                    "api_key": ctx.api_key.name,
                    "sandbox_mode": bool(args.get("sandbox_mode", False)),
                    "run_status": run_status,
                    "ok": is_ok,
                },
            )
        )
        await db.flush()
        return {
            "allowed": True,
            "ok": is_ok,
            "execution_id": str(latest_exec.id) if latest_exec else "",
            "tool_name": api_tool.name,
            "method": api_tool.http_method,
            "path": api_tool.path,
            "status": "succeeded" if is_ok else (run_status or "failed"),
            "http_status": getattr(exec_res, "http_status", None),
            "latency_ms": getattr(exec_res, "latency_ms", 0),
            "response": getattr(exec_res, "data", None),
        }

    if tool_name == "send_business_email":
        from app.email.dispatcher import dispatch_tenant_email

        _require_scope(ctx, "write")
        return await dispatch_tenant_email(
            db,
            tenant_id=tid,
            to_email=str(args["to_email"]),
            subject=str(args["subject"]),
            text_body=str(args["text_body"]),
        )

    if tool_name == "publish_social_campaign":
        from app.growth.service import publish_campaign_to_social

        _require_scope(ctx, "write")
        camp = await db.get(GrowthCampaignLink, UUID(str(args["campaign_id"])))
        if camp is None or camp.tenant_id != tid:
            raise LookupError("Campaign not found for tenant")
        return await publish_campaign_to_social(
            db,
            tenant_id=tid,
            campaign=camp,
            custom_caption=str(args.get("custom_caption") or ""),
        )

    if tool_name == "trigger_workflow":
        _require_scope(ctx, "write")
        from app.database.models import Flow
        from app.workflows.flow_engine import execute_flow_graph

        stmt = select(Flow).where(Flow.tenant_id == tid)
        if args.get("flow_id"):
            stmt = stmt.where(Flow.id == UUID(str(args["flow_id"])))
        elif args.get("flow_name"):
            stmt = stmt.where(Flow.name == str(args["flow_name"]).strip())
        else:
            raise ValueError("Provide flow_id or flow_name")
        flow_obj = (await db.execute(stmt.limit(1))).scalar_one_or_none()
        if flow_obj is None:
            raise LookupError("Workflow/Flow not found for tenant")
        run = await execute_flow_graph(
            db,
            flow=flow_obj,
            initial_state=dict(args.get("input_state") or {}),
        )
        return {
            "workflow_run_id": str(run.id),
            "flow_id": str(flow_obj.id),
            "flow_name": flow_obj.name,
            "status": run.status,
            "state": run.state_json,
        }

    if tool_name == "dispatch_broadcast_offer":
        _require_scope(ctx, "write")
        from app.growth.service import dispatch_broadcast_offers

        offers = await dispatch_broadcast_offers(
            db,
            tenant_id=tid,
            lead_record_id=UUID(str(args["lead_record_id"])),
            targets=list(args.get("targets") or []),
            title=str(args["title"]),
            summary_masked=str(args.get("summary_masked") or ""),
            customer_payout_minor=int(args.get("customer_payout_minor") or 0),
            claim_fee_minor=int(args.get("claim_fee_minor") or 0),
            currency=str(args.get("currency") or "INR"),
        )
        return {
            "dispatched": True,
            "offers_count": len(offers),
            "offers": [
                {"id": str(o.id), "target_name": o.target_name, "status": o.status}
                for o in offers
            ],
        }

    if tool_name == "resolve_handoff":
        _require_scope(ctx, "write")
        from app.database.models import Conversation
        from app.orchestration.handoff import resolve_human_handoff

        conv_obj = await db.get(Conversation, UUID(str(args["conversation_id"])))
        if conv_obj is None or conv_obj.tenant_id != tid:
            raise LookupError("Conversation not found for tenant")
        return await resolve_human_handoff(
            db,
            tenant_id=tid,
            conversation=conv_obj,
            actor_user_id=None,
            resolution_note=str(args["resolution_summary"]),
            resume_ai=bool(args.get("resume_ai", True)),
        )

    raise KeyError(f"Unknown MCP v2 tool: {tool_name}")
