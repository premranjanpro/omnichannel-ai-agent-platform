import pytest

from app.core.config import get_settings
from app.core.rate_limit import login_limiter, tenant_api_limiter


@pytest.mark.asyncio
async def test_superadmin_health_login_and_tenant_ratelimits_and_customer_memory(client) -> None:
    login_limiter.reset()
    tenant_api_limiter.reset()
    settings = get_settings()

    # 1. Superadmin login + System Health Check
    sa_login = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.superadmin_email, "password": settings.superadmin_password},
    )
    assert sa_login.status_code == 200
    sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}

    health = await client.get("/api/v1/admin/health", headers=sa_headers)
    assert health.status_code == 200
    hjson = health.json()
    assert hjson["status"] == "healthy"
    assert hjson["database"]["ok"] is True
    assert "redis" in hjson and "storage" in hjson and "mailer" in hjson

    # 2. Register Tenant A & Tenant B
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Alpha Clinic 26",
            "tenant_slug": "alpha-26",
            "full_name": "Dr A",
            "email": "alpha26@example.com",
            "password": "Password123!",
        },
    )
    assert reg_a.status_code == 201
    tenant_a_id = reg_a.json()["tenant_id"]
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    # Normal tenant cannot view superadmin health
    assert (await client.get("/api/v1/admin/health", headers=headers_a)).status_code == 403

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Beta Clinic 26",
            "tenant_slug": "beta-26",
            "full_name": "Dr B",
            "email": "beta26@example.com",
            "password": "Password123!",
        },
    )
    assert reg_b.status_code == 201
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    # 3. Customer Profile + Separate Short-Term & Long-Term Memory
    ag = await client.post(
        "/api/v1/agents",
        headers=headers_a,
        json={"name": "Care Bot", "slug": "care-bot-26", "is_public": True},
    )
    assert ag.status_code == 201
    public_slug = ag.json()["public_slug"]

    c1 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={
            "session_id": "cust_aarav_26",
            "message": "Hi, my name is Aarav Sharma and remember I prefer morning slots.",
        },
    )
    assert c1.status_code == 200

    profiles = (await client.get("/api/v1/customers", headers=headers_a)).json()
    assert len(profiles) == 1
    p = profiles[0]
    profile_id = p["id"]
    assert p["display_name"] == "Aarav Sharma"
    assert len(p["short_memory_json"]) == 2
    assert "Aarav Sharma" in p["long_memory_summary"]
    assert "morning slots" in p["long_memory_summary"]

    # Clear Short-Term Memory -> Long-Term Memory stays intact
    clr = await client.patch(
        f"/api/v1/customers/{profile_id}",
        headers=headers_a,
        json={"clear_short_memory": True},
    )
    assert clr.status_code == 200
    assert clr.json()["short_memory_json"] == []
    assert "Aarav Sharma" in clr.json()["long_memory_summary"]

    # Cross-tenant customer profile isolation
    assert (await client.get(f"/api/v1/customers/{profile_id}", headers=headers_b)).status_code == 404

    # 4. Per-Tenant API Hit Rate Limit (set api_rpm_limit=2 on Tenant B)
    q_set = await client.post(
        f"/api/v1/admin/tenants/{reg_b.json()['tenant_id']}/quota",
        headers=sa_headers,
        json={"plan": "free", "monthly_token_limit": 50000, "voice_minutes_limit": 30, "api_rpm_limit": 2},
    )
    assert q_set.status_code == 200
    tenant_api_limiter.reset()
    assert (await client.get("/api/v1/agents", headers=headers_b)).status_code == 200
    assert (await client.get("/api/v1/agents", headers=headers_b)).status_code == 200
    assert (await client.get("/api/v1/agents", headers=headers_b)).status_code == 429

    # 5. Login Rate Limit (10 allowed, 11th -> 429)
    login_limiter.reset()
    for _ in range(10):
        r = await client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit26@example.com", "password": "wrong"},
        )
        assert r.status_code == 401
    blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": "ratelimit26@example.com", "password": "wrong"},
    )
    assert blocked.status_code == 429
