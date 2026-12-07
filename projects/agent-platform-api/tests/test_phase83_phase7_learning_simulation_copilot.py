from uuid import UUID, uuid4

import pytest
from app.autopilot.actions import execute_action, register_builtin_actions
from app.autopilot.knowledge_gaps import record_knowledge_gap
from app.autopilot.schemas import ActionContext
from app.database.models import Agent, CapabilityMatrixEntry, Document, EvalSuite, KnowledgeGap


@pytest.mark.asyncio
async def test_knowledge_gap_capture_dedup_sensitive_flag_and_approve_to_kb(client, test_session_factory):
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Learn Corp",
            "tenant_slug": f"learn-{uuid4().hex[:6]}",
            "full_name": "Owner",
            "email": f"learn-{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    async with test_session_factory() as db:
        g1 = await record_knowledge_gap(
            db,
            tenant_id=tenant_id,
            question_text="What is your refund policy for late cancellations?",
            source_reason="low_confidence",
            draft_answer="Full refund if canceled 24 hours prior.",
        )
        # Duplicate question increments occurrences
        g2 = await record_knowledge_gap(
            db,
            tenant_id=tenant_id,
            question_text="What is your refund policy for late cancellations?!",
            source_reason="low_confidence",
        )
        await db.commit()
        assert g1.id == g2.id
        assert g2.occurrences == 2
        # Refund/pricing topics always require owner review
        assert g2.requires_owner_review is True
        gap_id = str(g1.id)

    listed = await client.get("/api/v1/autopilot/knowledge-gaps", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["occurrences"] == 2

    approved = await client.post(
        f"/api/v1/autopilot/knowledge-gaps/{gap_id}/approve",
        headers=headers,
        json={"answer_text": "100% refund up to 24 hours prior; 50% refund within 24 hours."},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    doc_id = UUID(approved.json()["document_id"])

    async with test_session_factory() as db:
        doc = await db.get(Document, doc_id)
        assert doc is not None and doc.status == "completed"
        gap = await db.get(KnowledgeGap, UUID(gap_id))
        assert gap is not None and gap.resolved_document_id == doc.id


@pytest.mark.asyncio
async def test_simulation_lab_unlocks_publish_gate_and_copilot_v2_pulse(client, test_session_factory, monkeypatch):
    from types import SimpleNamespace

    register_builtin_actions()
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Sim Corp",
            "tenant_slug": f"sim-{uuid4().hex[:6]}",
            "full_name": "Owner",
            "email": f"sim-{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    async with test_session_factory() as db:
        ag = Agent(
            tenant_id=tenant_id,
            name="Sim Agent",
            slug="sim-agent",
            public_slug=f"sim-{uuid4().hex[:6]}",
            llm_provider="mock",
            llm_model="mock-gpt-4o",
            is_public=False,
            status="active",
        )
        db.add(ag)
        await db.flush()
        db.add(
            EvalSuite(
                tenant_id=tenant_id,
                agent_id=ag.id,
                name="Core Sim Suite",
                test_cases_json=[
                    {"kind": "general", "prompt": "What are your hours?", "expected_keywords": []},
                    {"kind": "honesty", "prompt": "Check live stock right now", "must_state_limitation": True},
                ],
                min_pass_rate=0.8,
            )
        )
        db.add(
            CapabilityMatrixEntry(
                tenant_id=tenant_id,
                capability_key="live_stock",
                title="Live Stock Check",
                mode="unavailable",
                backing_json=[],
                missing_json=["inventory API"],
                confidence=0.3,
            )
        )
        await db.commit()
        agent_id = str(ag.id)

    # Patch simulation turn so the agent genuinely states limitations on unavailable capabilities
    async def _honest_sim_turn(_db, msg):
        if "live stock" in (msg.text or "").lower():
            return SimpleNamespace(
                reply="I cannot check live stock right now because no inventory API is connected; our human team can assist.",
                actions_performed=[],
                rag_confidence=0.9,
            )
        return SimpleNamespace(
            reply="Our business hours are 9 AM to 6 PM Monday through Saturday.",
            actions_performed=[],
            rag_confidence=0.9,
        )

    monkeypatch.setattr("app.autopilot.simulation.run_agent_turn", _honest_sim_turn)

    # 1. Run Simulation Lab (dry_run=True) -> passes with 0 honesty failures & updates EvalSuite.last_passed
    sim = await client.post(
        "/api/v1/autopilot/simulations",
        headers=headers,
        json={"agent_id": agent_id},
    )
    assert sim.status_code == 200, sim.text
    sdata = sim.json()
    assert sdata["total_cases"] == 2
    assert sdata["honesty_failures"] == 0
    assert sdata["ready_to_publish"] is True

    # 2. Now publish_agent succeeds because EvalSuite passed!
    async with test_session_factory() as db:
        ctx = ActionContext(db=db, tenant_id=tenant_id)
        pub = await execute_action(ctx, "publish_agent", {"agent_slug": "sim-agent"})
        await db.commit()
        assert pub.status == "applied"
        assert pub.applied["is_public"] is True

    # 3. Admin Copilot v2 returns live workspace intelligence pulse
    cop = await client.post(
        "/api/v1/tenants/me/admin-ai/chat",
        headers=headers,
        json={"message": "Give me today's workspace summary"},
    )
    assert cop.status_code == 200, cop.text
    cdata = cop.json()
    assert "Workspace Pulse" in cdata["reply"]
    assert cdata["metrics"]["unavailable_capabilities"] == 1
