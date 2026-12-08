import hashlib
import hmac
import json
from uuid import uuid4

import pytest
from app.email.dispatcher import mock_sent_emails
from httpx import AsyncClient


def _hmac_hex(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_sprint_c_partial_balance_refund_credit_note_recovery_and_roi(
    client: AsyncClient,
) -> None:
    suffix = uuid4().hex[:6]
    mock_sent_emails.clear()

    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"SprintC {suffix}",
            "tenant_slug": f"sprintc-{suffix}",
            "full_name": "Owner",
            "email": f"owner-{suffix}@sprintc.io",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    assert (
        await client.post("/api/v1/commerce/catalog/seed-starter", headers=headers, json={"domain": "commerce"})
    ).status_code == 201

    assert (
        await client.post(
            "/api/v1/tenants/me/email-configs",
            headers=headers,
            json={
                "label": "Orders Mail",
                "provider": "mock",
                "from_name": "SprintC Store",
                "from_email": "orders@sprintc.io",
                "is_default": True,
            },
        )
    ).status_code == 201

    wh_secret = "whsec_sprintc"
    gw_res = await client.post(
        "/api/v1/payments/gateways",
        headers=headers,
        json={
            "provider": "razorpay",
            "display_name": "Rzp C",
            "mode": "test",
            "is_default": True,
            "credentials": {"api_key": "mock_k", "api_secret": "mock_s", "webhook_secret": wh_secret},
        },
    )
    assert gw_res.status_code == 201
    gw_id = gw_res.json()["id"]

    # Configure 50% advance policy rule
    rule_res = await client.post(
        "/api/v1/commerce/rules",
        headers=headers,
        json={
            "name": "50% Advance Policy",
            "rule_type": "advance_policy",
            "applies_to_item_type": "all",
            "condition_json": {},
            "action_json": {"advance_pct": 50},
            "priority": 100,
        },
    )
    assert rule_res.status_code == 201, rule_res.text

    # Check initial stock of SHOE-AIR-PRO
    cat_before = next(
        x for x in (await client.get("/api/v1/commerce/catalog", headers=headers)).json() if x["sku_code"] == "SHOE-AIR-PRO"
    )
    initial_stock = cat_before["stock_qty"]

    # 1. Create Quote -> 50% advance due
    q1_res = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={
            "domain_adapter": "commerce",
            "customer_name": "Arjun Mehta",
            "customer_email": f"arjun-{suffix}@example.com",
            "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 2}],
            "create_payment_link": True,
        },
    )
    assert q1_res.status_code == 201, q1_res.text
    q1 = q1_res.json()
    assert q1["advance_due_minor"] < q1["total_minor"]
    adv_amt = q1["advance_due_minor"]
    bal_amt = q1["total_minor"] - adv_amt

    # Pay advance via checkout + signed webhook -> partially_paid invoice
    pay1 = await client.post(f"/api/v1/payments/checkout/{q1['payment_short_code']}/pay", json={})
    assert pay1.status_code == 200
    wh1_body = json.dumps(
        {
            "event": "payment.captured",
            "status": "captured",
            "provider_order_id": pay1.json()["provider_order_id"],
            "provider_payment_id": f"pay_adv_{uuid4().hex[:8]}",
            "amount_minor": adv_amt,
            "currency": "INR",
        }
    ).encode()
    assert (
        await client.post(
            f"/webhooks/payments/razorpay/{gw_id}",
            content=wh1_body,
            headers={"X-Razorpay-Signature": _hmac_hex(wh1_body, wh_secret)},
        )
    ).status_code == 200

    invs1 = (await client.get("/api/v1/commerce/invoices", headers=headers)).json()
    assert len(invs1) == 1
    inv1 = invs1[0]
    assert inv1["status"] == "partially_paid"
    assert inv1["paid_minor"] == adv_amt
    assert inv1["balance_due_minor"] == bal_amt

    # 2. Create Balance PaymentLink & settle remaining balance -> same invoice becomes 'paid'
    bal_link_res = await client.post(
        f"/api/v1/commerce/invoices/{inv1['id']}/balance-payment-link",
        headers=headers,
        json={},
    )
    assert bal_link_res.status_code == 200, bal_link_res.text
    bal_code = bal_link_res.json()["short_code"]
    assert bal_link_res.json()["amount_minor"] == bal_amt

    pay2 = await client.post(f"/api/v1/payments/checkout/{bal_code}/pay", json={})
    assert pay2.status_code == 200
    wh2_body = json.dumps(
        {
            "event": "payment.captured",
            "status": "captured",
            "provider_order_id": pay2.json()["provider_order_id"],
            "provider_payment_id": f"pay_bal_{uuid4().hex[:8]}",
            "amount_minor": bal_amt,
            "currency": "INR",
        }
    ).encode()
    assert (
        await client.post(
            f"/webhooks/payments/razorpay/{gw_id}",
            content=wh2_body,
            headers={"X-Razorpay-Signature": _hmac_hex(wh2_body, wh_secret)},
        )
    ).status_code == 200

    invs2 = (await client.get("/api/v1/commerce/invoices", headers=headers)).json()
    assert len(invs2) == 1
    assert invs2[0]["status"] == "paid"
    assert invs2[0]["paid_minor"] == q1["total_minor"]
    assert invs2[0]["balance_due_minor"] == 0

    # 3. Refund full invoice -> restocks inventory + generates downloadable Credit Note PDF
    rfnd_res = await client.post(
        f"/api/v1/commerce/invoices/{inv1['id']}/refund",
        headers=headers,
        json={"reason": "Customer cancelled order", "restock": True},
    )
    assert rfnd_res.status_code == 200, rfnd_res.text
    rfnd = rfnd_res.json()
    assert rfnd["status"] == "refunded"
    assert rfnd["credit_note_number"].startswith("CN-")
    cn_pdf = await client.get(rfnd["credit_note_pdf_url"])
    assert cn_pdf.status_code == 200
    assert cn_pdf.content.startswith(b"%PDF-1.4")

    cat_after = next(
        x for x in (await client.get("/api/v1/commerce/catalog", headers=headers)).json() if x["sku_code"] == "SHOE-AIR-PRO"
    )
    assert cat_after["stock_qty"] == initial_stock

    # 4. Create an unpaid abandoned quote -> recover-abandoned sends 1 reminder (idempotent)
    q2_res = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={
            "domain_adapter": "commerce",
            "customer_name": "Priya Nair",
            "customer_email": f"priya-{suffix}@example.com",
            "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 1}],
            "create_payment_link": True,
        },
    )
    assert q2_res.status_code == 201

    rec1 = await client.post(
        "/api/v1/commerce/quotations/recover-abandoned",
        headers=headers,
        json={"min_age_hours": 0},
    )
    assert rec1.status_code == 200
    assert rec1.json()["recovered_count"] == 1
    assert any("Reminder:" in m["subject"] and f"priya-{suffix}@example.com" == m["to"] for m in mock_sent_emails)

    rec2 = await client.post(
        "/api/v1/commerce/quotations/recover-abandoned",
        headers=headers,
        json={"min_age_hours": 0},
    )
    assert rec2.status_code == 200
    assert rec2.json()["recovered_count"] == 0

    # 5. Funnel ROI Dashboard reports accurate funnel & revenue metrics
    roi = await client.get("/api/v1/commerce/analytics/funnel-roi", headers=headers)
    assert roi.status_code == 200
    rdata = roi.json()
    assert rdata["funnel"]["quotations_count"] == 2
    assert rdata["funnel"]["pending_payment_count"] == 1
    assert rdata["funnel"]["invoices_count"] == 1
    assert rdata["revenue"]["refunded_minor"] == q1["total_minor"]
