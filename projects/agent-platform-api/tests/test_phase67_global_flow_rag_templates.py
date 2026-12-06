from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.core.global_agent_templates import ensure_global_agent_templates, ensure_global_kb_and_flow_templates


@pytest.mark.asyncio
async def test_global_flow_and_kb_templates_clone(client: AsyncClient, test_session_factory):
    async with test_session_factory() as db:
        await ensure_global_agent_templates(db)
        await ensure_global_kb_and_flow_templates(db)

    slug = f"salon-{uuid4().hex[:6]}"
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"{slug}@example.com",
            "password": "StrongPassword123!",
            "full_name": "Salon Owner",
            "tenant_name": "Luxe Salon",
            "tenant_slug": slug,
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    await client.patch("/api/v1/tenants/me/profile", headers=headers, json={"industry": "salon"})

    # 1. Global KB templates filtered to salon + {{business_name}} replaced
    kbs = await client.get("/api/v1/knowledge-bases/global-templates", headers=headers)
    assert kbs.status_code == 200
    assert len(kbs.json()) >= 1
    assert "Luxe Salon" in kbs.json()[0]["name"]

    cloned_kb = await client.post(
        f"/api/v1/knowledge-bases/global-templates/{kbs.json()[0]['id']}/clone",
        headers=headers,
    )
    assert cloned_kb.status_code == 201, cloned_kb.text
    assert "Luxe Salon" in cloned_kb.json()["name"]

    # 2. Clone a salon agent first, then clone a global flow template into it
    ag_tpls = await client.get("/api/v1/agents/global-templates", headers=headers)
    cloned_ag = await client.post(
        f"/api/v1/agents/global-templates/{ag_tpls.json()[0]['id']}/clone",
        headers=headers,
    )
    assert cloned_ag.status_code == 201

    flows = await client.get("/api/v1/flows/global-templates", headers=headers)
    assert flows.status_code == 200
    assert len(flows.json()) >= 1
    assert "Luxe Salon" in flows.json()[0]["name"]

    cloned_fl = await client.post(
        f"/api/v1/flows/global-templates/{flows.json()[0]['id']}/clone",
        headers=headers,
    )
    assert cloned_fl.status_code == 201, cloned_fl.text
    assert "Luxe Salon" in cloned_fl.json()["name"]
