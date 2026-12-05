import json

import pytest

from app.core.config import get_settings


@pytest.mark.asyncio
async def test_tenant_registration_and_agent_chat_e2e(client) -> None:
    # 1. Register Tenant A
    reg_res = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Sunrise Public School",
            "tenant_slug": "sunrise-school",
            "full_name": "Principal Sharma",
            "email": "principal@sunrise.edu",
            "password": "StrongPassword123!",
        },
    )
    assert reg_res.status_code == 201
    reg_data = reg_res.json()
    token_a = reg_data["access_token"]
    assert reg_data["tenant_slug"] == "sunrise-school"
    assert reg_data["role"] == "owner"

    # Duplicate slug rejected
    dup_res = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Other School",
            "tenant_slug": "sunrise-school",
            "full_name": "Other User",
            "email": "other@sunrise.edu",
            "password": "StrongPassword123!",
        },
    )
    assert dup_res.status_code == 409

    headers_a = {"Authorization": f"Bearer {token_a}"}

    # 2. Add a team member to Tenant A
    mem_res = await client.post(
        "/api/v1/tenants/me/members",
        headers=headers_a,
        json={
            "email": "operator@sunrise.edu",
            "full_name": "Front Desk",
            "password": "OperatorPass123!",
            "role": "operator",
        },
    )
    assert mem_res.status_code == 201
    members_list = await client.get("/api/v1/tenants/me/members", headers=headers_a)
    assert len(members_list.json()) == 2

    # 3. Create an Agent in Tenant A
    agent_res = await client.post(
        "/api/v1/agents",
        headers=headers_a,
        json={
            "name": "Admission Assistant",
            "slug": "admission-bot",
            "industry": "school",
            "system_prompt": "You are Sunrise School admission assistant.",
            "llm_provider": "mock",
            "llm_model": "mock-gpt-4o",
            "is_public": True,
        },
    )
    assert agent_res.status_code == 201
    agent_id = agent_res.json()["id"]
    assert agent_res.json()["public_slug"] == "sunrise-school-admission-bot"

    # 4. Non-streaming Chat (turn 1)
    chat1 = await client.post(
        f"/api/v1/agents/{agent_id}/chat",
        headers=headers_a,
        json={"message": "What is the Class 2 admission fee?", "stream": False},
    )
    assert chat1.status_code == 200
    c1_data = chat1.json()
    conv_id = c1_data["conversation_id"]
    assert "What is the Class 2 admission fee?" in c1_data["reply"]
    assert c1_data["provider"] == "mock"
    assert c1_data["input_tokens"] > 0

    # 5. Streaming SSE Chat (turn 2 in same conversation)
    chat2 = await client.post(
        f"/api/v1/agents/{agent_id}/chat",
        headers=headers_a,
        json={
            "message": "And school timings?",
            "conversation_id": conv_id,
            "stream": True,
        },
    )
    assert chat2.status_code == 200
    assert "text/event-stream" in chat2.headers["content-type"]
    body_text = chat2.text
    assert "event: meta" in body_text
    assert "event: token" in body_text
    assert "event: done" in body_text

    # 6. Verify full Q&A logs persisted (4 messages: user1, assistant1, user2, assistant2)
    msgs_res = await client.get(
        f"/api/v1/conversations/{conv_id}/messages", headers=headers_a
    )
    assert msgs_res.status_code == 200
    msgs = msgs_res.json()
    assert len(msgs) == 4
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]


@pytest.mark.asyncio
async def test_cross_tenant_isolation_and_superuser_controls(client) -> None:
    settings = get_settings()

    # Register Tenant A and Tenant B
    res_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Tenant A",
            "tenant_slug": "tenant-a",
            "full_name": "Owner A",
            "email": "ownera@test.com",
            "password": "Password123!",
        },
    )
    token_a = res_a.json()["access_token"]
    tenant_a_id = res_a.json()["tenant_id"]

    res_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Tenant B",
            "tenant_slug": "tenant-b",
            "full_name": "Owner B",
            "email": "ownerb@test.com",
            "password": "Password123!",
        },
    )
    token_b = res_b.json()["access_token"]

    # Create agent in Tenant A
    agent_a = await client.post(
        "/api/v1/agents",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"name": "A Bot", "slug": "a-bot"},
    )
    agent_a_id = agent_a.json()["id"]

    # Tenant B MUST NOT access Tenant A's agent or superadmin API
    assert (
        await client.get(
            f"/api/v1/agents/{agent_a_id}",
            headers={"Authorization": f"Bearer {token_b}"},
        )
    ).status_code == 404
    assert (
        await client.get(
            "/api/v1/admin/tenants",
            headers={"Authorization": f"Bearer {token_b}"},
        )
    ).status_code == 403

    # Chat on Tenant A so global logs have data
    await client.post(
        f"/api/v1/agents/{agent_a_id}/chat",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"message": "Hello from Tenant A"},
    )

    # Superuser (premranjan.pro@gmail.com) login
    sa_login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": settings.superadmin_email,
            "password": settings.superadmin_password,
        },
    )
    assert sa_login.status_code == 200
    sa_data = sa_login.json()
    assert sa_data["email"] == "premranjan.pro@gmail.com"
    assert sa_data["is_superadmin"] is True
    sa_headers = {"Authorization": f"Bearer {sa_data['access_token']}"}

    # Superuser sees all tenants and global Q&A logs
    all_tenants = await client.get("/api/v1/admin/tenants", headers=sa_headers)
    assert all_tenants.status_code == 200
    assert len(all_tenants.json()) == 2

    global_logs = await client.get("/api/v1/admin/logs", headers=sa_headers)
    assert global_logs.status_code == 200
    assert any(log["content"] == "Hello from Tenant A" for log in global_logs.json())

    # Superuser impersonates Tenant A
    imp_res = await client.post(
        f"/api/v1/admin/tenants/{tenant_a_id}/impersonate",
        headers=sa_headers,
    )
    assert imp_res.status_code == 200
    imp_headers = {"Authorization": f"Bearer {imp_res.json()['access_token']}"}
    me_res = await client.get("/api/v1/auth/me", headers=imp_headers)
    assert me_res.status_code == 200
    assert me_res.json()["active_tenant_slug"] == "tenant-a"
    assert me_res.json()["impersonated_by"] == sa_data["user_id"]

    # Superuser suspends Tenant A -> Tenant A owner is blocked
    susp_res = await client.patch(
        f"/api/v1/admin/tenants/{tenant_a_id}/status",
        headers=sa_headers,
        json={"status": "suspended"},
    )
    assert susp_res.status_code == 200
    assert susp_res.json()["status"] == "suspended"

    blocked_res = await client.get(
        "/api/v1/agents",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert blocked_res.status_code == 403
