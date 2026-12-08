"""Branded multi-industry Quotation & GST/Tax Invoice PDF generator backed by GeneratedFile."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from app.core.storage import storage_backend
from app.database.models import GeneratedFile
from app.domains.registry import get_domain_adapter
from app.files.router import _render_minimal_pdf, _sign_download_token
from sqlalchemy.ext.asyncio import AsyncSession


def _fmt_money(amount_minor: int, currency: str = "INR") -> str:
    return f"{currency.upper()} {amount_minor / 100.0:,.2f}"


async def generate_and_store_pdf(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    filename: str,
    title: str,
    lines: list[str],
) -> tuple[GeneratedFile, str]:
    """Render a valid PDF, persist via storage_backend + GeneratedFile, and return (record, signed_url)."""
    raw_bytes = _render_minimal_pdf(title, lines)
    safe_name = filename if filename.endswith(".pdf") else f"{filename}.pdf"
    stored_path = storage_backend.save_document(
        tenant_id=tenant_id,
        kb_id=tenant_id,
        filename=safe_name,
        data=raw_bytes,
    )
    rec = GeneratedFile(
        tenant_id=tenant_id,
        filename=safe_name,
        content_type="application/pdf",
        storage_path=stored_path,
    )
    db.add(rec)
    await db.flush()
    tok = _sign_download_token(file_id=rec.id, tenant_id=tenant_id, ttl_seconds=86400)
    return rec, f"/api/v1/files/download/{tok}"


async def render_quotation_pdf(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    tenant_name: str,
    quote_number: str,
    version: int,
    domain_adapter: str,
    customer_name: str,
    customer_email: str,
    customer_phone: str,
    currency: str,
    line_items: list[dict[str, Any]],
    subtotal_minor: int,
    discount_minor: int,
    tax_minor: int,
    tax_breakup: dict[str, Any],
    total_minor: int,
    advance_due_minor: int,
    valid_until: datetime | None,
    terms_text: str,
    payment_url: str = "",
) -> tuple[GeneratedFile, str]:
    adapter = get_domain_adapter(domain_adapter)
    doc_title = f"{tenant_name} - {adapter.quote_labels.get('title', 'Quotation')} ({quote_number} v{version})"
    buyer_label = adapter.quote_labels.get("buyer", "Prepared For")

    lines: list[str] = [
        f"Quote No: {quote_number} (Rev v{version})   |   Currency: {currency.upper()}",
        f"{buyer_label}: {customer_name or 'Valued Customer'}   |   Phone: {customer_phone or '-'}   |   Email: {customer_email or '-'}",
        f"Valid Until: {valid_until.strftime('%Y-%m-%d %H:%M UTC') if valid_until else '7 days from issue'}",
        "-" * 88,
        "Item / Description                         Qty    Unit Price         Tax         Total",
        "-" * 88,
    ]
    for li in line_items[:18]:
        title = str(li.get("title") or "Item")[:38].ljust(38)
        qty_str = f"{li.get('qty', 1):g} {str(li.get('unit', ''))[:5]}".rjust(8)
        unit_p = _fmt_money(int(li.get("unit_price_minor", 0)), currency).rjust(13)
        tax_p = _fmt_money(int(li.get("tax_minor", 0)), currency).rjust(11)
        tot_p = _fmt_money(int(li.get("line_total_minor", 0)), currency).rjust(13)
        lines.append(f"{title} {qty_str} {unit_p} {tax_p} {tot_p}")

    lines.append("-" * 88)
    lines.append(f"Subtotal: {_fmt_money(subtotal_minor, currency)}   |   Discount: -{_fmt_money(discount_minor, currency)}")
    cgst = int(tax_breakup.get("cgst_minor", 0))
    sgst = int(tax_breakup.get("sgst_minor", 0))
    igst = int(tax_breakup.get("igst_minor", 0))
    if igst > 0:
        lines.append(f"IGST: {_fmt_money(igst, currency)}   |   Total Tax: {_fmt_money(tax_minor, currency)}")
    else:
        lines.append(f"CGST: {_fmt_money(cgst, currency)}   |   SGST: {_fmt_money(sgst, currency)}   |   Total Tax: {_fmt_money(tax_minor, currency)}")
    lines.append(f"GRAND TOTAL: {_fmt_money(total_minor, currency)}   |   ADVANCE DUE: {_fmt_money(advance_due_minor, currency)}")
    if payment_url:
        lines.append(f"Accept & Pay Online: {payment_url}")
    if terms_text:
        lines.append(f"Terms: {terms_text[:110]}")

    return await generate_and_store_pdf(
        db,
        tenant_id=tenant_id,
        filename=f"{quote_number}_v{version}.pdf",
        title=doc_title,
        lines=lines,
    )


async def render_invoice_pdf(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    invoice_number: str,
    invoice_type: str,
    domain_adapter: str,
    seller_details: dict[str, Any],
    buyer_details: dict[str, Any],
    currency: str,
    line_items: list[dict[str, Any]],
    subtotal_minor: int,
    discount_minor: int,
    tax_minor: int,
    tax_breakup: dict[str, Any],
    total_minor: int,
    paid_minor: int,
    balance_due_minor: int,
    status: str,
    issued_at: datetime,
) -> tuple[GeneratedFile, str]:
    adapter = get_domain_adapter(domain_adapter)
    seller_name = str(seller_details.get("name") or "Business")
    inv_label = adapter.invoice_labels.get("title", "Tax Invoice") if invoice_type == "tax_invoice" else "Payment Receipt"
    doc_title = f"{seller_name} - {inv_label} ({invoice_number})"

    lines: list[str] = [
        f"Invoice No: {invoice_number}   |   Status: {status.upper()}   |   Date: {issued_at.strftime('%Y-%m-%d %H:%M UTC')}",
        f"Seller: {seller_name}   |   GSTIN: {seller_details.get('gstin') or 'N/A'}",
        f"Buyer: {buyer_details.get('name') or 'Customer'}   |   Phone: {buyer_details.get('phone') or '-'}   |   Email: {buyer_details.get('email') or '-'}",
        "-" * 88,
        "Item / Description                         Qty    Unit Price         Tax         Total",
        "-" * 88,
    ]
    for li in line_items[:18]:
        title = str(li.get("title") or "Item")[:38].ljust(38)
        qty_str = f"{li.get('qty', 1):g} {str(li.get('unit', ''))[:5]}".rjust(8)
        unit_p = _fmt_money(int(li.get("unit_price_minor", 0)), currency).rjust(13)
        tax_p = _fmt_money(int(li.get("tax_minor", 0)), currency).rjust(11)
        tot_p = _fmt_money(int(li.get("line_total_minor", 0)), currency).rjust(13)
        lines.append(f"{title} {qty_str} {unit_p} {tax_p} {tot_p}")

    lines.append("-" * 88)
    lines.append(f"Subtotal: {_fmt_money(subtotal_minor, currency)}   |   Discount: -{_fmt_money(discount_minor, currency)}")
    cgst = int(tax_breakup.get("cgst_minor", 0))
    sgst = int(tax_breakup.get("sgst_minor", 0))
    igst = int(tax_breakup.get("igst_minor", 0))
    if igst > 0:
        lines.append(f"IGST: {_fmt_money(igst, currency)}   |   Total Tax: {_fmt_money(tax_minor, currency)}")
    else:
        lines.append(f"CGST: {_fmt_money(cgst, currency)}   |   SGST: {_fmt_money(sgst, currency)}   |   Total Tax: {_fmt_money(tax_minor, currency)}")
    lines.append(f"INVOICE TOTAL: {_fmt_money(total_minor, currency)}")
    lines.append(f"AMOUNT PAID: {_fmt_money(paid_minor, currency)}   |   BALANCE DUE: {_fmt_money(balance_due_minor, currency)}")
    lines.append("Thank you for your business! This is a computer-generated invoice/receipt.")

    return await generate_and_store_pdf(
        db,
        tenant_id=tenant_id,
        filename=f"{invoice_number}.pdf",
        title=doc_title,
        lines=lines,
    )


async def render_credit_note_pdf(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    seller_name: str,
    credit_note_number: str,
    original_invoice_number: str,
    buyer_details: dict[str, Any],
    currency: str,
    refund_amount_minor: int,
    refund_id: str,
    reason: str,
    issued_at: datetime,
) -> tuple[GeneratedFile, str]:
    doc_title = f"{seller_name} - Credit Note ({credit_note_number})"
    lines: list[str] = [
        f"Credit Note No: {credit_note_number}   |   Date: {issued_at.strftime('%Y-%m-%d %H:%M UTC')}",
        f"Original Invoice: {original_invoice_number}   |   Gateway Refund Ref: {refund_id or 'manual'}",
        f"Buyer: {buyer_details.get('name') or 'Customer'}   |   Email: {buyer_details.get('email') or '-'}",
        "-" * 88,
        f"Refund Amount: {_fmt_money(refund_amount_minor, currency)}",
        f"Reason: {reason or 'Customer refund / order cancellation'}",
        "-" * 88,
        "This credit note confirms the refund against the referenced Tax Invoice.",
    ]
    return await generate_and_store_pdf(
        db,
        tenant_id=tenant_id,
        filename=f"{credit_note_number}.pdf",
        title=doc_title,
        lines=lines,
    )
