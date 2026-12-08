import hashlib
import hmac
import json
import time
from uuid import UUID

import pytest
from app.core.config import get_settings
from app.tools.unified_registry import collect_agent_tools, execute_unified_tool


def _hmac_hex(raw: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_dual_scope_multi_gateway_wallets_and_ai_links(client, test_session_factory, monkeypatch) -> None:
    import httpx

    def _mock_gw_http(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "stripe" in url:
            return httpx.Response(200, json={"id": "cs_test_27", "url": "https://stripe.test/pay"})
        if "cashfree" in url:
            return httpx.Response(200, json={"cf_order_id": "cf_test_27", "payment_link": "https://cf.test/pay"})
        return httpx.Response(200, json={"id": "plink_test_27", "short_url": "https://rzp.test/pay"})

    orig_client = httpx.Client
    monkeypatch.setattr(
        "httpx.Client",
        lambda *a, **kw: orig_client(timeout=12.0, transport=httpx.MockTransport(_mock_gw_http)),
    )
    settings = get_settings()

    # 1. Superadmin login + configure 2 Platform Gateways (Test & Live)
    sa_login = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.superadmin_email, "password": settings.superadmin_password},
    )
    assert sa_login.status_code == 200
    sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}

    pgw1 = await client.post(
        "/api/v1/payments/gateways",
        headers=sa_headers,
        json={
            "scope": "platform",
            "provider": "razorpay",
            "display_name": "Platform Razorpay Test",
            "mode": "test",
            "is_default": True,
            "credentials": {"api_key": "rzp_test_sa", "api_secret": "sec_1", "webhook_secret": "wh_sa_rzp"},
        },
    )
    assert pgw1.status_code == 201
    pgw2 = await client.post(
        "/api/v1/payments/gateways",
        headers=sa_headers,
        json={
            "scope": "platform",
            "provider": "stripe",
            "display_name": "Platform Stripe Live",
            "mode": "live",
            "is_default": True,
            "credentials": {"api_key": "sk_live_sa", "api_secret": "sec_2", "webhook_secret": "wh_sa_str"},
        },
    )
    assert pgw2.status_code == 201
    stripe_pgw_id = pgw2.json()["id"]

    # Only ONE default gateway exists in platform scope
    sa_gws = (await client.get("/api/v1/payments/gateways?scope=platform", headers=sa_headers)).json()
    assert sum(1 for g in sa_gws if g["is_default"]) == 1

    # 2. Register Tenant A & Tenant B
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Pay Tenant A",
            "tenant_slug": "pay-a-27",
            "full_name": "Owner A",
            "email": "paya27@example.com",
            "password": "Password123!",
        },
    )
    assert reg_a.status_code == 201
    tenant_a_id = reg_a.json()["tenant_id"]
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Pay Tenant B",
            "tenant_slug": "pay-b-27",
            "full_name": "Owner B",
            "email": "payb27@example.com",
            "password": "Password123!",
        },
    )
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    # Superadmin creates subscription link for Tenant A -> Stripe Live webhook settles -> Tenant A becomes "pro"
    sub_link = await client.post(
        "/api/v1/payments/links",
        headers=sa_headers,
        json={
            "scope": "platform",
            "purpose": "subscription",
            "entity_type": "tenant",
            "entity_id": tenant_a_id,
            "amount_minor": 499900,
            "description": "Pro Monthly Plan",
            "metadata_json": {"plan": "pro"},
        },
    )
    assert sub_link.status_code == 201
    sub_code = sub_link.json()["short_code"]

    sub_pay = await client.post(f"/api/v1/payments/checkout/{sub_code}/pay", json={})
    assert sub_pay.status_code == 200
    sub_order_id = sub_pay.json()["provider_order_id"]

    wh_sub_body = json.dumps(
        {
            "type": "checkout.session.completed",
            "status": "paid",
            "provider_order_id": sub_order_id,
            "provider_payment_id": "pay_sub_27",
            "amount_minor": 499900,
            "currency": "INR",
        }
    ).encode("utf-8")
    ts_now = int(time.time())
    wh_sub = await client.post(
        f"/webhooks/payments/stripe/{stripe_pgw_id}",
        content=wh_sub_body,
        headers={"Stripe-Signature": f"t={ts_now},v1={_hmac_hex(f'{ts_now}.'.encode() + wh_sub_body, 'wh_sa_str')}"},
    )
    assert wh_sub.status_code == 200
    assert wh_sub.json()["status"] == "settled"

    # 3. Tenant A configures 4 Gateways (Razorpay default + Stripe + Cashfree + PhonePe)
    tgw_ids: dict[str, str] = {}
    for idx, (prov, is_def) in enumerate(
        [("razorpay", True), ("stripe", False), ("cashfree", False), ("phonepe", False)]
    ):
        res = await client.post(
            "/api/v1/payments/gateways",
            headers=headers_a,
            json={
                "provider": prov,
                "display_name": f"Tenant {prov}",
                "mode": "test",
                "is_default": is_def,
                "credentials": {"api_key": f"key_{idx}", "api_secret": f"sec_{idx}", "webhook_secret": f"wh_{prov}"},
            },
        )
        assert res.status_code == 201
        tgw_ids[prov] = res.json()["id"]

    # Cross-tenant isolation: Tenant B cannot set Tenant A's default gateway
    assert (
        await client.patch(f"/api/v1/payments/gateways/{tgw_ids['cashfree']}/set-default", headers=headers_b)
    ).status_code == 404

    # 4. Tenant A creates Wallet Recharge link -> Customer switches from default Razorpay to Cashfree!
    w_link = await client.post(
        "/api/v1/payments/links",
        headers=headers_a,
        json={
            "purpose": "wallet_recharge",
            "entity_type": "customer",
            "entity_id": "cust_99",
            "amount_minor": 50000,
            "description": "Customer Wallet Top-up",
        },
    )
    assert w_link.status_code == 201
    w_code = w_link.json()["short_code"]

    chk = await client.get(f"/api/v1/payments/checkout/{w_code}")
    assert chk.status_code == 200
    assert len(chk.json()["available_gateways"]) == 4

    # Customer switches to Cashfree at checkout
    pay_cf = await client.post(
        f"/api/v1/payments/checkout/{w_code}/pay",
        json={"gateway_config_id": tgw_ids["cashfree"]},
    )
    assert pay_cf.status_code == 200
    assert pay_cf.json()["provider"] == "cashfree"
    cf_order = pay_cf.json()["provider_order_id"]

    wh_cf_body = json.dumps(
        {
            "type": "PAYMENT_SUCCESS_WEBHOOK",
            "status": "SUCCESS",
            "provider_order_id": cf_order,
            "provider_payment_id": "pay_cf_99",
            "amount_minor": 50000,
            "currency": "INR",
        }
    ).encode("utf-8")
    wh_cf = await client.post(
        f"/webhooks/payments/cashfree/{tgw_ids['cashfree']}",
        content=wh_cf_body,
        headers={"X-Webhook-Signature": _hmac_hex(wh_cf_body, "wh_cashfree")},
    )
    assert wh_cf.status_code == 200
    assert wh_cf.json()["status"] == "settled"

    # Duplicate webhook must be idempotent (no double credit)
    wh_dup = await client.post(
        f"/webhooks/payments/cashfree/{tgw_ids['cashfree']}",
        content=wh_cf_body,
        headers={"X-Webhook-Signature": _hmac_hex(wh_cf_body, "wh_cashfree")},
    )
    assert wh_dup.status_code == 200
    assert wh_dup.json()["status"] == "already_processed"

    wallets = (await client.get("/api/v1/payments/wallets", headers=headers_a)).json()
    assert len(wallets) == 1
    assert wallets[0]["owner_id"] == "cust_99"
    assert wallets[0]["balance_minor"] == 50000

    # 5. Built-in AI Agent dynamic payment link tool
    ag = await client.post(
        "/api/v1/agents",
        headers=headers_a,
        json={"name": "Billing Bot", "slug": "billing-bot-27"},
    )
    agent_id = UUID(ag.json()["id"])
    async with test_session_factory() as db:
        tools = await collect_agent_tools(db, tenant_id=UUID(tenant_a_id), agent_id=agent_id)
        assert "create_dynamic_payment_link" in tools
        res = await execute_unified_tool(
            db,
            tenant_id=UUID(tenant_a_id),
            agent_id=agent_id,
            conversation_id=UUID(tenant_a_id),
            binding=tools["create_dynamic_payment_link"],
            arguments={"amount_inr": 250, "purpose": "booking", "entity_id": "bk_402"},
        )
        assert res["result"]["payment_link"].startswith("/pay/")
