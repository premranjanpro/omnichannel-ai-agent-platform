import pytest


@pytest.mark.asyncio
async def test_live_inbox_takeover_operator_reply_and_handback(client) -> None:
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Inbox School",
            "tenant_slug": "inbox-school",
            "full_name": "Operator",
            "email": "op@inboxschool.edu",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Support Bot", "slug": "support-bot", "is_public": True},
    )
    pub_slug = ag.json()["public_slug"]
    agent_id = ag.json()["id"]

    # Create a flow and verify GET /flows lists it
    await client.post(
        "/api/v1/flows",
        headers=headers,
        json={
            "agent_id": agent_id,
            "name": "Greeting Flow",
            "nodes": [{"id": "n1", "type": "trigger", "data": {}}],
            "edges": [],
        },
    )
    flows_res = await client.get("/api/v1/flows", headers=headers)
    assert flows_res.status_code == 200
    assert len(flows_res.json()) == 1

    # Visitor starts public chat
    c1 = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Need help with transfer certificate", "session_id": "v1"},
    )
    conv_id = c1.json()["conversation_id"]

    # Operator takes over conversation -> AI pauses
    take = await client.post(f"/api/v1/conversations/{conv_id}/takeover", headers=headers)
    assert take.status_code == 200
    assert take.json()["status"] == "human_assigned"

    c2 = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Hello?", "session_id": "v1", "conversation_id": conv_id},
    )
    assert c2.json()["paused_for_human"] is True
    assert c2.json()["reply"] == ""

    # Operator sends manual reply
    op_rep = await client.post(
        f"/api/v1/conversations/{conv_id}/operator-reply",
        headers=headers,
        json={"message": "Hi, I am Principal Sharma. How can I help?"},
    )
    assert op_rep.status_code == 200

    # Hand back to AI -> AI resumes replying
    hb = await client.post(f"/api/v1/conversations/{conv_id}/handback", headers=headers)
    assert hb.status_code == 200
    assert hb.json()["status"] == "ai_active"

    c3 = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Thank you!", "session_id": "v1", "conversation_id": conv_id},
    )
    assert c3.json()["paused_for_human"] is False
    assert "Thank you!" in c3.json()["reply"]
