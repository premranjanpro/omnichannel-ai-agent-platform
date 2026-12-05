import pytest


@pytest.mark.asyncio
async def test_incidents_dedup_resolve_heartbeats_strict_wakeup_and_routines(client) -> None:
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Phase38 Corp",
            "tenant_slug": "phase38-corp",
            "full_name": "Owner",
            "email": "owner38@phase38.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1. Incident deduplication: 3 identical Groq 429 reports -> 1 row with occurrence_count=3
    for _ in range(3):
        r = await client.post(
            "/api/v1/incidents/report",
            headers=headers,
            json={
                "source": "llm_model",
                "title": "GROQ Rate Limit Exceeded (llama-3.3-70b)",
                "detail": "429 Too Many Requests",
                "target_page": "models",
                "fingerprint_key": "groq:llama-3.3-70b",
            },
        )
        assert r.status_code == 200
    assert r.json()["occurrence_count"] == 3

    open_list = await client.get("/api/v1/incidents", headers=headers)
    assert open_list.status_code == 200
    assert len(open_list.json()) == 1
    inc_id = open_list.json()[0]["id"]

    # 2. Resolve incident -> disappears from open Dashboard list
    res_r = await client.post(f"/api/v1/incidents/{inc_id}/resolve", headers=headers)
    assert res_r.status_code == 200
    after_resolve = await client.get("/api/v1/incidents", headers=headers)
    assert len(after_resolve.json()) == 0

    # 3. Create Agent with Heartbeat Timer + External Runner option
    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Ops Worker Agent",
            "slug": "ops-worker",
            "is_public": False,
            "heartbeat_interval_minutes": 15,
            "runner_type": "internal",
        },
    )
    assert ag.status_code == 201
    ag_id = ag.json()["id"]
    assert ag.json()["heartbeat_interval_minutes"] == 15

    # 4. Mention alone MUST NOT wake agent
    mention_res = await client.post(
        f"/api/v1/heartbeats/agents/{ag_id}/wake",
        headers=headers,
        json={"trigger_type": "mention_only", "task_text": "@ops-worker hello", "is_mention_only": True},
    )
    assert mention_res.status_code == 200
    assert mention_res.json()["woken"] is False

    # 5. Assigned work / Heartbeat timer DOES wake agent
    wake_res = await client.post(
        f"/api/v1/heartbeats/agents/{ag_id}/wake",
        headers=headers,
        json={"trigger_type": "assigned_work", "task_text": "Follow up hot leads"},
    )
    assert wake_res.status_code == 200
    assert wake_res.json()["woken"] is True
    assert wake_res.json()["status"] == "success"

    # 6. Routines CRUD + External Webhook (OpenClaw) config
    rt = await client.post(
        "/api/v1/heartbeats/routines",
        headers=headers,
        json={
            "agent_id": ag_id,
            "name": "Hourly Lead Digest",
            "interval_minutes": 60,
            "task_prompt": "Check hot leads and summarize",
        },
    )
    assert rt.status_code == 201
    rt_id = rt.json()["id"]
    rts = await client.get("/api/v1/heartbeats/routines", headers=headers)
    assert len(rts.json()) == 1
    del_rt = await client.delete(f"/api/v1/heartbeats/routines/{rt_id}", headers=headers)
    assert del_rt.status_code == 200

    ext_cfg = await client.put(
        f"/api/v1/heartbeats/agents/{ag_id}/config",
        headers=headers,
        json={
            "heartbeat_interval_minutes": 30,
            "runner_type": "external_webhook",
            "external_webhook_url": "https://openclaw.example.com/hooks/agent",
            "external_secret": "openclaw-secret-123",
        },
    )
    assert ext_cfg.status_code == 200
    assert ext_cfg.json()["runner_type"] == "external_webhook"
