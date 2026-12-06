from uuid import uuid4

import pytest
from httpx import AsyncClient


async def _register(client: AsyncClient) -> dict[str, str]:
    email = f"biz_{uuid4().hex[:8]}@example.com"
    slug = f"biz-{uuid4().hex[:8]}"
    res = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "Owner",
            "tenant_name": "Starter Co",
            "tenant_slug": slug,
        },
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.mark.asyncio
async def test_business_profile_and_apply_template(client: AsyncClient):
    headers = await _register(client)

    prof = await client.get("/api/v1/tenants/me/profile", headers=headers)
    assert prof.status_code == 200
    assert prof.json()["onboarding_completed"] is False

    upd = await client.patch(
        "/api/v1/tenants/me/profile",
        headers=headers,
        json={
            "industry": "cab",
            "timezone": "Asia/Kolkata",
            "language": "en-hi",
            "description": "24x7 airport cab service",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["industry"] == "cab"
    assert upd.json()["onboarding_completed"] is True

    tpl = await client.post(
        "/api/v1/tenants/me/apply-template",
        headers=headers,
        json={"template_key": "cab"},
    )
    assert tpl.status_code == 200, tpl.text
    data = tpl.json()
    assert data["status"] == "applied"
    assert data["agent_id"]
    assert data["knowledge_base_id"]

    # Verify starter agent has the starter KB attached
    kbs = await client.get(f"/api/v1/agents/{data['agent_id']}/knowledge-bases", headers=headers)
    assert kbs.status_code == 200
    assert len(kbs.json()) == 1


@pytest.mark.asyncio
async def test_agent_publish_and_rollback(client: AsyncClient):
    headers = await _register(client)
    ag_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Draft Bot", "slug": f"draft-{uuid4().hex[:6]}", "system_prompt": "V1 prompt"},
    )
    assert ag_res.status_code == 201
    agent_id = ag_res.json()["id"]

    pub1 = await client.post(f"/api/v1/agents/{agent_id}/publish", headers=headers)
    assert pub1.status_code == 200
    assert pub1.json()["published_version"] == 1

    await client.put(
        f"/api/v1/agents/{agent_id}",
        headers=headers,
        json={"name": "Draft Bot V2", "system_prompt": "V2 prompt"},
    )
    pub2 = await client.post(f"/api/v1/agents/{agent_id}/publish", headers=headers)
    assert pub2.status_code == 200
    assert pub2.json()["published_version"] == 2
    assert pub2.json()["has_previous_version"] is True

    rb = await client.post(f"/api/v1/agents/{agent_id}/rollback", headers=headers)
    assert rb.status_code == 200
    assert rb.json()["name"] == "Draft Bot"
    assert rb.json()["system_prompt"] == "V1 prompt"
