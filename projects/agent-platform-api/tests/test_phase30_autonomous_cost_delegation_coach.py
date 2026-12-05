import pytest


@pytest.mark.asyncio
async def test_autonomous_cost_ledger_delegation_coach_and_reindex(client) -> None:
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Phase30 Travels",
            "tenant_slug": "phase30-travels",
            "full_name": "Owner",
            "email": "owner30@phase30.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1. Create Public Agent + Internal Specialist Agent
    pub = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Travel Concierge",
            "slug": "travel-concierge",
            "industry": "travelpackages",
            "is_public": True,
            "persona_tone": "friendly_concierge",
            "persona_goal": "Quote packages and book trips",
            "guardrails": "Never invent hotel prices.",
            "short_query_max_words": 15,
        },
    )
    assert pub.status_code == 201
    pub_id = pub.json()["id"]
    pub_slug = pub.json()["public_slug"]

    spec = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Lead Qualifier",
            "slug": "lead-qualifier",
            "industry": "travelpackages",
            "is_public": False,
            "bg_enabled": True,
            "schedule_frequency": "daily",
            "active_start_time": "15:00",
            "active_end_time": "17:00",
            "bg_task_prompt": "Follow up hot leads and skip cold leads",
            "daily_cost_cap_inr": 50.0,
            "max_actions_per_run": 3,
        },
    )
    assert spec.status_code == 201
    spec_id = spec.json()["id"]

    # 2. Delegation Rule
    del_rule = await client.post(
        "/api/v1/delegation/rules",
        headers=headers,
        json={
            "source_agent_id": pub_id,
            "target_agent_id": spec_id,
            "task_trigger": "custom_quotation",
            "max_depth": 2,
        },
    )
    assert del_rule.status_code == 201

    # 3. Short public chat -> records Fast Tier CostLedgerEntry with savings
    chat = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"session_id": "s30", "message": "Hi there"},
    )
    assert chat.status_code == 200

    cost_sum = await client.get("/api/v1/cost-ledger/summary", headers=headers)
    assert cost_sum.status_code == 200
    assert cost_sum.json()["fast_queries"] >= 1
    assert cost_sum.json()["total_saved_inr"] >= 0

    # 4. Run autonomous background agent
    run_res = await client.post(f"/api/v1/agents/{spec_id}/run-now", headers=headers)
    assert run_res.status_code == 200
    assert run_res.json()["status"] == "success", run_res.json()

    # 5. AI Setup Coach Diagnostics + Persona Analyzer
    diag = await client.get("/api/v1/coach/diagnostics", headers=headers)
    assert diag.status_code == 200
    assert "readiness_score" in diag.json()
    assert len(diag.json()["checks"]) >= 5

    pa = await client.post(
        "/api/v1/coach/analyze-persona",
        headers=headers,
        json={
            "name": "Travel Bot",
            "industry": "travelpackages",
            "persona_tone": "friendly_concierge",
            "persona_goal": "",
            "guardrails": "",
            "system_prompt": "Help users.",
        },
    )
    assert pa.status_code == 200
    assert pa.json()["score"] < 100
    assert len(pa.json()["cons"]) >= 2
    assert "suggested_system_prompt" in pa.json()

    # 6. RAG Reindex All
    kb = await client.post(
        "/api/v1/knowledge-bases",
        headers=headers,
        json={"name": "Kashmir FAQ", "audience_role": "customer"},
    )
    assert kb.status_code == 201
    kb_id = kb.json()["id"]
    await client.post(
        f"/api/v1/knowledge-bases/{kb_id}/text",
        headers=headers,
        json={"title": "Kashmir", "content": "5N/6D Kashmir package is INR 18,500 per person."},
    )
    reidx = await client.post(
        "/api/v1/knowledge-bases/reindex-all",
        headers=headers,
        json={"embedding_provider": "auto"},
    )
    assert reidx.status_code == 200
    assert reidx.json()["chunks_reindexed"] >= 1
