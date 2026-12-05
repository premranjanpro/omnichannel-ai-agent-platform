import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.industry_seed import ensure_5_industry_tenants


@pytest.mark.asyncio
async def test_backend_route_rbac_analytics_audit_and_flow_rag_qa(
    client: AsyncClient, test_session_factory
):
    async with test_session_factory() as session:
        await ensure_5_industry_tenants(session)

    # 1. Owner login
    owner_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "prem.cab@gindiahr.com", "password": "12345678"},
    )
    assert owner_login.status_code == 200
    owner_headers = {"Authorization": f"Bearer {owner_login.json()['access_token']}"}

    # 2. Operator login (restricted menus: inbox, customers, voice, contacts)
    op_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "operator.cab@gindiahr.com", "password": "12345678"},
    )
    assert op_login.status_code == 200
    op_headers = {"Authorization": f"Bearer {op_login.json()['access_token']}"}

    # Backend RBAC blocks operator from restricted routes
    for method, path, payload in [
        ("GET", "/api/v1/tenants/me/members", None),
        ("POST", "/api/v1/models", {"display_name": "X", "provider": "mock", "model_id": "mock-gpt-4o"}),
        ("POST", "/api/v1/payments/gateways", {"provider": "razorpay", "display_name": "RZP", "mode": "test"}),
        ("GET", "/api/v1/flows", None),
        ("GET", "/api/v1/tenants/me/analytics", None),
        ("GET", "/api/v1/tenants/me/audit-logs", None),
    ]:
        if method == "GET":
            res = await client.get(path, headers=op_headers)
        else:
            res = await client.post(path, headers=op_headers, json=payload)
        assert res.status_code == 403, f"Expected 403 for operator on {method} {path}, got {res.status_code}"

    # Operator CAN access allowed menu (customers)
    cust_res = await client.get("/api/v1/customers", headers=op_headers)
    assert cust_res.status_code == 200

    # 3. Verify all 5 industry public agents respond to real chat + OTP gate
    owner_emails = [
        "prem.cab@gindiahr.com",
        "prem.hotel@gindiahr.com",
        "prem.hospital@gindiahr.com",
        "prem.school@gindiahr.com",
        "prem.shop@gindiahr.com",
    ]
    cab_public_slug = ""
    for email in owner_emails:
        lg = await client.post("/api/v1/auth/login", json={"email": email, "password": "12345678"})
        assert lg.status_code == 200
        hdrs = {"Authorization": f"Bearer {lg.json()['access_token']}"}
        agents_res = await client.get("/api/v1/agents", headers=hdrs)
        assert agents_res.status_code == 200
        public_slug = agents_res.json()[0]["public_slug"]
        if email == "prem.cab@gindiahr.com":
            cab_public_slug = public_slug

        # Public chat turn (executes AI + Flow injection + role-scoped RAG)
        chat_res = await client.post(
            f"/api/v1/public/chat/{public_slug}",
            json={"message": "Hello, what services and pricing do you offer?", "session_id": f"qa-{public_slug}"},
        )
        assert chat_res.status_code == 200, f"Public chat failed for {public_slug}: {chat_res.text}"
        assert len(chat_res.json()["reply"]) > 0

    # 4. Production OTP Gate: dev_otp_bypass=False must reject 1234
    settings = get_settings()
    orig_bypass = settings.dev_otp_bypass
    try:
        settings.dev_otp_bypass = False
        send_res = await client.post(
            f"/api/v1/public/auth/{cab_public_slug}/send-otp",
            json={"identifier": "+919800001111"},
        )
        assert send_res.status_code == 200
        assert "dev_otp" not in send_res.json()

        bad_verify = await client.post(
            f"/api/v1/public/auth/{cab_public_slug}/verify-otp",
            json={"identifier": "+919800001111", "otp": "1234"},
        )
        assert bad_verify.status_code == 401
    finally:
        settings.dev_otp_bypass = orig_bypass

    # With dev_otp_bypass=True, 1234 succeeds
    ok_verify = await client.post(
        f"/api/v1/public/auth/{cab_public_slug}/verify-otp",
        json={"identifier": "+919800001111", "otp": "1234", "name": "QA Customer"},
    )
    assert ok_verify.status_code == 200
    assert ok_verify.json()["customer_name"] == "QA Customer"

    # 5. Analytics & Audit Trail for owner
    analytics_res = await client.get("/api/v1/tenants/me/analytics", headers=owner_headers)
    assert analytics_res.status_code == 200
    a_data = analytics_res.json()
    assert a_data["conversations"]["total"] >= 1
    assert a_data["resources"]["agents"] >= 1
    assert a_data["resources"]["flows"] >= 1
    assert a_data["wallets"]["total_balance_minor"] > 0

    # Create a model config to generate an audit log, then search for it
    m_res = await client.post(
        "/api/v1/models",
        headers=owner_headers,
        json={"display_name": "Audit Test Model", "provider": "mock", "model_id": "mock-gpt-4o"},
    )
    assert m_res.status_code == 201

    audit_res = await client.get("/api/v1/tenants/me/audit-logs?q=model_config", headers=owner_headers)
    assert audit_res.status_code == 200
    logs = audit_res.json()
    assert any(l["action"] == "model_config.created" for l in logs)
