import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.industry_seed import ensure_5_industry_tenants
from app.database.models import FlowRun
from app.rag.pipeline import RagPipelineConfig, rewrite_conversational_query, run_rag_pipeline
from app.workflows.conversational_flow import FlowNodeOutcome, register_flow_node


@pytest.mark.asyncio
async def test_stateful_flow_and_rag_pipeline_with_citations_and_confidence_gate(
    client: AsyncClient, test_session_factory
):
    async with test_session_factory() as session:
        await ensure_5_industry_tenants(session)

    # Login as Metro Cabs owner
    lg = await client.post(
        "/api/v1/auth/login",
        json={"email": "prem.cab@gindiahr.com", "password": "12345678"},
    )
    assert lg.status_code == 200
    headers = {"Authorization": f"Bearer {lg.json()['access_token']}"}

    agents_res = await client.get("/api/v1/agents", headers=headers)
    assert agents_res.status_code == 200
    agent = agents_res.json()[0]
    agent_id = agent["id"]
    public_slug = agent["public_slug"]

    # Register a custom node dynamically to verify extensibility
    @register_flow_node("custom_promo")
    async def _handle_promo(_node, state, _msg):
        state["promo_applied"] = "AIRPORT10"
        return FlowNodeOutcome(status="continue", prompt_hint="Applied promo AIRPORT10.")

    # Create a conditional stateful flow
    flow_res = await client.post(
        "/api/v1/flows",
        headers=headers,
        json={
            "agent_id": agent_id,
            "name": "Stateful Airport Flow",
            "description": "Branch on airport keyword",
            "nodes": [
                {"id": "n1", "type": "trigger", "label": "Start"},
                {
                    "id": "n2",
                    "type": "condition",
                    "label": "Check Airport",
                    "data": {"variable": "last_message", "operator": "contains", "value": "airport"},
                },
                {"id": "n3", "type": "custom_promo", "label": "Apply Promo"},
                {"id": "n4", "type": "ai_reply", "label": "Airport Quote"},
                {"id": "n5", "type": "end", "label": "Done"},
            ],
            "edges": [
                {"source": "n1", "target": "n2"},
                {"source": "n2", "target": "n3", "label": "true"},
                {"source": "n3", "target": "n4"},
                {"source": "n4", "target": "n5"},
            ],
        },
    )
    assert flow_res.status_code == 201

    # Turn 1: triggers n1 -> n2 (true) -> n3 (custom_promo) -> pauses at n4 (ai_reply)
    t1 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"message": "I need an airport cab", "session_id": "stateful-qa-1"},
    )
    assert t1.status_code == 200, t1.text
    d1 = t1.json()
    assert d1["flow_step"]["current_node_id"] == "n4"
    assert d1["flow_step"]["status"] == "waiting_input"
    conv_id = d1["conversation_id"]

    # Verify FlowRun persisted custom_promo state in DB
    from uuid import UUID

    async with test_session_factory() as session:
        run = (
            await session.execute(select(FlowRun).where(FlowRun.conversation_id == UUID(conv_id)))
        ).scalar_one_or_none()
        assert run is not None
        assert run.state_json.get("promo_applied") == "AIRPORT10"

    # Turn 2: advances from n4 -> n5 (end) -> completed
    t2 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={
            "message": "Thanks, confirm it",
            "session_id": "stateful-qa-1",
            "conversation_id": conv_id,
        },
    )
    assert t2.status_code == 200
    assert t2.json()["flow_step"]["current_node_id"] == "n5"
    assert t2.json()["flow_step"]["status"] == "completed"

    # RAG Query Rewriter + Confidence Gate unit check
    rewritten = rewrite_conversational_query("what is its rate?", ["Tell me about airport sedan"])
    assert "airport sedan" in rewritten.lower()

    kb_res = await client.get("/api/v1/knowledge-bases", headers=headers)
    kb_ids = [k["id"] for k in kb_res.json()]
    async with test_session_factory() as session:
        from uuid import UUID

        rag_ok = await run_rag_pipeline(
            session,
            tenant_id=UUID(lg.json()["tenant_id"]),
            knowledge_base_ids=[UUID(x) for x in kb_ids],
            query="airport cab fare",
            config=RagPipelineConfig(min_confidence=0.01),
        )
        assert len(rag_ok.citations) >= 1
        assert rag_ok.low_confidence is False

        rag_low = await run_rag_pipeline(
            session,
            tenant_id=UUID(lg.json()["tenant_id"]),
            knowledge_base_ids=[UUID(x) for x in kb_ids],
            query="quantum physics mars colonization",
            config=RagPipelineConfig(min_confidence=0.99),
        )
        assert rag_low.low_confidence is True
        assert "Confidence" in rag_low.system_instruction
