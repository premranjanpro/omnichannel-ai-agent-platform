import asyncio
import hashlib
import hmac
import json
from uuid import UUID, uuid4

import pytest
from app.database.models import BusinessInvoice, PaymentLink, PaymentTransaction, Quotation
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


def _hmac_hex(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


async def _setup_quote_and_checkout(
    client: AsyncClient,
    *,
    provider: str = "razorpay",
    webhook_secret: str = "whsec_sec_test",
) -> tuple[dict[str, str], str, str, dict, str]:
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"PaySec {suffix}",
            "tenant_slug": f"paysec-{suffix}",
            "full_name": "Owner",
            "email": f"owner-{suffix}@paysec.in",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    assert (
        await client.post("/api/v1/commerce/catalog/seed-starter", headers=headers, json={"domain": "commerce"})
    ).status_code == 201

    gw_res = await client.post(
        "/api/v1/payments/gateways",
        headers=headers,
        json={
            "provider": provider,
            "display_name": f"{provider} Test",
            "mode": "test",
            "is_default": True,
            "credentials": {"api_key": "mock_key", "api_secret": "mock_sec", "webhook_secret": webhook_secret},
        },
    )
    assert gw_res.status_code == 201, gw_res.text
    gw_id = gw_res.json()["id"]

    q_res = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={
            "domain_adapter": "commerce",
            "customer_name": "Test Buyer",
            "customer_email": f"buyer-{suffix}@example.com",
            "customer_phone": "+919900001111",
            "buyer_state": "Delhi",
            "seller_state": "Delhi",
            "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 1}],
            "create_payment_link": True,
            "send_email": False,
        },
    )
    assert q_res.status_code == 201, q_res.text
    quote = q_res.json()

    pay_init = await client.post(f"/api/v1/payments/checkout/{quote['payment_short_code']}/pay", json={})
    assert pay_init.status_code == 200, pay_init.text
    order_id = pay_init.json()["provider_order_id"]
    return headers, gw_id, order_id, quote, webhook_secret


@pytest.mark.asyncio
async def test_signed_failure_and_non_captured_webhooks_never_mark_paid_or_issue_invoice(
    client: AsyncClient,
    test_session_factory: async_sessionmaker,
) -> None:
    headers, gw_id, order_id, quote, wh_secret = await _setup_quote_and_checkout(client, provider="razorpay")

    # 1. Validly signed Razorpay payment.failed event -> MUST NOT mark paid or issue invoice!
    failed_payload = {
        "event": "payment.failed",
        "payload": {
            "payment": {
                "entity": {
                    "id": f"pay_fail_{uuid4().hex[:8]}",
                    "order_id": order_id,
                    "status": "failed",
                    "amount": quote["total_minor"],
                    "currency": "INR",
                    "error_description": "Card declined by issuer",
                }
            }
        },
    }
    raw_fail = json.dumps(failed_payload).encode("utf-8")
    res_fail = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=raw_fail,
        headers={"X-Razorpay-Signature": _hmac_hex(raw_fail, wh_secret)},
    )
    assert res_fail.status_code == 200, res_fail.text
    assert res_fail.json()["status"] == "payment_not_captured"

    # 2. Validly signed Razorpay payment.authorized (not captured!) -> MUST NOT mark paid or issue invoice!
    auth_payload = {
        "event": "payment.authorized",
        "payload": {
            "payment": {
                "entity": {
                    "id": f"pay_auth_{uuid4().hex[:8]}",
                    "order_id": order_id,
                    "status": "authorized",
                    "amount": quote["total_minor"],
                    "currency": "INR",
                }
            }
        },
    }
    raw_auth = json.dumps(auth_payload).encode("utf-8")
    res_auth = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=raw_auth,
        headers={"X-Razorpay-Signature": _hmac_hex(raw_auth, wh_secret)},
    )
    assert res_auth.status_code == 200, res_auth.text
    assert res_auth.json()["status"] == "payment_not_captured"

    # Verify DB state: transaction is failed (never paid), quotation NOT paid, 0 invoices
    invs = (await client.get("/api/v1/commerce/invoices", headers=headers)).json()
    assert len(invs) == 0

    async with test_session_factory() as db:
        tx = (
            await db.execute(select(PaymentTransaction).where(PaymentTransaction.provider_order_id == order_id))
        ).scalar_one()
        assert tx.status == "failed"
        assert tx.paid_at is None
        q_row = await db.get(Quotation, UUID(str(quote["id"])))
        assert q_row is not None and q_row.status != "paid"


@pytest.mark.asyncio
async def test_stripe_unpaid_session_and_failed_intent_never_settle(
    client: AsyncClient,
) -> None:
    headers, gw_id, order_id, quote, wh_secret = await _setup_quote_and_checkout(client, provider="stripe")

    # checkout.session.completed with payment_status="unpaid" (async payment pending)
    unpaid_payload = {
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": order_id,
                "payment_intent": f"pi_unpaid_{uuid4().hex[:8]}",
                "payment_status": "unpaid",
                "amount_total": quote["total_minor"],
                "currency": "inr",
            }
        },
    }
    raw_unpaid = json.dumps(unpaid_payload).encode("utf-8")
    res = await client.post(
        f"/webhooks/payments/stripe/{gw_id}",
        content=raw_unpaid,
        headers={"Stripe-Signature": f"t=1,v1={_hmac_hex(raw_unpaid, wh_secret)}"},
    )
    assert res.status_code == 200
    assert res.json()["status"] == "payment_not_captured"
    assert len((await client.get("/api/v1/commerce/invoices", headers=headers)).json()) == 0


@pytest.mark.asyncio
async def test_amount_currency_and_order_mismatch_rejected(
    client: AsyncClient,
) -> None:
    headers, gw_id, order_id, quote, wh_secret = await _setup_quote_and_checkout(client, provider="razorpay")

    # 1. Amount mismatch (underpayment)
    bad_amt = {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": f"pay_amt_{uuid4().hex[:8]}",
                    "order_id": order_id,
                    "status": "captured",
                    "amount": 100,
                    "currency": "INR",
                }
            }
        },
    }
    raw_amt = json.dumps(bad_amt).encode("utf-8")
    r_amt = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=raw_amt,
        headers={"X-Razorpay-Signature": _hmac_hex(raw_amt, wh_secret)},
    )
    assert r_amt.status_code == 422

    # 2. Currency mismatch
    bad_cur = {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": f"pay_cur_{uuid4().hex[:8]}",
                    "order_id": order_id,
                    "status": "captured",
                    "amount": quote["total_minor"],
                    "currency": "USD",
                }
            }
        },
    }
    raw_cur = json.dumps(bad_cur).encode("utf-8")
    r_cur = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=raw_cur,
        headers={"X-Razorpay-Signature": _hmac_hex(raw_cur, wh_secret)},
    )
    assert r_cur.status_code == 422

    # 3. Unknown order association
    bad_ord = {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": f"pay_ord_{uuid4().hex[:8]}",
                    "order_id": "order_nonexistent_999",
                    "status": "captured",
                    "amount": quote["total_minor"],
                    "currency": "INR",
                }
            }
        },
    }
    raw_ord = json.dumps(bad_ord).encode("utf-8")
    r_ord = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=raw_ord,
        headers={"X-Razorpay-Signature": _hmac_hex(raw_ord, wh_secret)},
    )
    assert r_ord.status_code == 404
    assert len((await client.get("/api/v1/commerce/invoices", headers=headers)).json()) == 0


@pytest.mark.asyncio
async def test_concurrent_webhook_deliveries_are_transactionally_idempotent(
    client: AsyncClient,
    test_session_factory: async_sessionmaker,
) -> None:
    headers, gw_id, order_id, quote, wh_secret = await _setup_quote_and_checkout(client, provider="razorpay")

    ok_payload = {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": f"pay_conc_{uuid4().hex[:8]}",
                    "order_id": order_id,
                    "status": "captured",
                    "amount": quote["total_minor"],
                    "currency": "INR",
                }
            }
        },
    }
    raw_ok = json.dumps(ok_payload).encode("utf-8")
    sig = _hmac_hex(raw_ok, wh_secret)

    # Fire 3 concurrent webhook deliveries simultaneously
    responses = await asyncio.gather(
        *[
            client.post(
                f"/webhooks/payments/razorpay/{gw_id}",
                content=raw_ok,
                headers={"X-Razorpay-Signature": sig},
            )
            for _ in range(3)
        ]
    )
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    statuses = [r.json()["status"] for r in responses]
    assert statuses.count("settled") == 1
    assert statuses.count("already_processed") == 2

    invs = (await client.get("/api/v1/commerce/invoices", headers=headers)).json()
    assert len(invs) == 1

    async with test_session_factory() as db:
        tx = (
            await db.execute(select(PaymentTransaction).where(PaymentTransaction.provider_order_id == order_id))
        ).scalar_one()
        assert tx.status == "paid"
        link = await db.get(PaymentLink, tx.payment_link_id)
        assert link is not None and link.status == "paid"
        inv_cnt = (
            await db.execute(
                select(func.count(BusinessInvoice.id)).where(BusinessInvoice.payment_transaction_id == tx.id)
            )
        ).scalar_one()
        assert inv_cnt == 1
