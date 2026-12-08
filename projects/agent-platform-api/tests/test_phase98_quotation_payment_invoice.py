import hashlib
import hmac
import json
from uuid import uuid4

import pytest
from app.email.dispatcher import mock_sent_emails
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_phase2_quotation_pdf_payment_webhook_autoclose_and_tax_invoice(
    client: AsyncClient,
) -> None:
    suffix = uuid4().hex[:6]
    mock_sent_emails.clear()

    # 1. Register tenant + seed Shoes commerce pack + configure active mock Business Email + Razorpay gateway
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"StrideShoes {suffix}",
            "tenant_slug": f"strideshoes-{suffix}",
            "full_name": "Store Owner",
            "email": f"owner-{suffix}@strideshoes.in",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    seed_res = await client.post(
        "/api/v1/commerce/catalog/seed-starter",
        headers=headers,
        json={"domain": "commerce"},
    )
    assert seed_res.status_code == 201

    email_cfg = await client.post(
        "/api/v1/tenants/me/email-configs",
        headers=headers,
        json={
            "label": "Orders Mail",
            "provider": "mock",
            "from_name": "StrideShoes Orders",
            "from_email": "orders@strideshoes.in",
            "is_default": True,
        },
    )
    assert email_cfg.status_code == 201, email_cfg.text

    webhook_secret = "whsec_phase2_test_secret"
    gw_res = await client.post(
        "/api/v1/payments/gateways",
        headers=headers,
        json={
            "provider": "razorpay",
            "display_name": "Razorpay Test",
            "mode": "test",
            "is_default": True,
            "credentials": {
                "api_key": "mock_rzp_key",
                "api_secret": "mock_rzp_secret",
                "webhook_secret": webhook_secret,
            },
        },
    )
    assert gw_res.status_code == 201, gw_res.text
    gw_id = gw_res.json()["id"]

    # 2. Create Quote v1 for 10 pairs of SHOE-AIR-PRO (12% bulk discount + 12% GST + PDF + PaymentLink + Email)
    q1_res = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={
            "domain_adapter": "commerce",
            "customer_name": "Ankit Buyer",
            "customer_email": "ankit.buyer@example.com",
            "customer_phone": "+919876543210",
            "buyer_state": "Delhi",
            "seller_state": "Delhi",
            "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 10}],
            "create_payment_link": True,
            "send_email": True,
        },
    )
    assert q1_res.status_code == 201, q1_res.text
    q1 = q1_res.json()
    assert q1["quote_number"].startswith("QT-")
    assert q1["version"] == 1
    assert q1["discount_minor"] > 0  # 12% bulk discount applied deterministically
    assert q1["tax_minor"] > 0
    assert q1["payment_short_code"]
    assert q1["pdf_url"].startswith("/api/v1/files/download/")
    assert any("Quotation" in m["subject"] and m["to"] == "ankit.buyer@example.com" for m in mock_sent_emails)

    # Verify Quote PDF actually downloads valid PDF bytes
    pdf_dl = await client.get(q1["pdf_url"])
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF-1.4")

    # 3. Revise Quote -> v2 requesting 8% extra discount (exceeds 5% rule cap -> triggers ApprovalRequest & supersedes v1)
    q2_res = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={
            "domain_adapter": "commerce",
            "customer_name": "Ankit Buyer",
            "customer_email": "ankit.buyer@example.com",
            "customer_phone": "+919876543210",
            "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 10}],
            "requested_discount_pct": 8.0,
            "replaces_quotation_id": q1["id"],
            "create_payment_link": True,
            "send_email": False,
        },
    )
    assert q2_res.status_code == 201, q2_res.text
    q2 = q2_res.json()
    assert q2["version"] == 2
    assert q2["rules_evaluation"]["requires_human_approval"] is True
    assert q2["status"] == "pending_approval"
    assert q2["payment_link_id"] is None
    assert q2["approval_request_id"]

    # Manual mark-paid MUST be blocked (403) while approval is pending
    blocked_mark = await client.post(
        f"/api/v1/commerce/quotations/{q2['id']}/mark-paid",
        headers=headers,
        json={"reference_note": "attempted bypass"},
    )
    assert blocked_mark.status_code == 403

    # Human approves the quotation -> unlocks PaymentLink creation
    ap_res = await client.post(
        f"/api/v1/approvals/{q2['approval_request_id']}/decide",
        headers=headers,
        json={"decision": "approve", "note": "Approved 5% cap"},
    )
    assert ap_res.status_code == 200, ap_res.text
    ap_body = ap_res.json()
    assert ap_body["status"] == "approved"
    assert ap_body["quotation_status"] == "pending_payment"
    q2_short_code = ap_body["payment_short_code"]
    assert q2_short_code

    # 4. Customer pays Quote v2 via checkout + signed Razorpay webhook -> auto-closes Lead, deducts stock, issues Tax Invoice!
    pay_init = await client.post(
        f"/api/v1/payments/checkout/{q2_short_code}/pay",
        json={},
    )
    assert pay_init.status_code == 200, pay_init.text
    provider_order_id = pay_init.json()["provider_order_id"]

    webhook_payload = {
        "event": "payment.captured",
        "status": "captured",
        "provider_order_id": provider_order_id,
        "provider_payment_id": f"pay_rzp_{suffix}",
        "amount_minor": q2["total_minor"],
        "currency": "INR",
    }
    raw_body = json.dumps(webhook_payload).encode("utf-8")
    sig = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()

    wh_res = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=raw_body,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig},
    )
    assert wh_res.status_code == 200, wh_res.text
    assert wh_res.json()["status"] == "settled"

    # Duplicate webhook replay is idempotent (no duplicate invoice, no double stock deduction)
    wh_dup = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=raw_body,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig},
    )
    assert wh_dup.status_code == 200
    assert wh_dup.json()["status"] == "already_processed"

    # 5. Verify BusinessInvoice issued + PDF downloadable + Email sent + Stock deducted (120 -> 110) + Lead closed_won
    invs = (await client.get("/api/v1/commerce/invoices", headers=headers)).json()
    assert len(invs) == 1
    inv = invs[0]
    assert inv["invoice_number"].startswith("INV-")
    assert inv["status"] == "paid"
    assert inv["balance_due_minor"] == 0
    inv_pdf = await client.get(inv["pdf_url"])
    assert inv_pdf.status_code == 200
    assert inv_pdf.content.startswith(b"%PDF-1.4")

    assert any("Tax Invoice" in m["subject"] and m["to"] == "ankit.buyer@example.com" for m in mock_sent_emails)

    # Stock decreased from 120 to 110
    cat_after = (await client.get("/api/v1/commerce/catalog?q=SHOE-AIR-PRO", headers=headers)).json()
    assert cat_after[0]["stock_qty"] == 110

    # Lead transitioned to won
    leads = (await client.get("/api/v1/customers/leads", headers=headers)).json()
    assert any(ld["status"] == "won" for ld in leads)

    # 6. Export GST CSV
    csv_res = await client.get("/api/v1/commerce/invoices/export/gst-csv", headers=headers)
    assert csv_res.status_code == 200
    assert csv_res.json()["count"] == 1
    csv_dl = await client.get(csv_res.json()["download_url"])
    assert csv_dl.status_code == 200
    assert inv["invoice_number"].encode() in csv_dl.content
