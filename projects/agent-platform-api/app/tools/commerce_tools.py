"""Universal Commerce & Brain Tools wired into Unified Registry for autonomous Quote-to-Cash & Rule Checks."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.commerce.quotation_service import build_signed_file_url, create_or_revise_quotation
from app.commerce.rules_engine import (
    calculate_commission_split,
    calculate_emi,
    calculate_line_totals,
    evaluate_business_rules,
)
from app.database.models import (
    BusinessInvoice,
    BusinessRule,
    CatalogItem,
    LeadRecord,
    Quotation,
    Tenant,
)
from app.domains.registry import validate_domain_payload
from app.llm.base import ToolSpec
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

COMMERCE_TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="search_catalog_and_compare",
        description=(
            "Search the tenant's live product, service, mobile app, subscription, or rate-card catalog "
            "to get verified prices, GST rates, stock, install links, and attributes."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Product, service, app, or vehicle keyword"},
                "item_type": {
                    "type": "string",
                    "enum": ["all", "product", "service", "app", "subscription", "rate_card", "package"],
                },
                "category": {"type": "string"},
            },
            "required": [],
        },
    ),
    ToolSpec(
        name="check_business_rule",
        description=(
            "Deterministically validate service zones (e.g. allowed cities), missing required domain fields, "
            "bulk discounts, negotiation caps, and advance payment requirements BEFORE promising or booking."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "domain_adapter": {"type": "string", "description": "commerce | app_sell | cab | clinic | b2b_service | finance | real_estate | general"},
                "item_type": {"type": "string"},
                "context": {"type": "object", "description": "Key-value fields such as city, pickup, drop, qty, requested_discount_pct, total_minor"},
            },
            "required": ["context"],
        },
    ),
    ToolSpec(
        name="calculate_math",
        description="Run exact deterministic calculations for EMI, GST/discount quote totals, or commission split. Never do mental math.",
        parameters_schema={
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["quote_totals", "emi", "commission_split"]},
                "params": {"type": "object"},
            },
            "required": ["mode", "params"],
        },
    ),
    ToolSpec(
        name="create_and_send_quotation",
        description=(
            "Generate an official itemized Quotation (QT-...) with deterministic GST & rules, branded PDF, "
            "optional Payment Link for advance/full amount, and automatic email delivery."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "domain_adapter": {"type": "string"},
                "customer_name": {"type": "string"},
                "customer_email": {"type": "string"},
                "customer_phone": {"type": "string"},
                "buyer_state": {"type": "string"},
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "sku_code": {"type": "string"},
                            "title": {"type": "string"},
                            "qty": {"type": "number"},
                            "unit_price_minor": {"type": "integer"},
                            "tax_rate_bps": {"type": "integer"},
                        },
                    },
                },
                "context": {"type": "object"},
                "requested_discount_pct": {"type": "number"},
                "create_payment_link": {"type": "boolean"},
                "send_email": {"type": "boolean"},
            },
            "required": ["items"],
        },
    ),
    ToolSpec(
        name="query_business_records",
        description="Look up existing leads, orders, bookings, quotations, or tax invoices for a customer or reference code.",
        parameters_schema={
            "type": "object",
            "properties": {
                "contact_query": {"type": "string", "description": "Customer phone, email, or name"},
                "reference_code": {"type": "string", "description": "Quote (QT-...) or Invoice (INV-...) number"},
                "workflow_stage": {"type": "string"},
            },
            "required": [],
        },
    ),
]


async def execute_commerce_tool(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Execute one of the deterministic Universal Commerce & Brain tools."""
    args = dict(arguments or {})

    if tool_name == "search_catalog_and_compare":
        q = str(args.get("query") or "").strip()
        item_type = str(args.get("item_type") or "all").strip().lower()
        category = str(args.get("category") or "").strip().lower()
        stmt = select(CatalogItem).where(CatalogItem.tenant_id == tenant_id, CatalogItem.is_active.is_(True))
        if item_type and item_type != "all":
            stmt = stmt.where(CatalogItem.item_type == item_type)
        if category:
            stmt = stmt.where(CatalogItem.category == category)
        if q:
            pat = f"%{q}%"
            stmt = stmt.where(
                or_(
                    CatalogItem.name.ilike(pat),
                    CatalogItem.sku_code.ilike(pat),
                    CatalogItem.description.ilike(pat),
                    CatalogItem.category.ilike(pat),
                )
            )
        rows = (await db.execute(stmt.order_by(desc(CatalogItem.created_at)).limit(15))).scalars().all()
        return {
            "count": len(rows),
            "items": [
                {
                    "sku_code": r.sku_code,
                    "name": r.name,
                    "item_type": r.item_type,
                    "category": r.category,
                    "unit": r.unit,
                    "price_major": round(r.base_price_minor / 100.0, 2),
                    "base_price_minor": r.base_price_minor,
                    "currency": r.currency,
                    "gst_pct": round(r.tax_rate_bps / 100.0, 2),
                    "stock_qty": r.stock_qty,
                    "checkout_mode": r.checkout_mode,
                    "install_url_android": r.install_url_android,
                    "install_url_ios": r.install_url_ios,
                    "attributes": r.attributes_json or {},
                }
                for r in rows
            ],
        }

    if tool_name == "check_business_rule":
        adapter_key = str(args.get("domain_adapter") or "general").strip().lower()
        item_type = str(args.get("item_type") or "all").strip().lower()
        ctx = dict(args.get("context") or {})
        rule_rows = (
            await db.execute(
                select(BusinessRule).where(
                    BusinessRule.tenant_id == tenant_id,
                    BusinessRule.is_active.is_(True),
                )
            )
        ).scalars().all()
        rules_dicts = [
            {
                "name": r.name,
                "rule_type": r.rule_type,
                "applies_to_item_type": r.applies_to_item_type,
                "condition_json": r.condition_json or {},
                "action_json": r.action_json or {},
                "priority": r.priority,
                "is_active": r.is_active,
            }
            for r in rule_rows
        ]
        return {
            "domain_validation": validate_domain_payload(adapter_key, ctx),
            "rules_evaluation": evaluate_business_rules(rules_dicts, item_type=item_type, context=ctx),
        }

    if tool_name == "calculate_math":
        mode = str(args.get("mode") or "quote_totals").strip().lower()
        p = dict(args.get("params") or {})
        if mode == "emi":
            return calculate_emi(
                principal_inr=float(p.get("principal_inr", 0)),
                annual_rate_pct=float(p.get("annual_rate_pct", 0)),
                tenure_months=int(p.get("tenure_months", 12)),
            )
        if mode == "commission_split":
            return calculate_commission_split(
                gross_minor=int(p.get("gross_minor", 0)),
                commission_pct=float(p.get("commission_pct", 0)),
                fixed_fee_minor=int(p.get("fixed_fee_minor", 0)),
            )
        return calculate_line_totals(
            list(p.get("line_items") or []),
            buyer_state=str(p.get("buyer_state") or ""),
            seller_state=str(p.get("seller_state") or ""),
            extra_discount_pct=float(p.get("extra_discount_pct", 0)),
            extra_discount_minor=int(p.get("extra_discount_minor", 0)),
            advance_minor=p.get("advance_minor"),
            advance_pct=p.get("advance_pct"),
        )

    if tool_name == "create_and_send_quotation":
        tenant = await db.get(Tenant, tenant_id)
        if tenant is None:
            return {"error": "Tenant not found"}
        return await create_or_revise_quotation(
            db,
            tenant=tenant,
            domain_adapter=str(args.get("domain_adapter") or tenant.industry or "general"),
            customer_name=str(args.get("customer_name") or ""),
            customer_email=str(args.get("customer_email") or ""),
            customer_phone=str(args.get("customer_phone") or ""),
            buyer_state=str(args.get("buyer_state") or ""),
            items_input=list(args.get("items") or []),
            context=dict(args.get("context") or {}),
            requested_discount_pct=float(args.get("requested_discount_pct") or 0.0),
            create_payment_link_flag=bool(args.get("create_payment_link", True)),
            send_email_flag=bool(args.get("send_email", bool(args.get("customer_email")))),
        )

    if tool_name == "query_business_records":
        contact_q = str(args.get("contact_query") or "").strip()
        ref = str(args.get("reference_code") or "").strip()
        stage = str(args.get("workflow_stage") or "").strip().lower()

        lead_stmt = select(LeadRecord).where(LeadRecord.tenant_id == tenant_id)
        if ref:
            lead_stmt = lead_stmt.where(LeadRecord.reference_code.ilike(f"%{ref}%"))
        if stage:
            lead_stmt = lead_stmt.where(LeadRecord.workflow_stage == stage)
        if contact_q:
            pat = f"%{contact_q}%"
            lead_stmt = lead_stmt.where(
                or_(LeadRecord.customer_name.ilike(pat), LeadRecord.contact_info.ilike(pat))
            )
        leads = (await db.execute(lead_stmt.order_by(desc(LeadRecord.created_at)).limit(10))).scalars().all()

        inv_stmt = select(BusinessInvoice).where(BusinessInvoice.tenant_id == tenant_id)
        if ref:
            inv_stmt = inv_stmt.where(BusinessInvoice.invoice_number.ilike(f"%{ref}%"))
        invoices = (await db.execute(inv_stmt.order_by(desc(BusinessInvoice.issued_at)).limit(5))).scalars().all()

        q_stmt = select(Quotation).where(Quotation.tenant_id == tenant_id)
        if ref:
            q_stmt = q_stmt.where(Quotation.quote_number.ilike(f"%{ref}%"))
        quotes = (await db.execute(q_stmt.order_by(desc(Quotation.created_at)).limit(5))).scalars().all()

        return {
            "records": [
                {
                    "id": str(l.id),
                    "reference_code": l.reference_code,
                    "customer_name": l.customer_name,
                    "contact_info": l.contact_info,
                    "intent_type": l.intent_type,
                    "workflow_stage": l.workflow_stage,
                    "amount_major": round(l.amount_minor / 100.0, 2),
                    "paid_major": round(l.paid_minor / 100.0, 2),
                }
                for l in leads
            ],
            "quotations": [
                {
                    "quote_number": q.quote_number,
                    "status": q.status,
                    "total_major": round(q.total_minor / 100.0, 2),
                    "pdf_url": build_signed_file_url(file_id=q.pdf_file_id, tenant_id=tenant_id),
                }
                for q in quotes
            ],
            "invoices": [
                {
                    "invoice_number": inv.invoice_number,
                    "status": inv.status,
                    "total_major": round(inv.total_minor / 100.0, 2),
                    "paid_major": round(inv.paid_minor / 100.0, 2),
                    "pdf_url": build_signed_file_url(file_id=inv.pdf_file_id, tenant_id=tenant_id),
                }
                for inv in invoices
            ],
        }

    return {"error": f"Unknown commerce tool '{tool_name}'"}
