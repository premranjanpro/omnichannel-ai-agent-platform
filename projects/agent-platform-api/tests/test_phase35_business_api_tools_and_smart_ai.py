import pytest
from httpx import ASGITransport, AsyncClient

from app.core.industry_seed import ensure_5_industry_tenants
from app.llm.base import ChatMessage
from app.llm.mock_adapter import MockLLMProvider


@pytest.mark.asyncio
async def test_role_scoped_business_tools_smart_mock_and_model_set_default(
    client: AsyncClient, test_session_factory
):
    async with test_session_factory() as session:
        await ensure_5_industry_tenants(session)

    # 1. Verify Metro Cabs has role-scoped tools (customer, driver, corporate)
    lg = await client.post(
        "/api/v1/auth/login",
        json={"email": "prem.cab@gindiahr.com", "password": "12345678"},
    )
    assert lg.status_code == 200
    headers = {"Authorization": f"Bearer {lg.json()['access_token']}"}

    tools_res = await client.get("/api/v1/tools", headers=headers)
    assert tools_res.status_code == 200
    tools = tools_res.json()
    tool_roles = {t["name"]: t["audience_role"] for t in tools}
    assert tool_roles.get("create_cab_booking") == "customer"
    assert tool_roles.get("get_driver_earnings") == "driver"
    assert tool_roles.get("get_corporate_invoice") == "corporate"

    # 2. Verify Set-Default Model binds across tenant agents
    m_res = await client.post(
        "/api/v1/models",
        headers=headers,
        json={"display_name": "Default Mock Pro", "provider": "mock", "model_id": "mock-gpt-4o"},
    )
    assert m_res.status_code == 201
    m_id = m_res.json()["id"]
    act_res = await client.post(f"/api/v1/models/{m_id}/set-default", headers=headers)
    assert act_res.status_code == 200
    assert act_res.json()["updated_agents"] >= 1

    # 3. Verify Smart MockLLM uses RAG excerpts & formats tool ai_reaction_instruction cleanly
    mock = MockLLMProvider()
    rag_reply = await mock.generate(
        [
            ChatMessage(
                role="system",
                content="Use these verified excerpts:\n\n[Source: cab_rates.txt, Page 1] Airport Sedan Rs 799.",
            ),
            ChatMessage(role="user", content="What is the airport cab rate?"),
        ],
        model="mock-gpt-4o",
    )
    assert "Airport Sedan Rs 799" in rag_reply.content
    assert "[mock-gpt-4o" not in rag_reply.content

    tool_reply = await mock.generate(
        [
            ChatMessage(role="user", content="Book cab"),
            ChatMessage(
                role="tool",
                content='{"result": {"booking_id": "CAB-9001", "status": "confirmed"}, "ai_reaction_instruction": "Confirm booking CAB-9001 warmly."}',
            ),
        ],
        model="mock-gpt-4o",
    )
    assert "Confirm booking CAB-9001 warmly." in tool_reply.content
    assert "CAB-9001" in tool_reply.content
