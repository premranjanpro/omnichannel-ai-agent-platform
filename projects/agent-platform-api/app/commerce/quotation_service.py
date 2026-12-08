"""Universal Multi-Industry Quotation-to-Cash & Auto-Invoice Settlement Service."""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from weakref import WeakValueDictionary

from app.commerce.pdf_renderer import render_credit_note_pdf, render_invoice_pdf, render_quotation_pdf
from app.commerce.rules_engine import calculate_line_totals, evaluate_business_rules
from app.database.models import (
    ApprovalRequest,
    AuditLog,
    BusinessInvoice,
    BusinessRule,
    CatalogItem,
    LeadRecord,
    PaymentLink,
    PaymentTransaction,
    Quotation,
    QuotationLineItem,
    Tenant,
)
from app.email.dispatcher import dispatch_tenant_email
from app.files.router import _sign_download_token
from app.payments.service import create_dynamic_payment_link
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_DOC_NUMBER_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_DOC_LAST_SEQ: dict[str, int] = {}


def _get_doc_lock(key: str) -> asyncio.Lock:
    lock = _DOC_NUMBER_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _DOC_NUMBER_LOCKS[key] = lock
    return lock


async def _next_doc_number(db: AsyncSession, *, tenant_id: UUID, prefix: str, model_cls: type) -> str:
    ym = datetime.now(UTC).strftime("%Y%m")
    num_col = getattr(model_cls, "quote_number", None) or model_cls.invoice_number
    like_prefix = f"{prefix}-{ym}-"
    lock_key = f"{tenant_id}:{like_prefix}"
    async with _get_doc_lock(lock_key):
        rows = (
            await db.execute(
                select(num_col).where(
                    model_cls.tenant_id == tenant_id,
                    num_col.like(f"{like_prefix}%"),
                )
            )
        ).scalars().all()
        max_seq = 0
        for val in rows:
            tail = str(val).rsplit("-", 1)[-1]
            if tail.isdigit():
                max_seq = max(max_seq, int(tail))
        next_seq = max(max_seq, _DOC_LAST_SEQ.get(lock_key, 0)) + 1
        _DOC_LAST_SEQ[lock_key] = next_seq
        return f"{like_prefix}{next_seq:04d}"


def build_signed_file_url(*, file_id: UUID | None, tenant_id: UUID) -> str:
    if file_id is None:
        return ""
    tok = _sign_download_token(file_id=file_id, tenant_id=tenant_id, ttl_seconds=86400)
    return f"/api/v1/files/download/{tok}"


async def create_or_revise_quotation(
    db: AsyncSession,
    *,
    tenant: Tenant,
    domain_adapter: str = "general",
    customer_name: str = "",
    customer_email: str = "",
    customer_phone: str = "",
    buyer_state: str = "",
    seller_state: str = "",
    currency: str = "INR",
    items_input: list[dict[str, Any]],
    context: dict[str, Any] | None = None,
    requested_discount_pct: float = 0.0,
    valid_hours: int = 72,
    terms_text: str = "Standard terms & taxes apply.",
    lead_record_id: UUID | None = None,
    customer_profile_id: UUID | None = None,
    replaces_quotation_id: UUID | None = None,
    create_payment_link_flag: bool = True,
    send_email_flag: bool = False,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    """Deterministically build a multi-industry Quotation, apply rules/GST, render PDF, link payment & email."""
    norm_currency = (currency or "INR").strip().upper() or "INR"
    ctx = dict(context or {})
    ctx["requested_discount_pct"] = float(requested_discount_pct or 0.0)

    # 1. Resolve & strictly validate CatalogItems, SKUs, and quantities
    if not items_input:
        raise ValueError("Quotation must include at least one line item")

    resolved_lines: list[dict[str, Any]] = []
    primary_item_type = "all"
    for idx, raw in enumerate(items_input):
        if not isinstance(raw, dict):
            raise ValueError(f"Line item #{idx + 1} must be an object")

        try:
            qty = float(raw.get("qty", 1))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Line item #{idx + 1} has invalid quantity") from exc
        if not math.isfinite(qty) or qty <= 0:
            raise ValueError(f"Line item #{idx + 1} quantity must be greater than 0 (got {qty})")

        cat_item: CatalogItem | None = None
        raw_cat_id = raw.get("catalog_item_id")
        raw_sku = str(raw.get("sku_code") or "").strip()

        if raw_cat_id:
            try:
                cat_uuid = UUID(str(raw_cat_id))
            except ValueError as exc:
                raise ValueError(f"Invalid catalog_item_id '{raw_cat_id}'") from exc
            cat_item = await db.get(CatalogItem, cat_uuid)
            if cat_item is None or cat_item.tenant_id != tenant.id or not getattr(cat_item, "is_active", True):
                raise ValueError(f"Catalog item '{raw_cat_id}' not found or inactive")
        elif raw_sku:
            cat_item = (
                await db.execute(
                    select(CatalogItem).where(
                        CatalogItem.tenant_id == tenant.id,
                        CatalogItem.sku_code == raw_sku.upper(),
                    )
                )
            ).scalar_one_or_none()
            if cat_item is None or not getattr(cat_item, "is_active", True):
                raise ValueError(f"Invalid or inactive SKU '{raw_sku}'")

        unit_price_minor = int(
            raw["unit_price_minor"]
            if raw.get("unit_price_minor") is not None
            else (cat_item.base_price_minor if cat_item else 0)
        )
        if unit_price_minor < 0:
            raise ValueError(f"Line item #{idx + 1} unit_price_minor cannot be negative")
        if cat_item is None and unit_price_minor <= 0:
            raise ValueError(f"Line item #{idx + 1} requires a valid catalog product/SKU or positive unit_price_minor")

        discount_minor = int(raw.get("discount_minor", 0))
        if discount_minor < 0:
            raise ValueError(f"Line item #{idx + 1} discount_minor cannot be negative")

        if cat_item is not None and primary_item_type == "all":
            primary_item_type = cat_item.item_type

        resolved_lines.append(
            {
                "catalog_item_id": str(cat_item.id) if cat_item else None,
                "sku_code": cat_item.sku_code if cat_item else raw_sku,
                "title": str(raw.get("title") or (cat_item.name if cat_item else "Item")),
                "qty": qty,
                "unit": str(raw.get("unit") or (cat_item.unit if cat_item else "unit")),
                "unit_price_minor": unit_price_minor,
                "discount_minor": discount_minor,
                "tax_rate_bps": int(
                    raw["tax_rate_bps"]
                    if raw.get("tax_rate_bps") is not None
                    else (cat_item.tax_rate_bps if cat_item else 0)
                ),
                "attributes": dict(raw.get("attributes") or {}),
            }
        )

    # 2. Evaluate active deterministic BusinessRules
    rule_rows = (
        await db.execute(
            select(BusinessRule).where(
                BusinessRule.tenant_id == tenant.id,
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
    prelim = calculate_line_totals(resolved_lines, buyer_state=buyer_state, seller_state=seller_state)
    ctx.setdefault("qty", sum(float(x["qty"]) for x in resolved_lines))
    ctx["total_minor"] = prelim["total_minor"]
    rule_eval = evaluate_business_rules(rules_dicts, item_type=primary_item_type, context=ctx)
    if not rule_eval["allowed"]:
        return {
            "blocked": True,
            "block_reasons": rule_eval["block_reasons"],
            "rules_evaluation": rule_eval,
        }

    # If requested discount exceeds AI cap, hold discount at cap and log ApprovalRequest
    applied_extra_disc = float(rule_eval["bulk_discount_pct"])
    if not rule_eval["requires_human_approval"]:
        applied_extra_disc += float(requested_discount_pct or 0.0)
    elif rule_eval["max_negotiable_discount_pct"] is not None:
        applied_extra_disc += float(rule_eval["max_negotiable_discount_pct"])

    totals = calculate_line_totals(
        resolved_lines,
        buyer_state=buyer_state,
        seller_state=seller_state,
        extra_discount_pct=applied_extra_disc,
        extra_discount_minor=int(rule_eval["bulk_discount_minor"]),
        advance_minor=rule_eval["advance_policy"]["advance_minor"],
        advance_pct=rule_eval["advance_policy"]["advance_pct"],
    )

    # 3. Versioning & Quote Number
    version_num = 1
    old_quote: Quotation | None = None
    if replaces_quotation_id is not None:
        old_quote = await db.get(Quotation, replaces_quotation_id)
        if old_quote is not None and old_quote.tenant_id == tenant.id:
            version_num = old_quote.version + 1
            if lead_record_id is None:
                lead_record_id = old_quote.lead_record_id

    quote_number = await _next_doc_number(db, tenant_id=tenant.id, prefix="QT", model_cls=Quotation)
    valid_until = datetime.now(UTC) + timedelta(hours=max(1, int(valid_hours)))

    # 4. Upsert Universal LeadRecord Deal Spine
    lead: LeadRecord | None = None
    if lead_record_id is not None:
        lead = await db.get(LeadRecord, lead_record_id)
        if lead is not None and lead.tenant_id != tenant.id:
            lead = None
    if lead is None:
        lead = LeadRecord(
            tenant_id=tenant.id,
            customer_profile_id=customer_profile_id,
            customer_name=customer_name.strip() or "Customer",
            contact_info=(customer_phone or customer_email).strip(),
            intent_type="quote",
            ai_score="hot",
            ai_analysis_summary=f"Quotation {quote_number} generated ({len(resolved_lines)} item(s))",
            budget_or_value=f"{norm_currency} {totals['total_minor'] / 100.0:.2f}",
            status="quoted",
            reference_code=quote_number,
            workflow_stage="quoted",
            domain_adapter=domain_adapter,
            amount_minor=totals["total_minor"],
            currency=norm_currency,
            domain_payload_json=ctx,
        )
        db.add(lead)
        await db.flush()
    else:
        lead.reference_code = quote_number
        lead.amount_minor = totals["total_minor"]
        lead.domain_adapter = domain_adapter
        if lead.workflow_stage not in {"confirmed", "closed_won"}:
            lead.workflow_stage = "quoted"
            lead.status = "quoted"

    # 5. Create Quotation + Normalized Line Items
    requires_approval = bool(rule_eval["requires_human_approval"])
    q = Quotation(
        tenant_id=tenant.id,
        lead_record_id=lead.id,
        customer_profile_id=customer_profile_id,
        quote_number=quote_number,
        version=version_num,
        domain_adapter=domain_adapter,
        status="pending_approval" if requires_approval else ("sent" if send_email_flag else "draft"),
        customer_name=customer_name.strip(),
        customer_email=customer_email.strip().lower(),
        customer_phone=customer_phone.strip(),
        buyer_state=buyer_state.strip(),
        seller_state=seller_state.strip(),
        currency=norm_currency,
        subtotal_minor=totals["subtotal_minor"],
        discount_minor=totals["discount_minor"],
        tax_minor=totals["tax_minor"],
        tax_breakup_json=totals["tax_breakup"],
        total_minor=totals["total_minor"],
        advance_due_minor=totals["advance_due_minor"],
        valid_until=valid_until,
        terms_text=terms_text.strip(),
        metadata_json={
            "rules_evaluation": rule_eval,
            "context": ctx,
            "create_payment_link_on_approval": bool(create_payment_link_flag),
            "send_email_on_approval": bool(send_email_flag),
        },
    )
    db.add(q)
    await db.flush()

    if old_quote is not None:
        old_quote.status = "superseded"
        old_quote.superseded_by_id = q.id

    for orig, calc in zip(resolved_lines, totals["line_items"], strict=False):
        db.add(
            QuotationLineItem(
                tenant_id=tenant.id,
                quotation_id=q.id,
                catalog_item_id=UUID(orig["catalog_item_id"]) if orig.get("catalog_item_id") else None,
                sku_code=calc["sku_code"],
                title=calc["title"],
                qty=calc["qty"],
                unit=calc["unit"],
                unit_price_minor=calc["unit_price_minor"],
                discount_minor=calc["discount_minor"],
                tax_rate_bps=calc["tax_rate_bps"],
                tax_minor=calc["tax_minor"],
                line_total_minor=calc["line_total_minor"],
                attributes_json=calc["attributes"],
            )
        )

    approval_req_id: str | None = None
    one_tap_approve_url: str | None = None
    one_tap_reject_url: str | None = None
    if requires_approval:
        import hashlib
        import json as _json

        from app.workflows.router import sign_approval_action_token

        ap_payload = {
            "quotation_id": str(q.id),
            "quote_number": quote_number,
            "reasons": rule_eval["approval_reasons"],
            "requested_discount_pct": requested_discount_pct,
        }
        ap_hash = hashlib.sha256(_json.dumps(ap_payload, sort_keys=True).encode("utf-8")).hexdigest()
        ap_req = ApprovalRequest(
            tenant_id=tenant.id,
            action_type="quotation_discount_or_threshold",
            payload_json=ap_payload,
            payload_hash=ap_hash,
            idempotency_key=f"quote_approval:{q.id}",
            status="pending",
        )
        db.add(ap_req)
        await db.flush()
        approval_req_id = str(ap_req.id)
        one_tap_approve_url = f"/api/v1/approvals/one-tap/{sign_approval_action_token(ap_req.id, tenant.id, 'approve')}"
        one_tap_reject_url = f"/api/v1/approvals/one-tap/{sign_approval_action_token(ap_req.id, tenant.id, 'reject')}"
        q.metadata_json = {**(q.metadata_json or {}), "approval_request_id": approval_req_id}
        lead.workflow_stage = "pending_approval"
        lead.status = "pending_approval"

    # 6. Optional PaymentLink tied directly to Quotation + LeadRecord (BLOCKED while approval is pending)
    payment_url = ""
    payment_link_obj: PaymentLink | None = None
    if not requires_approval and create_payment_link_flag and totals["advance_due_minor"] > 0:
        payment_link_obj = await create_dynamic_payment_link(
            db,
            scope="tenant",
            tenant_id=tenant.id,
            purpose="quotation",
            entity_type="quotation",
            entity_id=str(q.id),
            amount_minor=totals["advance_due_minor"],
            currency=q.currency,
            description=f"Payment for {quote_number} ({customer_name or 'Customer'})",
            payer_name=q.customer_name,
            payer_email=q.customer_email,
            payer_phone=q.customer_phone,
            created_by="commerce_engine",
            metadata_json={"quotation_id": str(q.id), "lead_record_id": str(lead.id), "quote_number": quote_number},
        )
        q.payment_link_id = payment_link_obj.id
        q.status = "pending_payment"
        lead.workflow_stage = "pending_payment"
        payment_url = f"/pay/{payment_link_obj.short_code}"

    # 7. Render Branded Quotation PDF
    pdf_file, pdf_url = await render_quotation_pdf(
        db,
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        quote_number=quote_number,
        version=version_num,
        domain_adapter=domain_adapter,
        customer_name=q.customer_name,
        customer_email=q.customer_email,
        customer_phone=q.customer_phone,
        currency=q.currency,
        line_items=totals["line_items"],
        subtotal_minor=q.subtotal_minor,
        discount_minor=q.discount_minor,
        tax_minor=q.tax_minor,
        tax_breakup=q.tax_breakup_json,
        total_minor=q.total_minor,
        advance_due_minor=q.advance_due_minor,
        valid_until=q.valid_until,
        terms_text=q.terms_text,
        payment_url=payment_url,
    )
    q.pdf_file_id = pdf_file.id

    # 8. Optional Transactional Email Dispatch (defer if human approval is required)
    email_result: dict[str, Any] | None = None
    if not requires_approval and send_email_flag and q.customer_email:
        subj = f"Quotation {quote_number} from {tenant.name} ({q.currency} {q.total_minor / 100.0:,.2f})"
        body_text = (
            f"Hi {q.customer_name or 'Customer'},\n\n"
            f"Please find your quotation {quote_number} (v{q.version}) from {tenant.name}.\n"
            f"Grand Total: {q.currency} {q.total_minor / 100.0:,.2f}\n"
            f"Advance Payable Now: {q.currency} {q.advance_due_minor / 100.0:,.2f}\n"
            f"Download Quote PDF: {pdf_url}\n"
            + (f"Accept & Pay Online: {payment_url}\n" if payment_url else "")
            + f"\nValid Until: {q.valid_until.strftime('%Y-%m-%d %H:%M UTC') if q.valid_until else '-'}\n"
        )
        email_result = await dispatch_tenant_email(
            db,
            tenant_id=tenant.id,
            to_email=q.customer_email,
            subject=subj,
            text_body=body_text,
            event_type="quotation_sent",
            recipient_role="customer",
            idempotency_key=f"quote_email:{q.id}:v{q.version}",
        )
        if email_result.get("status") == "sent":
            q.sent_channels_json = sorted(set([*(q.sent_channels_json or []), "email"]))

    db.add(
        AuditLog(
            tenant_id=tenant.id,
            actor_user_id=actor_user_id,
            action="quotation.created",
            target_type="quotation",
            target_id=str(q.id),
            details_json={"quote_number": quote_number, "total_minor": q.total_minor, "advance_due_minor": q.advance_due_minor},
        )
    )
    await db.commit()
    await db.refresh(q)

    return {
        "blocked": False,
        "id": str(q.id),
        "quote_number": q.quote_number,
        "version": q.version,
        "status": q.status,
        "lead_record_id": str(lead.id),
        "domain_adapter": q.domain_adapter,
        "customer_name": q.customer_name,
        "customer_email": q.customer_email,
        "customer_phone": q.customer_phone,
        "currency": q.currency,
        "subtotal_minor": q.subtotal_minor,
        "discount_minor": q.discount_minor,
        "tax_minor": q.tax_minor,
        "tax_breakup": q.tax_breakup_json,
        "total_minor": q.total_minor,
        "advance_due_minor": q.advance_due_minor,
        "valid_until": q.valid_until.isoformat() if q.valid_until else None,
        "pdf_url": pdf_url,
        "payment_link_id": str(payment_link_obj.id) if payment_link_obj else None,
        "payment_short_code": payment_link_obj.short_code if payment_link_obj else None,
        "payment_url": payment_url,
        "approval_request_id": approval_req_id,
        "approval_status": "pending" if requires_approval else "not_required",
        "one_tap_approve_url": one_tap_approve_url,
        "one_tap_reject_url": one_tap_reject_url,
        "line_items": totals["line_items"],
        "rules_evaluation": rule_eval,
        "email_dispatch": email_result,
    }


async def ensure_quotation_approved_for_payment(db: AsyncSession, *, quote: Quotation) -> None:
    """Block payment or invoice settlement while a quotation's human approval is pending or rejected."""
    if quote.status in {"pending_approval", "rejected"}:
        raise PermissionError(f"Quotation {quote.quote_number} is {quote.status} and cannot be paid")
    ap_row = (
        await db.execute(
            select(ApprovalRequest).where(
                ApprovalRequest.tenant_id == quote.tenant_id,
                ApprovalRequest.idempotency_key == f"quote_approval:{quote.id}",
            )
        )
    ).scalar_one_or_none()
    if ap_row is not None and ap_row.status not in {"approved", "executed"}:
        raise PermissionError(
            f"Quotation {quote.quote_number} requires human approval (current status: {ap_row.status})"
        )


async def ensure_payment_link_approved(db: AsyncSession, *, link: PaymentLink) -> None:
    """If a PaymentLink belongs to a Quotation, enforce human approval before checkout or webhook settlement."""
    if link.tenant_id is None:
        return
    meta = dict(link.metadata_json or {})
    quote: Quotation | None = None
    if meta.get("quotation_id"):
        try:
            quote = await db.get(Quotation, UUID(str(meta["quotation_id"])))
        except ValueError:
            quote = None
    if quote is None and link.entity_type == "quotation" and link.entity_id:
        try:
            quote = await db.get(Quotation, UUID(link.entity_id))
        except ValueError:
            quote = None
    if quote is None:
        quote = (
            await db.execute(
                select(Quotation).where(
                    Quotation.tenant_id == link.tenant_id,
                    Quotation.payment_link_id == link.id,
                )
            )
        ).scalar_one_or_none()
    if quote is not None:
        await ensure_quotation_approved_for_payment(db, quote=quote)


async def handle_quotation_approval_decision(
    db: AsyncSession,
    *,
    approval: ApprovalRequest,
    decision: str,
) -> dict[str, Any]:
    """Unlock payment link creation upon quotation approval, or mark quotation rejected."""
    raw_qid = (approval.payload_json or {}).get("quotation_id")
    if not raw_qid:
        return {}
    quote = await db.get(Quotation, UUID(str(raw_qid)))
    if quote is None:
        return {}

    lead = await db.get(LeadRecord, quote.lead_record_id) if quote.lead_record_id else None
    meta = dict(quote.metadata_json or {})

    if decision == "reject":
        if quote.status != "paid":
            quote.status = "rejected"
        if quote.payment_link_id is not None:
            existing_link = await db.get(PaymentLink, quote.payment_link_id)
            if existing_link is not None and existing_link.status != "paid":
                existing_link.status = "cancelled"
        if lead is not None and lead.workflow_stage not in {"confirmed", "closed_won"}:
            lead.workflow_stage = "rejected"
            lead.status = "rejected"
        db.add(
            AuditLog(
                tenant_id=quote.tenant_id,
                action="quotation.rejected",
                target_type="quotation",
                target_id=str(quote.id),
                details_json={"quote_number": quote.quote_number, "approval_id": str(approval.id)},
            )
        )
        await db.commit()
        return {"quotation_id": str(quote.id), "quotation_status": quote.status}

    # Approved: create PaymentLink if requested and advance_due_minor > 0
    create_link = bool(meta.get("create_payment_link_on_approval", True))
    send_email_flag = bool(meta.get("send_email_on_approval", False))
    payment_link_obj: PaymentLink | None = (
        await db.get(PaymentLink, quote.payment_link_id) if quote.payment_link_id else None
    )
    payment_url = f"/pay/{payment_link_obj.short_code}" if payment_link_obj else ""

    if create_link and payment_link_obj is None and quote.advance_due_minor > 0:
        payment_link_obj = await create_dynamic_payment_link(
            db,
            scope="tenant",
            tenant_id=quote.tenant_id,
            purpose="quotation",
            entity_type="quotation",
            entity_id=str(quote.id),
            amount_minor=quote.advance_due_minor,
            currency=quote.currency,
            description=f"Payment for {quote.quote_number} ({quote.customer_name or 'Customer'})",
            payer_name=quote.customer_name,
            payer_email=quote.customer_email,
            payer_phone=quote.customer_phone,
            created_by="commerce_approval",
            metadata_json={
                "quotation_id": str(quote.id),
                "lead_record_id": str(lead.id) if lead else None,
                "quote_number": quote.quote_number,
            },
        )
        quote.payment_link_id = payment_link_obj.id
        quote.status = "pending_payment"
        payment_url = f"/pay/{payment_link_obj.short_code}"
        if lead is not None and lead.workflow_stage not in {"confirmed", "closed_won"}:
            lead.workflow_stage = "pending_payment"
            lead.status = "quoted"
    elif quote.status == "pending_approval":
        quote.status = "approved"

    if send_email_flag and quote.customer_email:
        tenant = await db.get(Tenant, quote.tenant_id)
        t_name = tenant.name if tenant else "Business"
        pdf_url = build_signed_file_url(file_id=quote.pdf_file_id, tenant_id=quote.tenant_id) if quote.pdf_file_id else ""
        subj = f"Approved Quotation {quote.quote_number} from {t_name}"
        body_text = (
            f"Hi {quote.customer_name or 'Customer'},\n\n"
            f"Your quotation {quote.quote_number} (v{quote.version}) has been approved.\n"
            f"Grand Total: {quote.currency} {quote.total_minor / 100.0:,.2f}\n"
            f"Advance Payable Now: {quote.currency} {quote.advance_due_minor / 100.0:,.2f}\n"
            + (f"Download Quote PDF: {pdf_url}\n" if pdf_url else "")
            + (f"Accept & Pay Online: {payment_url}\n" if payment_url else "")
        )
        await dispatch_tenant_email(
            db,
            tenant_id=quote.tenant_id,
            to_email=quote.customer_email,
            subject=subj,
            text_body=body_text,
            event_type="quotation_sent",
            recipient_role="customer",
            idempotency_key=f"quote_email_approved:{quote.id}:v{quote.version}",
        )

    db.add(
        AuditLog(
            tenant_id=quote.tenant_id,
            action="quotation.approved",
            target_type="quotation",
            target_id=str(quote.id),
            details_json={"quote_number": quote.quote_number, "approval_id": str(approval.id)},
        )
    )
    await db.commit()
    return {
        "quotation_id": str(quote.id),
        "quotation_status": quote.status,
        "payment_link_id": str(payment_link_obj.id) if payment_link_obj else None,
        "payment_short_code": payment_link_obj.short_code if payment_link_obj else None,
        "payment_url": payment_url,
    }


async def settle_commerce_payment_for_link(
    db: AsyncSession,
    *,
    link: PaymentLink,
    tx: PaymentTransaction | None = None,
    paid_amount_minor: int | None = None,
) -> dict[str, Any] | None:
    """Idempotently settle a Quotation/Lead payment: close Lead, deduct stock, generate Tax Invoice PDF, & email."""
    if link.tenant_id is None:
        return None

    # Idempotency: never issue two BusinessInvoices for the same PaymentTransaction
    if tx is not None:
        existing_inv = (
            await db.execute(
                select(BusinessInvoice).where(
                    BusinessInvoice.tenant_id == link.tenant_id,
                    BusinessInvoice.payment_transaction_id == tx.id,
                )
            )
        ).scalar_one_or_none()
        if existing_inv is not None:
            return {
                "invoice_id": str(existing_inv.id),
                "invoice_number": existing_inv.invoice_number,
                "status": existing_inv.status,
                "pdf_url": build_signed_file_url(file_id=existing_inv.pdf_file_id, tenant_id=link.tenant_id),
                "already_issued": True,
            }

    meta = dict(link.metadata_json or {})
    quote: Quotation | None = None
    if meta.get("quotation_id"):
        quote = await db.get(Quotation, UUID(str(meta["quotation_id"])))
    if quote is None and link.entity_type == "quotation" and link.entity_id:
        try:
            quote = await db.get(Quotation, UUID(link.entity_id))
        except ValueError:
            quote = None
    if quote is None:
        quote = (
            await db.execute(
                select(Quotation).where(
                    Quotation.tenant_id == link.tenant_id,
                    Quotation.payment_link_id == link.id,
                )
            )
        ).scalar_one_or_none()

    lead: LeadRecord | None = None
    if quote is not None and quote.lead_record_id is not None:
        lead = await db.get(LeadRecord, quote.lead_record_id)
    elif meta.get("lead_record_id"):
        lead = await db.get(LeadRecord, UUID(str(meta["lead_record_id"])))

    if quote is None and lead is None:
        return None
    if quote is not None:
        await ensure_quotation_approved_for_payment(db, quote=quote)

    tenant = await db.get(Tenant, link.tenant_id)
    tenant_name = tenant.name if tenant else "Business"
    amount_paid = int(paid_amount_minor if paid_amount_minor is not None else (tx.amount_minor if tx else link.amount_minor))

    # Load quote line items & deduct tracked stock once
    snapshot_items: list[dict[str, Any]] = []
    if quote is not None:
        q_lines = (
            await db.execute(
                select(QuotationLineItem).where(QuotationLineItem.quotation_id == quote.id)
            )
        ).scalars().all()
        q_meta = dict(quote.metadata_json or {})
        should_deduct_stock = not bool(q_meta.get("stock_deducted"))
        for ql in q_lines:
            snapshot_items.append(
                {
                    "sku_code": ql.sku_code,
                    "title": ql.title,
                    "qty": ql.qty,
                    "unit": ql.unit,
                    "unit_price_minor": ql.unit_price_minor,
                    "discount_minor": ql.discount_minor,
                    "tax_rate_bps": ql.tax_rate_bps,
                    "tax_minor": ql.tax_minor,
                    "line_total_minor": ql.line_total_minor,
                }
            )
            if should_deduct_stock and ql.catalog_item_id is not None:
                cat = await db.get(CatalogItem, ql.catalog_item_id)
                if cat is not None and cat.stock_qty is not None:
                    cat.stock_qty = max(0, int(cat.stock_qty - int(round(ql.qty))))
        if should_deduct_stock:
            q_meta["stock_deducted"] = True
            quote.metadata_json = q_meta
        quote.status = "paid"

    total_minor = quote.total_minor if quote is not None else (lead.amount_minor if lead else amount_paid)
    if lead is not None:
        lead.paid_minor = int(lead.paid_minor or 0) + amount_paid
        fully_paid = lead.paid_minor >= total_minor > 0
        lead.workflow_stage = "closed_won" if fully_paid else "confirmed"
        lead.status = "won" if fully_paid else "confirmed"
        if fully_paid and lead.closed_at is None:
            lead.closed_at = datetime.now(UTC)
        total_paid_so_far = lead.paid_minor
    else:
        total_paid_so_far = amount_paid
        fully_paid = total_paid_so_far >= total_minor > 0

    balance_due = max(0, total_minor - total_paid_so_far)
    inv_status = "paid" if balance_due == 0 else "partially_paid"
    inv_type = "tax_invoice" if balance_due == 0 else "receipt"
    now = datetime.now(UTC)

    seller_details = {"name": tenant_name, "gstin": "", "state": quote.seller_state if quote else ""}
    buyer_details = {
        "name": (quote.customer_name if quote else link.payer_name) or (lead.customer_name if lead else "Customer"),
        "email": (quote.customer_email if quote else link.payer_email) or "",
        "phone": (quote.customer_phone if quote else link.payer_phone) or "",
        "state": quote.buyer_state if quote else "",
    }
    domain_adapter = quote.domain_adapter if quote else (lead.domain_adapter if lead else "general")

    # Balance payment against an existing partial invoice updates it instead of creating a duplicate
    inv: BusinessInvoice | None = None
    if meta.get("invoice_id"):
        try:
            cand_inv = await db.get(BusinessInvoice, UUID(str(meta["invoice_id"])))
            if cand_inv is not None and cand_inv.tenant_id == link.tenant_id:
                inv = cand_inv
        except ValueError:
            inv = None

    if inv is not None:
        inv.paid_minor = int(inv.paid_minor or 0) + amount_paid
        inv.balance_due_minor = max(0, int(inv.total_minor) - inv.paid_minor)
        inv.status = "paid" if inv.balance_due_minor == 0 else "partially_paid"
        inv.invoice_type = "tax_invoice" if inv.balance_due_minor == 0 else inv.invoice_type
        inv_number = inv.invoice_number
        inv_type = inv.invoice_type
        seller_details = dict(inv.seller_details_json or seller_details)
        buyer_details = dict(inv.buyer_details_json or buyer_details)
    else:
        inv_number = await _next_doc_number(db, tenant_id=link.tenant_id, prefix="INV", model_cls=BusinessInvoice)
        inv = BusinessInvoice(
            tenant_id=link.tenant_id,
            lead_record_id=lead.id if lead else None,
            quotation_id=quote.id if quote else None,
            payment_transaction_id=tx.id if tx else None,
            customer_profile_id=quote.customer_profile_id if quote else (lead.customer_profile_id if lead else None),
            invoice_number=inv_number,
            invoice_type=inv_type,
            domain_adapter=domain_adapter,
            seller_details_json=seller_details,
            buyer_details_json=buyer_details,
            line_items_snapshot_json=snapshot_items or [{"title": link.description or "Payment", "qty": 1, "unit": "unit", "unit_price_minor": amount_paid, "tax_minor": 0, "line_total_minor": amount_paid}],
            currency=link.currency,
            subtotal_minor=quote.subtotal_minor if quote else amount_paid,
            discount_minor=quote.discount_minor if quote else 0,
            tax_minor=quote.tax_minor if quote else 0,
            tax_breakup_json=quote.tax_breakup_json if quote else {"cgst_minor": 0, "sgst_minor": 0, "igst_minor": 0},
            total_minor=total_minor,
            paid_minor=total_paid_so_far,
            balance_due_minor=balance_due,
            status=inv_status,
            issued_at=now,
        )
        db.add(inv)
    await db.flush()

    pdf_file, pdf_url = await render_invoice_pdf(
        db,
        tenant_id=link.tenant_id,
        invoice_number=inv_number,
        invoice_type=inv_type,
        domain_adapter=domain_adapter,
        seller_details=seller_details,
        buyer_details=buyer_details,
        currency=inv.currency,
        line_items=inv.line_items_snapshot_json,
        subtotal_minor=inv.subtotal_minor,
        discount_minor=inv.discount_minor,
        tax_minor=inv.tax_minor,
        tax_breakup=inv.tax_breakup_json,
        total_minor=inv.total_minor,
        paid_minor=inv.paid_minor,
        balance_due_minor=inv.balance_due_minor,
        status=inv.status,
        issued_at=now,
    )
    inv.pdf_file_id = pdf_file.id

    # Emit modular domain event 'payment.settled' (subscribers e.g. post-payment workflows auto-run)
    import app.orchestration.autonomous_jobs  # noqa: F401
    from app.orchestration.interfaces import emit_platform_event

    await emit_platform_event(
        "payment.settled",
        db=db,
        tenant_id=link.tenant_id,
        lead_id=str(lead.id) if lead else None,
        quotation_id=str(quote.id) if quote else None,
        invoice_number=inv_number,
        amount_minor=int(amount_paid),
    )

    # Update GrowthCampaignLink conversion & revenue funnel attribution if lead came from a campaign
    if lead is not None and isinstance(lead.metadata_json, dict) and lead.metadata_json.get("campaign_code"):
        from app.database.models import GrowthCampaignLink

        camp_code = str(lead.metadata_json["campaign_code"]).strip()
        camp = (
            await db.execute(
                select(GrowthCampaignLink).where(
                    GrowthCampaignLink.tenant_id == link.tenant_id,
                    GrowthCampaignLink.short_code == camp_code,
                )
            )
        ).scalar_one_or_none()
        if camp is not None:
            camp.conversions_count = int(camp.conversions_count or 0) + 1
            camp.revenue_minor = int(camp.revenue_minor or 0) + int(amount_paid)

    buyer_email = str(buyer_details.get("email") or "").strip()
    if buyer_email:
        await dispatch_tenant_email(
            db,
            tenant_id=link.tenant_id,
            to_email=buyer_email,
            subject=f"{'Tax Invoice' if inv_type == 'tax_invoice' else 'Payment Receipt'} {inv_number} — {tenant_name}",
            text_body=(
                f"Hi {buyer_details['name']},\n\n"
                f"Payment received! Your {'Tax Invoice' if inv_type == 'tax_invoice' else 'Payment Receipt'} {inv_number} is ready.\n"
                f"Amount Paid: {inv.currency} {inv.paid_minor / 100.0:,.2f}\n"
                f"Balance Due: {inv.currency} {inv.balance_due_minor / 100.0:,.2f}\n"
                f"Download PDF: {pdf_url}\n"
            ),
            event_type="invoice_issued",
            recipient_role="customer",
            idempotency_key=f"invoice_email:{inv.id}",
        )

    db.add(
        AuditLog(
            tenant_id=link.tenant_id,
            actor_user_id=None,
            action="invoice.issued",
            target_type="business_invoice",
            target_id=str(inv.id),
            details_json={"invoice_number": inv_number, "lead_stage": lead.workflow_stage if lead else None, "paid_minor": inv.paid_minor},
        )
    )
    await db.flush()
    return {
        "invoice_id": str(inv.id),
        "invoice_number": inv.invoice_number,
        "invoice_type": inv.invoice_type,
        "status": inv.status,
        "paid_minor": inv.paid_minor,
        "balance_due_minor": inv.balance_due_minor,
        "lead_stage": lead.workflow_stage if lead else None,
        "pdf_url": pdf_url,
    }


async def create_invoice_balance_payment_link(
    db: AsyncSession,
    *,
    invoice: BusinessInvoice,
    amount_minor: int | None = None,
) -> dict[str, Any]:
    """Create a PaymentLink for the remaining balance (or custom installment) on a partial invoice."""
    due = int(invoice.balance_due_minor or 0)
    if due <= 0:
        raise ValueError("Invoice has no remaining balance due")
    pay_amt = int(amount_minor) if amount_minor is not None else due
    if pay_amt <= 0 or pay_amt > due:
        raise ValueError(f"Balance payment amount must be between 1 and {due} (got {pay_amt})")

    buyer = dict(invoice.buyer_details_json or {})
    link = await create_dynamic_payment_link(
        db,
        scope="tenant",
        tenant_id=invoice.tenant_id,
        purpose="invoice_balance",
        entity_type="business_invoice",
        entity_id=str(invoice.id),
        amount_minor=pay_amt,
        currency=invoice.currency,
        description=f"Balance payment for {invoice.invoice_number}",
        payer_name=str(buyer.get("name") or "Customer"),
        payer_email=str(buyer.get("email") or ""),
        payer_phone=str(buyer.get("phone") or ""),
        created_by="commerce_balance",
        metadata_json={
            "invoice_id": str(invoice.id),
            "quotation_id": str(invoice.quotation_id) if invoice.quotation_id else None,
            "lead_record_id": str(invoice.lead_record_id) if invoice.lead_record_id else None,
        },
    )
    return {
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "payment_link_id": str(link.id),
        "short_code": link.short_code,
        "checkout_url": f"/pay/{link.short_code}",
        "portal_url": f"/api/v1/commerce/portal/{link.short_code}",
        "amount_minor": link.amount_minor,
        "currency": link.currency,
    }


async def refund_business_invoice(
    db: AsyncSession,
    *,
    invoice: BusinessInvoice,
    refund_amount_minor: int | None = None,
    reason: str = "Customer refund",
    restock: bool = True,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    """Execute gateway refund (if online tx), restock inventory, update invoice, and issue Credit Note PDF."""
    from app.core.vault import decrypt_secret_dict
    from app.database.models import PaymentGatewayConfig, SecretVaultEntry
    from app.payments.gateways.common import is_mock_credentials
    from app.payments.registry import get_payment_provider

    paid = int(invoice.paid_minor or 0)
    if paid <= 0:
        raise ValueError("Invoice has no refundable paid balance")
    amt = int(refund_amount_minor) if refund_amount_minor is not None else paid
    if amt <= 0 or amt > paid:
        raise ValueError(f"Refund amount must be between 1 and {paid} (got {amt})")

    refund_id = f"manual_rfnd_{invoice.invoice_number}"
    if invoice.payment_transaction_id is not None:
        tx = await db.get(PaymentTransaction, invoice.payment_transaction_id)
        if tx is not None and tx.provider_payment_id:
            gw = await db.get(PaymentGatewayConfig, tx.gateway_config_id)
            vault = await db.get(SecretVaultEntry, gw.vault_entry_id) if gw else None
            creds = decrypt_secret_dict(vault.encrypted_blob) if vault else {}
            provider_key = "mock" if (tx.provider == "mock" or is_mock_credentials(creds)) else tx.provider
            adapter = get_payment_provider(provider_key)
            if adapter is not None:
                rfnd = adapter.refund(
                    tx.provider_payment_id,
                    mode=tx.mode,
                    credentials=creds,
                    amount_minor=amt,
                    idempotency_key=f"inv_rfnd:{invoice.id}:{amt}",
                )
                refund_id = rfnd.refund_id or refund_id
                if amt >= paid:
                    tx.status = "refunded"

    # Restock catalog items on full refund when requested
    if restock and amt >= paid and invoice.quotation_id is not None:
        quote = await db.get(Quotation, invoice.quotation_id)
        if quote is not None:
            q_meta = dict(quote.metadata_json or {})
            if q_meta.get("stock_deducted") and not q_meta.get("stock_restocked"):
                q_lines = (
                    await db.execute(select(QuotationLineItem).where(QuotationLineItem.quotation_id == quote.id))
                ).scalars().all()
                for ql in q_lines:
                    if ql.catalog_item_id is not None:
                        cat = await db.get(CatalogItem, ql.catalog_item_id)
                        if cat is not None and cat.stock_qty is not None:
                            cat.stock_qty = int(cat.stock_qty) + int(round(ql.qty))
                q_meta["stock_restocked"] = True
                quote.metadata_json = q_meta
            if amt >= paid:
                quote.status = "refunded"

    invoice.paid_minor = paid - amt
    invoice.balance_due_minor = max(0, int(invoice.total_minor) - invoice.paid_minor)
    invoice.status = "refunded" if invoice.paid_minor == 0 else "partially_refunded"

    cn_seq = int(
        (
            await db.execute(
                select(func.count(AuditLog.id)).where(
                    AuditLog.tenant_id == invoice.tenant_id,
                    AuditLog.action == "invoice.refunded",
                )
            )
        ).scalar_one()
        or 0
    )
    cn_number = f"CN-{datetime.now(UTC).strftime('%Y%m')}-{cn_seq + 1:04d}"
    now = datetime.now(UTC)
    seller_name = str((invoice.seller_details_json or {}).get("name") or "Business")
    buyer_details = dict(invoice.buyer_details_json or {})

    cn_file, cn_pdf_url = await render_credit_note_pdf(
        db,
        tenant_id=invoice.tenant_id,
        seller_name=seller_name,
        credit_note_number=cn_number,
        original_invoice_number=invoice.invoice_number,
        buyer_details=buyer_details,
        currency=invoice.currency,
        refund_amount_minor=amt,
        refund_id=refund_id,
        reason=reason,
        issued_at=now,
    )

    tb = dict(invoice.tax_breakup_json or {})
    tb["credit_note_number"] = cn_number
    tb["credit_note_file_id"] = str(cn_file.id)
    tb["refund_id"] = refund_id
    tb["refunded_minor"] = int(tb.get("refunded_minor", 0)) + amt
    invoice.tax_breakup_json = tb

    buyer_email = str(buyer_details.get("email") or "").strip()
    if buyer_email:
        await dispatch_tenant_email(
            db,
            tenant_id=invoice.tenant_id,
            to_email=buyer_email,
            subject=f"Credit Note {cn_number} for Invoice {invoice.invoice_number}",
            text_body=(
                f"Hi {buyer_details.get('name') or 'Customer'},\n\n"
                f"A refund of {invoice.currency} {amt / 100.0:,.2f} has been processed for {invoice.invoice_number}.\n"
                f"Credit Note: {cn_number} (Ref: {refund_id})\n"
                f"Download Credit Note PDF: {cn_pdf_url}\n"
            ),
            event_type="credit_note_issued",
            recipient_role="customer",
            idempotency_key=f"cn_email:{invoice.id}:{cn_number}",
        )

    db.add(
        AuditLog(
            tenant_id=invoice.tenant_id,
            actor_user_id=actor_user_id,
            action="invoice.refunded",
            target_type="business_invoice",
            target_id=str(invoice.id),
            details_json={
                "invoice_number": invoice.invoice_number,
                "credit_note_number": cn_number,
                "refund_id": refund_id,
                "refund_amount_minor": amt,
                "status": invoice.status,
            },
        )
    )
    await db.commit()
    return {
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "status": invoice.status,
        "refund_id": refund_id,
        "refund_amount_minor": amt,
        "paid_minor": invoice.paid_minor,
        "credit_note_number": cn_number,
        "credit_note_pdf_url": cn_pdf_url,
    }


async def recover_abandoned_quotations(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    min_age_hours: int = 24,
) -> dict[str, Any]:
    """Send polite idempotent recovery reminders for unpaid pending_payment quotations."""
    cutoff = datetime.now(UTC) - timedelta(hours=max(0, int(min_age_hours)))
    quotes = (
        await db.execute(
            select(Quotation).where(
                Quotation.tenant_id == tenant_id,
                Quotation.status == "pending_payment",
                Quotation.created_at <= cutoff,
            )
        )
    ).scalars().all()

    tenant = await db.get(Tenant, tenant_id)
    t_name = tenant.name if tenant else "Business"
    recovered: list[dict[str, Any]] = []

    for q in quotes:
        if not q.payment_link_id or not q.customer_email:
            continue
        link = await db.get(PaymentLink, q.payment_link_id)
        if link is None or link.status == "paid":
            continue
        q_meta = dict(q.metadata_json or {})
        if q_meta.get("recovery_sent"):
            continue
        portal_url = f"/api/v1/commerce/portal/{link.short_code}"
        email_res = await dispatch_tenant_email(
            db,
            tenant_id=tenant_id,
            to_email=q.customer_email,
            subject=f"Reminder: Complete your quotation {q.quote_number} with {t_name}",
            text_body=(
                f"Hi {q.customer_name or 'Customer'},\n\n"
                f"Your quotation {q.quote_number} ({q.currency} {q.total_minor / 100.0:,.2f}) is awaiting payment.\n"
                f"View Quote & Pay Online: {portal_url}\n"
            ),
            event_type="quotation_recovery",
            recipient_role="customer",
            idempotency_key=f"quote_recovery:{q.id}",
        )
        q_meta["recovery_sent"] = True
        q.metadata_json = q_meta
        recovered.append(
            {
                "quotation_id": str(q.id),
                "quote_number": q.quote_number,
                "email": q.customer_email,
                "email_status": email_res.get("status"),
            }
        )
    await db.commit()
    return {"recovered_count": len(recovered), "quotations": recovered}


async def compute_funnel_roi_analytics(db: AsyncSession, *, tenant_id: UUID) -> dict[str, Any]:
    """Compute real business funnel conversion and revenue ROI metrics for a tenant."""
    from app.database.models import Conversation

    conversations_count = int(
        (await db.execute(select(func.count(Conversation.id)).where(Conversation.tenant_id == tenant_id))).scalar_one()
        or 0
    )
    leads_count = int(
        (await db.execute(select(func.count(LeadRecord.id)).where(LeadRecord.tenant_id == tenant_id))).scalar_one() or 0
    )
    quotes = (await db.execute(select(Quotation).where(Quotation.tenant_id == tenant_id))).scalars().all()
    invoices = (await db.execute(select(BusinessInvoice).where(BusinessInvoice.tenant_id == tenant_id))).scalars().all()

    quotations_count = len(quotes)
    pending_approval_count = sum(1 for q in quotes if q.status == "pending_approval")
    pending_payment_count = sum(1 for q in quotes if q.status == "pending_payment")
    paid_quotes_count = sum(1 for q in quotes if q.status == "paid")

    invoices_count = len(invoices)
    paid_invoices_count = sum(1 for inv in invoices if inv.status in {"paid", "partially_paid"})
    gross_billed_minor = sum(int(inv.total_minor or 0) for inv in invoices)
    collected_revenue_minor = sum(int(inv.paid_minor or 0) for inv in invoices)
    outstanding_balance_minor = sum(int(inv.balance_due_minor or 0) for inv in invoices)
    refunded_minor = sum(int((inv.tax_breakup_json or {}).get("refunded_minor", 0)) for inv in invoices)

    quote_to_paid_pct = round((paid_quotes_count / quotations_count) * 100.0, 2) if quotations_count > 0 else 0.0
    avg_invoice_minor = int(round(collected_revenue_minor / invoices_count)) if invoices_count > 0 else 0

    return {
        "tenant_id": str(tenant_id),
        "funnel": {
            "conversations_count": conversations_count,
            "leads_count": leads_count,
            "quotations_count": quotations_count,
            "pending_approval_count": pending_approval_count,
            "pending_payment_count": pending_payment_count,
            "paid_quotations_count": paid_quotes_count,
            "invoices_count": invoices_count,
            "paid_invoices_count": paid_invoices_count,
        },
        "revenue": {
            "gross_billed_minor": gross_billed_minor,
            "collected_revenue_minor": collected_revenue_minor,
            "outstanding_balance_minor": outstanding_balance_minor,
            "refunded_minor": refunded_minor,
            "net_revenue_minor": collected_revenue_minor,
            "avg_invoice_value_minor": avg_invoice_minor,
        },
        "conversion": {
            "quote_to_paid_conversion_pct": quote_to_paid_pct,
        },
    }
