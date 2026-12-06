from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.core.config import get_settings


async def _login_superadmin(client: AsyncClient) -> dict[str, str]:
    s = get_settings()
    res = await client.post("/api/v1/auth/login", json={"email": s.superadmin_email, "password": s.superadmin_password})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.mark.asyncio
async def test_global_agent_templates_industry_filter_clone_edit_delete(client: AsyncClient, test_session_factory):
    from app.core.global_agent_templates import ensure_global_agent_templates

    async with test_session_factory() as db:
        await ensure_global_agent_templates(db)

    sa_headers = await _login_superadmin(client)
    all_tpls = await client.get("/api/v1/agents/admin/global-templates", headers=sa_headers)
    assert all_tpls.status_code == 200
    industries = {t["industry"] for t in all_tpls.json()}
    assert {"cab", "hospital", "ecommerce", "salon", "hotel", "school"}.issubset(industries)

    # Register a Salon tenant
    slug = f"glam-{uuid4().hex[:6]}"
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"{slug}@example.com",
            "password": "StrongPassword123!",
            "full_name": "Salon Owner",
            "tenant_name": "Glamour Studio",
            "tenant_slug": slug,
        },
    )
    assert reg.status_code == 201
    t_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    await client.patch("/api/v1/tenants/me/profile", headers=t_headers, json={"industry": "salon"})

    # Tenant sees ONLY salon templates with {{business_name}} replaced by "Glamour Studio"
    t_tpls = await client.get("/api/v1/agents/global-templates", headers=t_headers)
    assert t_tpls.status_code == 200
    rows = t_tpls.json()
    assert len(rows) >= 2
    assert all(r["industry"] == "salon" for r in rows)
    assert all("Glamour Studio" in r["name"] for r in rows)
    assert all("{{business_name}}" not in r["system_prompt"] for r in rows)

    tpl_id = rows[0]["id"]

    # Tenant CANNOT edit or delete Superadmin's global template directly
    bad_edit = await client.put(f"/api/v1/agents/{tpl_id}", headers=t_headers, json={"name": "Hacked"})
    assert bad_edit.status_code == 404
    bad_del = await client.delete(f"/api/v1/agents/{tpl_id}", headers=t_headers)
    assert bad_del.status_code == 404

    # Tenant clones template into their own account -> CAN edit & delete the clone
    cloned = await client.post(f"/api/v1/agents/global-templates/{tpl_id}/clone", headers=t_headers)
    assert cloned.status_code == 201, cloned.text
    clone_id = cloned.json()["id"]
    assert "Glamour Studio" in cloned.json()["name"]

    ok_edit = await client.put(f"/api/v1/agents/{clone_id}", headers=t_headers, json={"name": "My Custom Salon Bot"})
    assert ok_edit.status_code == 200
    assert ok_edit.json()["name"] == "My Custom Salon Bot"

    ok_del = await client.delete(f"/api/v1/agents/{clone_id}", headers=t_headers)
    assert ok_del.status_code == 200

    # Superadmin hides template_public=False -> tenant no longer sees it
    hide = await client.patch(
        f"/api/v1/agents/admin/global-templates/{tpl_id}",
        headers=sa_headers,
        json={"template_public": False},
    )
    assert hide.status_code == 200
    t_tpls_after = await client.get("/api/v1/agents/global-templates", headers=t_headers)
    assert tpl_id not in {r["id"] for r in t_tpls_after.json()}
