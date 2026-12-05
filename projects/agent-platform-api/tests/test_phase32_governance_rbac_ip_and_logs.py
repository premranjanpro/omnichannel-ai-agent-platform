from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.industry_seed import ensure_5_industry_tenants


@pytest.mark.asyncio
async def test_governance_read_add_edit_ip_rules_and_reports(
    client: AsyncClient, test_session_factory
):
    async with test_session_factory() as session:
        await ensure_5_industry_tenants(session)

    settings = get_settings()
    sa_login = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.superadmin_email, "password": settings.superadmin_password},
        headers={"X-Forwarded-For": "203.0.113.5"},
    )
    assert sa_login.status_code == 200
    sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}

    owner_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "prem.cab@gindiahr.com", "password": "12345678"},
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert owner_login.status_code == 200
    owner_headers = {"Authorization": f"Bearer {owner_login.json()['access_token']}"}
    cab_tenant_id = owner_login.json()["tenant_id"]

    # 1. Per-menu read/add/edit granular permission
    staff_res = await client.post(
        "/api/v1/tenants/me/members",
        headers=owner_headers,
        json={
            "email": "readonly.cab@gindiahr.com",
            "full_name": "Read Only Customers",
            "password": "12345678",
            "role": "operator",
            "allowed_menus": ["customers", "reports"],
            "menu_permissions": {
                "customers": ["read"],
                "reports": ["read"],
            },
        },
    )
    assert staff_res.status_code == 201, staff_res.text

    ro_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "readonly.cab@gindiahr.com", "password": "12345678"},
    )
    assert ro_login.status_code == 200
    ro_headers = {"Authorization": f"Bearer {ro_login.json()['access_token']}"}

    # Read works, Add/Edit blocked with 403
    assert (await client.get("/api/v1/customers", headers=ro_headers)).status_code == 200
    add_cust = await client.post(
        "/api/v1/customers",
        headers=ro_headers,
        json={"display_name": "Blocked Add"},
    )
    assert add_cust.status_code == 403
    assert "customers:add" in add_cust.json()["detail"]

    # 2. Tenant IP Allowlist / Blocklist
    ip_res = await client.patch(
        "/api/v1/tenants/me/ip-policy",
        headers=owner_headers,
        json={"allowed_ips": ["10.10.0.0/16"], "blocked_ips": ["10.10.0.99"]},
    )
    assert ip_res.status_code == 200

    # IP outside allowlist is rejected on login & API
    bad_ip_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "prem.cab@gindiahr.com", "password": "12345678"},
        headers={"X-Forwarded-For": "198.51.100.50"},
    )
    assert bad_ip_login.status_code == 403

    good_ip_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "prem.cab@gindiahr.com", "password": "12345678"},
        headers={"X-Forwarded-For": "10.10.0.25"},
    )
    assert good_ip_login.status_code == 200

    # Clear tenant IP policy
    await client.patch(
        "/api/v1/tenants/me/ip-policy",
        headers={**owner_headers, "X-Forwarded-For": "10.10.0.25"},
        json={"allowed_ips": [], "blocked_ips": []},
    )

    # 3. Superadmin Read-Only mode & Timed Block
    ro_gov = await client.patch(
        f"/api/v1/admin/tenants/{cab_tenant_id}/governance",
        headers=sa_headers,
        json={
            "status": "read_only",
            "blocked_until": None,
            "superadmin_allowed_ips": [],
            "superadmin_blocked_ips": [],
        },
    )
    assert ro_gov.status_code == 200

    # Owner can still read, but cannot write
    assert (await client.get("/api/v1/customers", headers=owner_headers)).status_code == 200
    ro_write = await client.post(
        "/api/v1/customers",
        headers=owner_headers,
        json={"display_name": "Should Fail In ReadOnly"},
    )
    assert ro_write.status_code == 403
    assert "read-only" in ro_write.json()["detail"].lower()

    # Timed Block
    future_iso = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    tb_gov = await client.patch(
        f"/api/v1/admin/tenants/{cab_tenant_id}/governance",
        headers=sa_headers,
        json={
            "status": "active",
            "blocked_until": future_iso,
            "superadmin_allowed_ips": [],
            "superadmin_blocked_ips": [],
        },
    )
    assert tb_gov.status_code == 200
    assert (await client.get("/api/v1/customers", headers=owner_headers)).status_code == 403

    # Restore active
    await client.patch(
        f"/api/v1/admin/tenants/{cab_tenant_id}/governance",
        headers=sa_headers,
        json={"status": "active", "blocked_until": None, "superadmin_allowed_ips": [], "superadmin_blocked_ips": []},
    )

    # 4. Reports: Superadmin & Tenant Login Logs + Masked Request/Response Logs
    sa_req_logs = await client.get("/api/v1/admin/reports/request-logs", headers=sa_headers)
    assert sa_req_logs.status_code == 200
    req_rows = sa_req_logs.json()
    assert len(req_rows) >= 1
    login_req = next((r for r in req_rows if r["path"] == "/api/v1/auth/login"), None)
    assert login_req is not None
    assert login_req["request_body"]["password"] == "***MASKED***"

    t_login_logs = await client.get("/api/v1/tenants/me/reports/login-logs", headers=owner_headers)
    assert t_login_logs.status_code == 200
    assert any(l["ip_address"] == "203.0.113.10" for l in t_login_logs.json())
