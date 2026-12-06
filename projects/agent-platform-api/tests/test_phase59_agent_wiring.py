from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Agent, AgentScheduleConfig, Tenant
from app.tools.unified_registry import collect_agent_tools


async def _register_and_login(client: AsyncClient) -> tuple[str, str]:
    email = f"owner_{uuid4().hex[:8]}@example.com"
    slug = f"biz-{uuid4().hex[:8]}"
    res = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "Biz Owner",
            "tenant_name": "Test Biz",
            "tenant_slug": slug,
        },
    )
    assert res.status_code == 201, res.text
    token = res.json()["access_token"]
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    return token, me.json()["active_tenant_id"]


@pytest.mark.asyncio
async def test_allowed_tool_names_filtering(test_session_factory: async_sessionmaker[AsyncSession]):
    async with test_session_factory() as db:
        tenant = Tenant(name="Filter Corp", slug=f"filter-{uuid4().hex[:6]}")
        db.add(tenant)
        await db.flush()

        ag_all = Agent(
            tenant_id=tenant.id,
            name="Unrestricted",
            slug=f"all-{uuid4().hex[:6]}",
            public_slug=f"pub-all-{uuid4().hex[:6]}",
        )
        ag_restricted = Agent(
            tenant_id=tenant.id,
            name="Restricted",
            slug=f"res-{uuid4().hex[:6]}",
            public_slug=f"pub-res-{uuid4().hex[:6]}",
        )
        db.add_all([ag_all, ag_restricted])
        await db.flush()
        db.add_all([
            AgentScheduleConfig(tenant_id=tenant.id, agent_id=ag_all.id, allowed_tool_names_json=[]),
            AgentScheduleConfig(tenant_id=tenant.id, agent_id=ag_restricted.id, allowed_tool_names_json=["capture_and_analyze_lead"]),
        ])
        await db.commit()

        all_tools = await collect_agent_tools(db, tenant_id=tenant.id, agent_id=ag_all.id)
        assert len(all_tools) >= 2
        assert "capture_and_analyze_lead" in all_tools

        restricted_tools = await collect_agent_tools(db, tenant_id=tenant.id, agent_id=ag_restricted.id)
        assert list(restricted_tools.keys()) == ["capture_and_analyze_lead"]


@pytest.mark.asyncio
async def test_agent_kb_list_detach_capabilities_and_playground(client: AsyncClient):
    token, _ = await _register_and_login(client)
    headers = {"Authorization": f"Bearer {token}"}

    ag_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Support Bot",
            "slug": f"support-{uuid4().hex[:6]}",
            "allowed_tool_names": ["capture_and_analyze_lead"],
        },
    )
    assert ag_res.status_code == 201, ag_res.text
    agent_id = ag_res.json()["id"]

    kb_res = await client.post(
        "/api/v1/knowledge-bases",
        headers=headers,
        json={"name": "Refund Policy", "audience_role": "customer"},
    )
    assert kb_res.status_code == 201, kb_res.text
    kb_id = kb_res.json()["id"]

    attach_res = await client.post(f"/api/v1/agents/{agent_id}/knowledge-bases/{kb_id}", headers=headers)
    assert attach_res.status_code == 201

    list_res = await client.get(f"/api/v1/agents/{agent_id}/knowledge-bases", headers=headers)
    assert list_res.status_code == 200
    assert [k["id"] for k in list_res.json()] == [kb_id]

    detach_res = await client.delete(f"/api/v1/agents/{agent_id}/knowledge-bases/{kb_id}", headers=headers)
    assert detach_res.status_code == 200

    list_after = await client.get(f"/api/v1/agents/{agent_id}/knowledge-bases", headers=headers)
    assert list_after.status_code == 200
    assert list_after.json() == []

    caps_res = await client.get("/api/v1/agents/available-capabilities", headers=headers)
    assert caps_res.status_code == 200
    assert any(c["name"] == "capture_and_analyze_lead" for c in caps_res.json())

    pg_res = await client.post(
        f"/api/v1/agents/{agent_id}/playground",
        headers=headers,
        json={"message": "Hello, what can you help with?", "audience_role": "customer"},
    )
    assert pg_res.status_code == 200, pg_res.text
    pg_data = pg_res.json()
    assert pg_data["conversation_id"]
    assert isinstance(pg_data["reply"], str) and len(pg_data["reply"]) > 0
