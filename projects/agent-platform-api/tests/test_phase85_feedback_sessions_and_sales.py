"""Tests for Smart Post-Chat Rating & Contextual Feedback, Returning Customer Sessions, and Sales/Support Agents."""

from uuid import uuid4

import pytest
from app.core.global_agent_templates import GLOBAL_AGENT_TEMPLATE_SPECS, ensure_global_agent_templates
from app.database.models import Agent
from sqlalchemy import select


@pytest.mark.asyncio
async def test_smart_non_irritating_feedback_and_returning_customer_journey(client):
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"owner-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Sales Owner",
            "tenant_name": "Acme Growth Co",
            "tenant_slug": f"acme-{suffix}",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    ag_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Aarav Sales AI",
            "slug": f"sales-{suffix}",
            "industry": "general",
            "system_prompt": "You are a consultative sales executive.",
            "is_public": True,
        },
    )
    assert ag_res.status_code == 201
    public_slug = ag_res.json()["public_slug"]
    sess_id = f"cust-{suffix}"

    # Turn 1: simple pricing question -> must NOT irritate with feedback prompt yet
    t1 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"message": "What is the pricing for your enterprise plan?", "session_id": sess_id},
    )
    assert t1.status_code == 200
    d1 = t1.json()
    assert d1["feedback_prompt"] is None
    conv1_id = d1["conversation_id"]

    # Turn 2: natural closing gratitude -> contextual sales/pricing feedback prompt fires once
    t2 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"message": "Thanks, that pricing breakdown was very helpful!", "session_id": sess_id, "conversation_id": conv1_id},
    )
    assert t2.status_code == 200
    d2 = t2.json()
    fp = d2["feedback_prompt"]
    assert fp is not None
    assert fp["topic_label"] == "sales_pricing"
    assert "Acme Growth Co" in fp["question"]
    assert len(fp["chips"]) >= 3

    # Turn 3 in same session -> must NOT prompt a second time
    t3 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"message": "Thanks again!", "session_id": sess_id, "conversation_id": conv1_id},
    )
    assert t3.status_code == 200
    assert t3.json()["feedback_prompt"] is None

    # Customer submits 5-star contextual feedback
    fb_sub = await client.post(
        f"/api/v1/public/chat/{public_slug}/feedback",
        json={
            "conversation_id": conv1_id,
            "session_id": sess_id,
            "rating": 5,
            "selected_tags": [fp["chips"][0], fp["chips"][1]],
            "comment": "Super clear quote!",
            "prompt_question": fp["question"],
            "topic_label": fp["topic_label"],
        },
    )
    assert fb_sub.status_code == 200
    assert fb_sub.json()["status"] == "submitted"
    assert fb_sub.json()["sentiment"] == "positive"

    # Returning customer starts Session #2 via + New Chat
    new_sess = await client.post(
        f"/api/v1/public/chat/{public_slug}/sessions/new",
        json={"session_id": sess_id},
    )
    assert new_sess.status_code == 200
    assert new_sess.json()["session_number"] == 2
    conv2_id = new_sess.json()["conversation_id"]

    # Session #2 turns -> 24h anti-fatigue cooldown prevents nagging returning customer again
    s2_t1 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"message": "Can we schedule a demo tomorrow?", "session_id": sess_id, "conversation_id": conv2_id},
    )
    assert s2_t1.status_code == 200
    s2_t2 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"message": "Ok thanks bye!", "session_id": sess_id, "conversation_id": conv2_id},
    )
    assert s2_t2.status_code == 200
    assert s2_t2.json()["feedback_prompt"] is None

    # Public sessions endpoint lists both sessions for returning customer
    pub_sessions = await client.get(f"/api/v1/public/chat/{public_slug}/sessions?session_id={sess_id}")
    assert pub_sessions.status_code == 200
    assert pub_sessions.json()["total_sessions"] == 2

    # Admin conversations API supports returning_only and rated filters + enriched feedback
    admin_ret = await client.get("/api/v1/conversations?returning_only=true", headers=headers)
    assert admin_ret.status_code == 200
    assert len(admin_ret.json()) == 2
    rated_list = await client.get("/api/v1/conversations?rating_filter=rated", headers=headers)
    assert rated_list.status_code == 200
    assert len(rated_list.json()) == 1
    assert rated_list.json()[0]["feedback"]["rating"] == 5

    # Admin Customer Journey returns both sessions + average rating
    journey = await client.get(f"/api/v1/feedback/customers/{sess_id}/sessions", headers=headers)
    assert journey.status_code == 200
    jdata = journey.json()
    assert jdata["total_sessions"] == 2
    assert jdata["average_rating"] == 5.0

    # Admin Feedback Analytics returns accurate CSAT & top tags
    analytics = await client.get("/api/v1/feedback/analytics", headers=headers)
    assert analytics.status_code == 200
    adata = analytics.json()
    assert adata["total_responses"] == 1
    assert adata["average_rating"] == 5.0
    assert adata["sentiment"]["positive"] == 1
    assert len(adata["top_tags"]) >= 1


@pytest.mark.asyncio
async def test_hinglish_support_contextual_prompt_and_sales_support_templates(client, test_session_factory):
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"sup-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Support Owner",
            "tenant_name": "Bharat Care",
            "tenant_slug": f"bcare-{suffix}",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Meera Support",
            "slug": f"sup-{suffix}",
            "industry": "general",
            "system_prompt": "You are a support problem resolver.",
            "is_public": True,
        },
    )
    public_slug = ag_res.json()["public_slug"]
    sess_id = f"hing-{suffix}"

    r1 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"message": "Mera order refund issue hai, kaise solve karna hai?", "session_id": sess_id},
    )
    assert r1.status_code == 200
    r2 = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"message": "Theek hai shukriya!", "session_id": sess_id, "conversation_id": r1.json()["conversation_id"]},
    )
    assert r2.status_code == 200
    fp = r2.json()["feedback_prompt"]
    assert fp is not None
    assert fp["topic_label"] == "support_issue"
    assert fp["language"] == "hinglish"
    assert "Meera Support" in fp["question"]

    # Verify global Sales Executive and Support Resolver templates exist and seed cleanly
    slugs = {s["slug"] for s in GLOBAL_AGENT_TEMPLATE_SPECS}
    assert "tpl-sales-executive" in slugs
    assert "tpl-support-resolver" in slugs

    async with test_session_factory() as db:
        await ensure_global_agent_templates(db)
        seeded = (
            await db.execute(
                select(Agent.slug).where(
                    Agent.tenant_id.is_(None),
                    Agent.slug.in_(["tpl-sales-executive", "tpl-support-resolver"]),
                )
            )
        ).scalars().all()
        assert set(seeded) == {"tpl-sales-executive", "tpl-support-resolver"}
