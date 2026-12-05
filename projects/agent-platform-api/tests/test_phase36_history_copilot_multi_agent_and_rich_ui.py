from uuid import UUID

import pytest
from httpx import AsyncClient

from app.core.industry_seed import ensure_5_industry_tenants
from app.tools.lifecycle_tools import execute_lifecycle_tool


@pytest.mark.asyncio
async def test_chat_history_pagination_rich_ui_and_admin_copilot(
    client: AsyncClient, test_session_factory
):
    async with test_session_factory() as session:
        await ensure_5_industry_tenants(session)

    lg = await client.post(
        "/api/v1/auth/login",
        json={"email": "prem.cab@gindiahr.com", "password": "12345678"},
    )
    assert lg.status_code == 200
    headers = {"Authorization": f"Bearer {lg.json()['access_token']}"}
    tenant_id = UUID(lg.json()["tenant_id"])

    # 1. Specialist Agents Pack
    pack_res = await client.post("/api/v1/agents/specialist-pack", headers=headers)
    assert pack_res.status_code == 201
    assert len(pack_res.json()) == 3

    agents_res = await client.get("/api/v1/agents", headers=headers)
    public_slug = agents_res.json()[-1]["public_slug"]
    agent_id = UUID(agents_res.json()[0]["id"])

    # 2. Public chat OTP login + 3 messages -> test /history pagination & rich ui_blocks
    otp_res = await client.post(
        f"/api/v1/public/auth/{public_slug}/verify-otp",
        json={"identifier": "+919800007777", "otp": "1234", "name": "History Tester"},
    )
    assert otp_res.status_code == 200
    cust_headers = {"Authorization": f"Bearer {otp_res.json()['customer_token']}"}

    c1 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        headers=cust_headers,
        json={"message": "Show me a booking form", "session_id": "hist-1"},
    )
    assert c1.status_code == 200
    assert any(b["type"] == "form" for b in c1.json()["ui_blocks"])

    c2 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        headers=cust_headers,
        json={"message": "What services do you offer?", "session_id": "hist-1", "conversation_id": c1.json()["conversation_id"]},
    )
    assert c2.status_code == 200

    # Fetch newest 2 messages (page 1), then older 2 messages (page 2)
    h1 = await client.get(
        f"/api/v1/public/chat/{public_slug}/history?limit=2&session_id=hist-1",
        headers=cust_headers,
    )
    assert h1.status_code == 200
    d1 = h1.json()
    assert len(d1["messages"]) == 2
    assert d1["has_more"] is True
    assert d1["next_before_id"] is not None

    h2 = await client.get(
        f"/api/v1/public/chat/{public_slug}/history?limit=2&before_id={d1['next_before_id']}&session_id=hist-1",
        headers=cust_headers,
    )
    assert h2.status_code == 200
    assert len(h2.json()["messages"]) == 2

    # 3. Admin AI Copilot: Lead Analysis, Bulk Email Hot Leads, Skip Cold Leads
    async with test_session_factory() as session:
        await execute_lifecycle_tool(
            session,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=UUID("00000000-0000-0000-0000-000000000222"),
            tool_name="capture_and_analyze_lead",
            arguments={
                "customer_name": "Hot Lead",
                "contact_info": "hot@example.com",
                "ai_score": "hot",
                "ai_analysis_summary": "Ready to book corporate fleet",
            },
        )
        await execute_lifecycle_tool(
            session,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=UUID("00000000-0000-0000-0000-000000000333"),
            tool_name="capture_and_analyze_lead",
            arguments={
                "customer_name": "Cold Lead",
                "contact_info": "cold@example.com",
                "ai_score": "cold",
                "ai_analysis_summary": "Just browsing",
            },
        )
        await session.commit()

    ask1 = await client.post(
        "/api/v1/tenants/me/admin-ai/chat",
        headers=headers,
        json={"message": "Aaj ke kitne leads aaye?"},
    )
    assert ask1.status_code == 200
    types1 = {b["type"] for b in ask1.json()["ui_blocks"]}
    assert {"kpi_row", "chart", "table"}.issubset(types1)

    ask2 = await client.post(
        "/api/v1/tenants/me/admin-ai/chat",
        headers=headers,
        json={"message": "Hot leads ko mail kar do"},
    )
    assert ask2.status_code == 200
    assert "contacted" in ask2.json()["reply"]

    ask3 = await client.post(
        "/api/v1/tenants/me/admin-ai/chat",
        headers=headers,
        json={"message": "Cold leads ko skip kar do"},
    )
    assert ask3.status_code == 200
    assert "skipped" in ask3.json()["reply"]
