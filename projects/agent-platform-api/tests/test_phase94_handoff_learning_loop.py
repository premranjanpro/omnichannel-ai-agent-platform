import pytest
from app.core.security import create_access_token, hash_password
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    Conversation,
    DocumentChunk,
    EvalSuite,
    Tenant,
    TenantMembership,
    User,
)
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from sqlalchemy import select


@pytest.mark.asyncio
async def test_human_handoff_priority_queue_and_one_click_fix_to_kb_and_eval(client, test_session_factory) -> None:
    async with test_session_factory() as db:
        t = Tenant(name="Support Loop Co", slug="support-loop", status="active", plan="pro")
        db.add(t)
        await db.flush()
        u = User(
            email="lead@supportloop.com",
            password_hash=hash_password("Pass123!"),
            full_name="Support Lead",
            is_active=True,
            is_superadmin=False,
        )
        db.add(u)
        await db.flush()
        db.add(TenantMembership(tenant_id=t.id, user_id=u.id, role="owner", allowed_menus_json=["*"]))
        ag = Agent(
            tenant_id=t.id,
            name="Care Bot",
            slug="care-bot",
            public_slug="support-care-bot",
            industry="cab",
            status="active",
        )
        db.add(ag)
        await db.commit()
        tid, uid, aid = t.id, u.id, ag.id

    # 1. Customer sends initial question
    async with test_session_factory() as db:
        r1 = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=tid,
                agent_id=aid,
                text="Do you charge extra for midnight airport pickup after 11 PM?",
                channel="web_public",
                external_user_id="+919988776655",
            ),
        )
        conv_id = r1.conversation_id

    token = create_access_token(user_id=uid, email="lead@supportloop.com", tenant_id=tid, is_superadmin=False)
    headers = {"Authorization": f"Bearer {token}"}

    # 2. Human operator takes over conversation -> appears in needs_attention priority queue
    r_take = await client.post(f"/api/v1/conversations/{conv_id}/takeover", headers=headers)
    assert r_take.status_code == 200
    assert r_take.json()["status"] == "human_assigned"

    r_queue = await client.get("/api/v1/conversations?status_filter=needs_attention", headers=headers)
    assert r_queue.status_code == 200
    assert any(c["id"] == str(conv_id) for c in r_queue.json())

    # 3. Customer message while human_assigned -> AI is paused (paused_for_human=True)
    async with test_session_factory() as db:
        r_paused = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=tid,
                agent_id=aid,
                conversation_id=conv_id,
                text="Hello anyone there?",
                channel="web_public",
                external_user_id="+919988776655",
            ),
        )
        assert r_paused.paused_for_human is True
        assert r_paused.reply == ""

    # 4. Operator sends verified policy answer
    fix_answer = "Yes, a flat midnight surcharge of Rs 150 applies between 11 PM and 5 AM."
    r_op = await client.post(
        f"/api/v1/conversations/{conv_id}/operator-reply",
        headers=headers,
        json={"message": fix_answer},
    )
    assert r_op.status_code == 200

    # 5. Operator triggers 1-Click Save Fix -> KB & Eval + handback_to_ai=True
    r_learn = await client.post(
        f"/api/v1/conversations/{conv_id}/save-fix-to-kb",
        headers=headers,
        json={
            "question_text": "Do you charge extra for midnight airport pickup after 11 PM?",
            "expected_keywords": ["midnight", "150", "11 pm"],
            "add_eval_case": True,
            "handback_to_ai": True,
        },
    )
    assert r_learn.status_code == 200
    body = r_learn.json()
    assert body["status"] == "ai_active"
    assert body["eval_case_added"] is True
    assert body["answer_text"] == fix_answer

    # 6. Verify DB state: KB linked to AgentKnowledgeBase, DocumentChunk ingested, EvalSuite case stored
    async with test_session_factory() as db:
        links = (await db.execute(select(AgentKnowledgeBase).where(AgentKnowledgeBase.agent_id == aid))).scalars().all()
        assert len(links) >= 1
        chunks = (await db.execute(select(DocumentChunk).where(DocumentChunk.tenant_id == tid))).scalars().all()
        assert any("150" in c.content and "midnight" in c.content.lower() for c in chunks)
        suites = (await db.execute(select(EvalSuite).where(EvalSuite.agent_id == aid))).scalars().all()
        assert len(suites) == 1
        assert any(c.get("kind") == "handoff_fix" for c in (suites[0].test_cases_json or []))
        conv = await db.get(Conversation, conv_id)
        assert conv is not None and conv.status == "ai_active"

        # 7. Next customer turn resumes AI and cites the learned KB entry!
        r_after = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=tid,
                agent_id=aid,
                conversation_id=conv_id,
                text="What is your midnight pickup charge?",
                channel="web_public",
                external_user_id="+919988776655",
            ),
        )
        assert r_after.paused_for_human is False
        assert len(r_after.citations) >= 1
        assert any("150" in c.get("excerpt", "") for c in r_after.citations)
