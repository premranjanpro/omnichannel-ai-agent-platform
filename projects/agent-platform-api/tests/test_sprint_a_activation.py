import json
from uuid import uuid4

import httpx
import pytest
from app.database.models import Quotation
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker


@pytest.mark.asyncio
async def test_gateway_health_check_mock_valid_and_invalid_credentials(
    client: AsyncClient,
    monkeypatch,
) -> None:
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"HealthCo {suffix}",
            "tenant_slug": f"healthco-{suffix}",
            "full_name": "Owner",
            "email": f"owner-{suffix}@healthco.in",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1. Mock gateway health check
    gw_mock = await client.post(
        "/api/v1/payments/gateways",
        headers=headers,
        json={
            "provider": "razorpay",
            "display_name": "Mock Rzp",
            "mode": "test",
            "credentials": {"api_key": "mock_key", "api_secret": "mock_sec"},
        },
    )
    assert gw_mock.status_code == 201
    v_mock = await client.post(
        f"/api/v1/payments/gateways/{gw_mock.json()['id']}/verify",
        headers=headers,
    )
    assert v_mock.status_code == 200
    assert v_mock.json()["healthy"] is True
    assert v_mock.json()["is_mock"] is True

    # 2. Live Stripe credentials -> 401 auth_failed vs 404 probe ok
    gw_live = await client.post(
        "/api/v1/payments/gateways",
        headers=headers,
        json={
            "provider": "stripe",
            "display_name": "Live Stripe",
            "mode": "test",
            "credentials": {"api_key": "sk_test_invalid_123"},
        },
    )
    assert gw_live.status_code == 201

    orig_client = httpx.Client
    monkeypatch.setattr(
        "httpx.Client",
        lambda *a, **kw: orig_client(
            timeout=12.0,
            transport=httpx.MockTransport(lambda _r: httpx.Response(401, json={"error": "Invalid API key"})),
        ),
    )
    v_bad = await client.post(
        f"/api/v1/payments/gateways/{gw_live.json()['id']}/verify",
        headers=headers,
    )
    assert v_bad.status_code == 200
    assert v_bad.json()["healthy"] is False
    assert v_bad.json()["status"] == "auth_failed"

    monkeypatch.setattr(
        "httpx.Client",
        lambda *a, **kw: orig_client(
            timeout=12.0,
            transport=httpx.MockTransport(lambda _r: httpx.Response(404, json={"error": "No such checkout session"})),
        ),
    )
    v_ok = await client.post(
        f"/api/v1/payments/gateways/{gw_live.json()['id']}/verify",
        headers=headers,
    )
    assert v_ok.status_code == 200
    assert v_ok.json()["healthy"] is True
    assert v_ok.json()["is_mock"] is False


@pytest.mark.asyncio
async def test_multi_currency_quotation_and_payment_link(
    client: AsyncClient,
    test_session_factory: async_sessionmaker,
) -> None:
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"MultiCurr {suffix}",
            "tenant_slug": f"multicurr-{suffix}",
            "full_name": "Owner",
            "email": f"owner-{suffix}@multicurr.io",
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
            "/api/v1/payments/gateways",
            headers=headers,
            json={
                "provider": "stripe",
                "display_name": "Stripe USD",
                "mode": "test",
                "is_default": True,
                "credentials": {"api_key": "mock_sk", "webhook_secret": "wh_usd"},
            },
        )
    ).status_code == 201

    q_res = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={
            "domain_adapter": "commerce",
            "customer_name": "US Buyer",
            "currency": "usd",
            "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 2}],
            "create_payment_link": True,
        },
    )
    assert q_res.status_code == 201, q_res.text
    q = q_res.json()
    assert q["currency"] == "USD"

    chk = await client.get(f"/api/v1/payments/checkout/{q['payment_short_code']}")
    assert chk.status_code == 200
    assert chk.json()["currency"] == "USD"

    async with test_session_factory() as db:
        q_row = await db.get(Quotation, q["id"] if not isinstance(q["id"], str) else __import__("uuid").UUID(q["id"]))
        assert q_row is not None and q_row.currency == "USD"
        assert json.dumps(q_row.currency) == '"USD"'


@pytest.mark.asyncio
async def test_go_live_checklist_tracks_onboarding_completion(
    client: AsyncClient,
) -> None:
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"GoLive {suffix}",
            "tenant_slug": f"golive-{suffix}",
            "full_name": "Owner",
            "email": f"owner-{suffix}@golive.io",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    c1 = await client.get("/api/v1/tenants/me/go-live-checklist", headers=headers)
    assert c1.status_code == 200
    assert c1.json()["ready_to_go_live"] is False

    # Seed catalog, create agent, configure gateway & email
    assert (
        await client.post("/api/v1/commerce/catalog/seed-starter", headers=headers, json={"domain": "commerce"})
    ).status_code == 201
    assert (
        await client.post(
            "/api/v1/agents",
            headers=headers,
            json={"name": "Sales Agent", "slug": f"sales-{suffix}"},
        )
    ).status_code == 201
    assert (
        await client.post(
            "/api/v1/payments/gateways",
            headers=headers,
            json={
                "provider": "razorpay",
                "display_name": "Rzp",
                "mode": "test",
                "credentials": {"api_key": "mock_k", "api_secret": "mock_s"},
            },
        )
    ).status_code == 201
    assert (
        await client.post(
            "/api/v1/tenants/me/email-configs",
            headers=headers,
            json={
                "label": "Default Mail",
                "provider": "mock",
                "from_name": "GoLive",
                "from_email": "noreply@golive.io",
                "is_default": True,
            },
        )
    ).status_code == 201

    c2 = await client.get("/api/v1/tenants/me/go-live-checklist", headers=headers)
    assert c2.status_code == 200
    data = c2.json()
    assert data["completion_pct"] >= 80
    assert all(s["done"] for s in data["steps"] if s["key"] != "ai_model")
