from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from app.database.models import AgentExecutionRun, EvalSuite


@pytest.mark.asyncio
async def test_phase_f_publish_eval_gate_metrics_and_onboarding_status(
    client: AsyncClient, test_session_factory
):
    slug = f"p73-{uuid4().hex[:6]}"
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Phase73 Co",
            "tenant_slug": slug,
            "full_name": "Owner",
            "industry": "cab",
            "email": f"p73_{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    # 1. Onboarding pipeline records status -> /me/onboarding-status returns it
    ob = await client.post(
        "/api/v1/tenants/me/onboarding-pipeline",
        headers=headers,
        json={"template_key": "cab", "auto_publish": False},
    )
    assert ob.status_code == 200, ob.text
    agent_id = ob.json()["agent_id"]

    status_res = await client.get("/api/v1/tenants/me/onboarding-status", headers=headers)
    assert status_res.status_code == 200, status_res.text
    assert status_res.json()["has_run"] is True
    assert status_res.json()["template_key"] == "cab"
    assert len(status_res.json()["steps"]) >= 3

    # 2. EvalSuite publish gate: failing keyword blocks publish, passing keyword allows publish
    async with test_session_factory() as db:
        bad_suite = EvalSuite(
            tenant_id=tenant_id,
            agent_id=UUID(agent_id),
            name="Fail Gate",
            test_cases_json=[{"prompt": "Hello", "expected_keywords": ["definitely_not_in_mock_reply_xyz"]}],
            min_pass_rate=1.0,
        )
        db.add(bad_suite)
        await db.commit()

    blocked = await client.post(f"/api/v1/agents/{agent_id}/publish?enforce_eval_gate=true", headers=headers)
    assert blocked.status_code == 400

    async with test_session_factory() as db:
        good_suite = EvalSuite(
            tenant_id=tenant_id,
            agent_id=UUID(agent_id),
            name="Pass Gate",
            test_cases_json=[{"prompt": "What is the cab fare?", "expected_keywords": []}],
            min_pass_rate=1.0,
        )
        db.add(good_suite)
        await db.commit()

    allowed = await client.post(f"/api/v1/agents/{agent_id}/publish?enforce_eval_gate=true", headers=headers)
    assert allowed.status_code == 200, allowed.text

    # 3. Orchestration metrics endpoint reports status counts and fallback rate
    async with test_session_factory() as db:
        db.add_all(
            [
                AgentExecutionRun(
                    tenant_id=tenant_id,
                    agent_id=UUID(agent_id),
                    channel="web",
                    intent="booking",
                    user_request="Book cab",
                    status="COMPLETED",
                    context_json={},
                ),
                AgentExecutionRun(
                    tenant_id=tenant_id,
                    agent_id=UUID(agent_id),
                    channel="web",
                    intent="booking",
                    user_request="Book cab 2",
                    status="COMPENSATED",
                    context_json={"planner_fallback_reason": "json_error"},
                ),
            ]
        )
        await db.commit()

    metrics = await client.get("/api/v1/ops/orchestration-metrics", headers=headers)
    assert metrics.status_code == 200, metrics.text
    m = metrics.json()
    assert m["total_runs"] == 2
    assert m["by_status"]["COMPLETED"] == 1
    assert m["by_status"]["COMPENSATED"] == 1
    assert m["planner_fallback_count"] == 1
    assert m["planner_fallback_rate"] == 0.5
