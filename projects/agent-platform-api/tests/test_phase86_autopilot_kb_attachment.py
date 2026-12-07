"""Acceptance tests for Autopilot explicit AgentKnowledgeBase linking, RAG retrieval, and safe rollback."""

import json
from uuid import UUID, uuid4

import pytest
from app.database.models import Agent, AgentKnowledgeBase, Document, DocumentChunk, KnowledgeBase
from app.embeddings.factory import get_embedding_provider
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolSpec
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from sqlalchemy import select


class _StaticBlueprintLLM(LLMProvider):
    provider_name = "static_test"

    def __init__(self, payload: dict) -> None:
        self._payload = json.dumps(payload)

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2) -> LLMResponse:
        return LLMResponse(content=self._payload, provider=self.provider_name, model=model, input_tokens=40, output_tokens=80)

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> LLMToolResponse:
        return LLMToolResponse(content="OK", provider=self.provider_name, model=model, input_tokens=10, output_tokens=10, tool_calls=[])

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2):
        yield StreamChunk(delta="", done=True)


@pytest.mark.asyncio
async def test_autopilot_attaches_new_and_existing_kb_retrieves_policy_and_rolls_back(
    client, test_session_factory, monkeypatch
):
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"kb-auto-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Policy Owner",
            "tenant_name": "Nova Robotics",
            "tenant_slug": f"novarob-{suffix}",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    tenant_id = UUID(reg.json()["tenant_id"])
    headers = {"Authorization": f"Bearer {token}"}

    # Seed a pre-existing Knowledge Base before Autopilot runs
    existing_kb_name = "Legacy Warranty Policy"
    existing_policy_text = "Nova Robotics provides a 45-day no-questions-asked warranty replacement for all hardware."
    async with test_session_factory() as db:
        kb = KnowledgeBase(
            tenant_id=tenant_id,
            name=existing_kb_name,
            description="Pre-existing warranty docs",
            audience_role="customer",
        )
        db.add(kb)
        await db.flush()
        existing_kb_id = kb.id
        doc = Document(
            tenant_id=tenant_id,
            knowledge_base_id=kb.id,
            filename="warranty.txt",
            content_type="text/plain",
            storage_path="test://warranty.txt",
            status="completed",
        )
        db.add(doc)
        await db.flush()
        embedder = get_embedding_provider(kb.embedding_provider)
        vec = (
            await embedder.embed_texts(
                [existing_policy_text],
                model=kb.embedding_model,
                dimensions=kb.embedding_dimensions,
            )
        )[0]
        db.add(
            DocumentChunk(
                tenant_id=tenant_id,
                knowledge_base_id=kb.id,
                document_id=doc.id,
                chunk_index=0,
                page_number=1,
                content=existing_policy_text,
                token_count=len(existing_policy_text.split()),
                embedding_vector=vec,
                metadata_json={"filename": "warranty.txt", "page": 1},
            )
        )
        await db.commit()

    # Patch structured LLM for deterministic BusinessBlueprint compilation
    bp_payload = {
        "business_name": "Nova Robotics",
        "industry": "robotics",
        "tone": "helpful and precise",
        "languages": ["en"],
        "channels": ["web_public"],
        "user_types": [{"role_key": "customer", "display_name": "Customer", "description": "Buyer"}],
        "offerings": [{"name": "Warehouse Drone", "description": "Autonomous inventory drone", "price_hint": "$4999"}],
        "rules": [
            {
                "key": "cancellation_policy",
                "kind": "policy",
                "text": "Cancellation is free within 24 hours; after 24 hours a 15% restocking fee applies.",
            }
        ],
        "desired_capabilities": [
            {"key": "answer_policy", "description": "Answer cancellation and warranty policy questions"}
        ],
        "integrations_needed": [],
        "open_questions": [],
        "assumptions": [],
    }
    fake_llm = _StaticBlueprintLLM(bp_payload)

    async def _fake_resolve(*_a, **_kw):
        return [(fake_llm, "static-v1", "global")]

    monkeypatch.setattr("app.llm.structured.resolve_llm_with_failover", _fake_resolve)

    # 1. Generate Autopilot blueprint & plan with a business cancellation policy
    plan_res = await client.post(
        "/api/v1/autopilot/blueprint",
        headers=headers,
        json={
            "text": (
                "Nova Robotics sells automated warehouse drones. "
                "Cancellation is free within 24 hours; after 24 hours a 15% restocking fee applies."
            ),
            "mode": "copilot",
        },
    )
    assert plan_res.status_code == 201, plan_res.text
    plan_data = plan_res.json()
    plan_id = plan_data["plan_id"]
    actions = plan_data["actions"]

    attach_actions = [a for a in actions if a["type"] == "attach_kb"]
    assert len(attach_actions) >= 1, f"Expected attach_kb action in plan: {[a['type'] for a in actions]}"
    assert "kb.primary" in attach_actions[0]["depends_on"]

    # 2. Apply the Autopilot plan
    apply_res = await client.post(f"/api/v1/autopilot/plans/{plan_id}/apply", headers=headers)
    assert apply_res.status_code == 200, apply_res.text
    assert apply_res.json()["status"] in {"completed", "applied", "partial", "waiting_approval"}

    # 3. Verify AgentKnowledgeBase links exist for BOTH the newly created primary KB and the pre-existing KB
    async with test_session_factory() as db:
        agents = (
            await db.execute(select(Agent).where(Agent.tenant_id == tenant_id))
        ).scalars().all()
        assert len(agents) >= 1
        primary_agent = agents[0]

        links = (
            await db.execute(
                select(AgentKnowledgeBase).where(
                    AgentKnowledgeBase.tenant_id == tenant_id,
                    AgentKnowledgeBase.agent_id == primary_agent.id,
                )
            )
        ).scalars().all()
        linked_kb_ids = {lk.knowledge_base_id for lk in links}
        assert len(linked_kb_ids) >= 2, f"Expected >=2 linked KBs (new + existing), got {len(linked_kb_ids)}"
        assert existing_kb_id in linked_kb_ids

        # 4. Run actual runtime RAG retrieval against the Autopilot-created agent
        res_new = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=tenant_id,
                agent_id=primary_agent.id,
                text="What is Nova Robotics cancellation and restocking fee policy?",
                channel="web_public",
                external_user_id="policy-tester-1",
            ),
        )
        assert len(res_new.citations) >= 1, "Expected RAG citations from Autopilot-created KB"
        assert any("business_policies.txt" in c["filename"] for c in res_new.citations)

        res_existing = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=tenant_id,
                agent_id=primary_agent.id,
                text="What is the 45-day warranty replacement policy for Nova Robotics hardware?",
                channel="web_public",
                external_user_id="policy-tester-2",
            ),
        )
        assert len(res_existing.citations) >= 1, "Expected RAG citations from pre-existing KB"
        assert any("warranty.txt" in c["filename"] for c in res_existing.citations)

    # 5. Rollback plan -> AgentKnowledgeBase links removed cleanly, pre-existing KB remains intact
    rb_res = await client.post(f"/api/v1/autopilot/plans/{plan_id}/rollback", headers=headers)
    assert rb_res.status_code == 200, rb_res.text

    async with test_session_factory() as db:
        rem_links = (
            await db.execute(
                select(AgentKnowledgeBase).where(AgentKnowledgeBase.tenant_id == tenant_id)
            )
        ).scalars().all()
        assert len(rem_links) == 0

        # Pre-existing KB was NOT created by Autopilot, so it must remain intact
        still_exists = await db.get(KnowledgeBase, existing_kb_id)
        assert still_exists is not None
