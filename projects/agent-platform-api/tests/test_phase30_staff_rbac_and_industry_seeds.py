import pytest
from httpx import AsyncClient

from app.core.industry_seed import ensure_5_industry_tenants


@pytest.mark.asyncio
async def test_five_industry_tenants_and_staff_menu_rbac(client: AsyncClient, test_session_factory):
    # Seed the 5 industry tenants in the isolated test DB
    async with test_session_factory() as session:
        await ensure_5_industry_tenants(session)
        # Idempotency check
        await ensure_5_industry_tenants(session)

    owner_emails = [
        ("prem.cab@gindiahr.com", "metro-cabs"),
        ("prem.hotel@gindiahr.com", "royal-hotel"),
        ("prem.hospital@gindiahr.com", "apex-hospital"),
        ("prem.school@gindiahr.com", "sunrise-school"),
        ("prem.shop@gindiahr.com", "bharatmart-shop"),
    ]

    cab_owner_headers = {}
    for email, expected_slug in owner_emails:
        login_res = await client.post("/api/v1/auth/login", json={"email": email, "password": "12345678"})
        assert login_res.status_code == 200, f"Login failed for {email}: {login_res.text}"
        token = login_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        if expected_slug == "metro-cabs":
            cab_owner_headers = headers

        me_res = await client.get("/api/v1/auth/me", headers=headers)
        assert me_res.status_code == 200
        me_data = me_res.json()
        assert me_data["active_tenant_slug"] == expected_slug
        assert me_data["allowed_menus"] == ["*"]

        members_res = await client.get("/api/v1/tenants/me/members", headers=headers)
        assert members_res.status_code == 200
        members = members_res.json()
        assert len(members) == 5
        roles_set = {m["role"] for m in members}
        assert roles_set == {"owner", "admin", "manager", "operator", "viewer"}

        roles_res = await client.get("/api/v1/roles", headers=headers)
        assert roles_res.status_code == 200
        assert len(roles_res.json()) >= 2

        kb_res = await client.get("/api/v1/knowledge-bases", headers=headers)
        assert kb_res.status_code == 200
        assert len(kb_res.json()) >= 2

        flows_res = await client.get("/api/v1/flows", headers=headers)
        assert flows_res.status_code == 200
        assert len(flows_res.json()) >= 1

    # Verify operator login gets restricted menus (not '*')
    op_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "operator.cab@gindiahr.com", "password": "12345678"},
    )
    assert op_login.status_code == 200
    op_token = op_login.json()["access_token"]
    op_me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {op_token}"})
    assert op_me.status_code == 200
    assert op_me.json()["role"] == "operator"
    assert "*" not in op_me.json()["allowed_menus"]
    assert "inbox" in op_me.json()["allowed_menus"]

    # Owner creates a new staff user with custom menus and updates permissions
    add_res = await client.post(
        "/api/v1/tenants/me/members",
        headers=cab_owner_headers,
        json={
            "email": "custom.cab@gindiahr.com",
            "full_name": "Custom Cab Staff",
            "password": "12345678",
            "role": "manager",
            "allowed_menus": ["agents", "inbox"],
        },
    )
    assert add_res.status_code == 201, add_res.text
    custom_user_id = add_res.json()["user_id"]
    assert add_res.json()["allowed_menus"] == ["agents", "inbox"]

    patch_res = await client.patch(
        f"/api/v1/tenants/me/members/{custom_user_id}/permissions",
        headers=cab_owner_headers,
        json={"role": "viewer", "allowed_menus": ["inbox", "evals"]},
    )
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["role"] == "viewer"
    assert patch_res.json()["allowed_menus"] == ["inbox", "evals"]

    custom_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "custom.cab@gindiahr.com", "password": "12345678"},
    )
    assert custom_login.status_code == 200
    custom_me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {custom_login.json()['access_token']}"},
    )
    assert custom_me.status_code == 200
    assert custom_me.json()["allowed_menus"] == ["inbox", "evals"]
