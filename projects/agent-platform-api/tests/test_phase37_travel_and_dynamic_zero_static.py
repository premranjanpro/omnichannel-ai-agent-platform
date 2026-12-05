import pytest
from httpx import AsyncClient

from app.core.industry_seed import ensure_5_industry_tenants


@pytest.mark.asyncio
async def test_travel_packages_tenant_dynamic_quick_replies_and_zero_static_tool_scoring(
    client: AsyncClient, test_session_factory
):
    async with test_session_factory() as session:
        await ensure_5_industry_tenants(session)

    # 1. Login as Travel Packages owner
    lg = await client.post(
        "/api/v1/auth/login",
        json={"email": "prem.travelpackages@gindiahr.com", "password": "12345678"},
    )
    assert lg.status_code == 200
    assert lg.json()["tenant_slug"] == "wanderlust-travels"
    headers = {"Authorization": f"Bearer {lg.json()['access_token']}"}

    # Verify multiple RAG package KBs & role-scoped tools
    kbs = (await client.get("/api/v1/knowledge-bases", headers=headers)).json()
    assert len(kbs) >= 4
    tools = (await client.get("/api/v1/tools", headers=headers)).json()
    tool_roles = {t["name"]: t["audience_role"] for t in tools}
    assert tool_roles.get("book_travel_package") == "customer"
    assert tool_roles.get("get_travel_agent_commission") == "travel_agent"

    # 2. Verify dynamic public quick_replies (not static!)
    agents = (await client.get("/api/v1/agents", headers=headers)).json()
    pub_slug = agents[0]["public_slug"]
    meta = (await client.get(f"/api/v1/public/agents/{pub_slug}")).json()
    assert len(meta["quick_replies"]) >= 2
    assert any("Kashmir" in q or "Goa" in q or "holiday" in q.lower() for q in meta["quick_replies"])

    # 3. Verify RAG itinerary answer for Kashmir package (uses tenant's own RAG files)
    chat_res = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Show me Kashmir package itinerary and price", "session_id": "trv-1"},
    )
    assert chat_res.status_code == 200
    body = chat_res.json()
    assert "Gulmarg" in body["reply"] or "18,500" in body["reply"]
    assert len(body["citations"]) >= 1
