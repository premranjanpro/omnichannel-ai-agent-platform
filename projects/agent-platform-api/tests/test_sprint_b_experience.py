import hashlib
import hmac
import json
from uuid import uuid4

import pytest
from httpx import AsyncClient


def _hmac_hex(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_sprint_b_one_tap_approval_deal_inbox_handoff_and_customer_portal(
    client: AsyncClient,
) -> None:
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"SprintB {suffix}",
            "tenant_slug": f"sprintb-{suffix}",
            "full_name": "Owner",
            "email": f"owner-{suffix}@sprintb.io",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    assert (
        await client.post("/api/v1/commerce/catalog/seed-starter", headers=headers, json={"domain": "commerce"})
    ).status_code == 201

    wh_secret = "whsec_sprintb"
    gw_res = await client.post(
        "/api/v1/payments/gateways",
        headers=headers,
        json={
            "provider": "razorpay",
            "display_name": "Rzp B",
            "mode": "test",
            "is_default": True,
            "credentials": {"api_key": "mock_k", "api_secret": "mock_s", "webhook_secret": wh_secret},
        },
    )
    assert gw_res.status_code == 201
    gw_id = gw_res.json()["id"]

    # 1. Create quotation triggering human approval (8% > 5% cap)
    q_res = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={
            "domain_adapter": "commerce",
            "customer_name": "Neha Kapoor",
            "customer_email": f"neha-{suffix}@example.com",
            "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 10}],
            "requested_discount_pct": 8.0,
            "create_payment_link": True,
        },
    )
    assert q_res.status_code == 201, q_res.text
    q = q_res.json()
    assert q["status"] == "pending_approval"
    assert q["one_tap_approve_url"]
    assert q["one_tap_reject_url"]
    lead_id = q["lead_record_id"]

    # Unified Deal Inbox shows pending approval
    inbox1 = (await client.get("/api/v1/commerce/deal-inbox", headers=headers)).json()
    assert len(inbox1) == 1
    assert inbox1[0]["lead_id"] == lead_id
    assert inbox1[0]["approval"]["status"] == "pending"
    assert inbox1[0]["approval"]["one_tap_approve_url"]

    # Operator toggles human takeover on the deal
    handoff = await client.post(
        f"/api/v1/commerce/deal-inbox/{lead_id}/handoff",
        headers=headers,
        json={"mode": "human_takeover", "note": "VIP customer"},
    )
    assert handoff.status_code == 200
    assert handoff.json()["mode"] == "human_takeover"

    # Tampered 1-tap token MUST be rejected (401)
    assert (await client.get(q["one_tap_approve_url"] + "tampered")).status_code == 401

    # 2. 1-Tap Approve (public signed link, no Authorization header!) -> unlocks PaymentLink
    tap_res = await client.get(q["one_tap_approve_url"])
    assert tap_res.status_code == 200, tap_res.text
    tap_data = tap_res.json()
    assert tap_data["status"] == "approved"
    assert tap_data["via"] == "one_tap"
    assert tap_data["quotation_status"] == "pending_payment"
    short_code = tap_data["payment_short_code"]
    assert short_code

    # Replaying 1-tap token MUST fail with 409 Conflict
    assert (await client.get(q["one_tap_approve_url"])).status_code == 409

    # 3. Customer Self-Service Deal Portal shows quote + line items + gateways
    portal1 = await client.get(f"/api/v1/commerce/portal/{short_code}")
    assert portal1.status_code == 200, portal1.text
    p1 = portal1.json()
    assert p1["payment_status"] == "pending"
    assert p1["quotation"]["quote_number"] == q["quote_number"]
    assert len(p1["quotation"]["line_items"]) == 1
    assert len(p1["available_gateways"]) == 1
    assert p1["invoice"] is None

    # Customer requests a revision note from the portal
    rev = await client.post(
        f"/api/v1/commerce/portal/{short_code}/request-revision",
        json={"note": "Please ship express", "customer_name": "Neha Kapoor"},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "revision_requested"

    # 4. Customer pays via checkout + signed webhook -> Deal Portal & Deal Inbox show paid Invoice!
    pay_init = await client.post(f"/api/v1/payments/checkout/{short_code}/pay", json={})
    assert pay_init.status_code == 200
    order_id = pay_init.json()["provider_order_id"]

    wh_body = json.dumps(
        {
            "event": "payment.captured",
            "status": "captured",
            "provider_order_id": order_id,
            "provider_payment_id": f"pay_sb_{uuid4().hex[:8]}",
            "amount_minor": q["total_minor"],
            "currency": "INR",
        }
    ).encode()
    wh_res = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=wh_body,
        headers={"X-Razorpay-Signature": _hmac_hex(wh_body, wh_secret)},
    )
    assert wh_res.status_code == 200
    assert wh_res.json()["status"] == "settled"

    portal2 = (await client.get(f"/api/v1/commerce/portal/{short_code}")).json()
    assert portal2["payment_status"] == "paid"
    assert portal2["invoice"] is not None
    assert portal2["invoice"]["invoice_number"].startswith("INV-")
    assert portal2["invoice"]["pdf_url"].startswith("/api/v1/files/download/")

    inbox2 = (await client.get("/api/v1/commerce/deal-inbox", headers=headers)).json()
    assert inbox2[0]["invoice"]["invoice_number"] == portal2["invoice"]["invoice_number"]
